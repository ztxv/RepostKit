"""Minimal client for Meta's official Instagram Platform API (Reels publishing only).

Only documented endpoints are used:

* ``POST /{ig-user-id}/media``            create a REELS container (``upload_type=resumable``)
* ``POST rupload.facebook.com/ig-api-upload/{version}/{container-id}``  upload the local file
* ``GET  /{container-id}?fields=status_code,status``               processing status
* ``POST /{ig-user-id}/media_publish``    publish a finished container
* ``GET  /{ig-media-id}?fields=permalink,timestamp``                 result details
* ``GET  /{ig-user-id}/media``            recent posts (used only to reconcile)
* ``GET  /{ig-user-id}/content_publishing_limit``                    rolling 24 h quota

There is no login automation, browser automation or password handling. Access tokens are
sent in the ``Authorization`` header (never in URLs) and never appear in exceptions.

Login types (see docs/INSTAGRAM_PUBLISHING.md):

* ``facebook`` — "Instagram API with Facebook Login" on graph.facebook.com. Meta documents
  resumable uploads of local files for this login type. **Recommended.**
* ``instagram`` — "Instagram API with Instagram Login" on graph.instagram.com. Meta documents
  publishing from a public ``video_url`` only; RepostKit still tries the resumable upload,
  which Meta does not document for this login type, so it is reported as unverified.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.publishers.base import Publisher

log = logging.getLogger(__name__)

GRAPH_HOSTS = {
    "facebook": "https://graph.facebook.com",
    "instagram": "https://graph.instagram.com",
}
RUPLOAD_HOST = "https://rupload.facebook.com"
DEFAULT_API_VERSION = "v27.0"

# Graph API error codes (https://developers.facebook.com/docs/graph-api/guides/error-handling)
AUTH_CODES = frozenset({102, 190, 463, 467})
RATE_CODES = frozenset({4, 17, 32, 613, 80002})
TRANSIENT_CODES = frozenset({1, 2})
PERMISSION_CODES = frozenset({10, *range(200, 300)})
PUBLISH_LIMIT_SUBCODE = 2207042


class GraphError(Exception):
    """An API failure, classified so callers can decide whether retrying is safe.

    ``kind`` is one of: ``auth`` (token invalid/expired), ``rate`` (quota or throttling),
    ``permission``, ``transient`` (Meta asks to retry), ``network`` (no reliable response:
    the request may or may not have been processed), ``invalid`` (rejected request).
    """

    def __init__(
        self,
        message: str,
        *,
        kind: str,
        code: int | None = None,
        subcode: int | None = None,
        http_status: int | None = None,
        user_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.code = code
        self.subcode = subcode
        self.http_status = http_status
        self.user_message = user_message

    @property
    def ambiguous(self) -> bool:
        """True when the server may have acted on the request despite the error."""
        return self.kind == "network" or (self.http_status or 0) >= 500

    @property
    def code_label(self) -> str:
        parts = [f"code {self.code}" if self.code is not None else self.kind.upper()]
        if self.subcode:
            parts.append(f"subcode {self.subcode}")
        if self.http_status:
            parts.append(f"HTTP {self.http_status}")
        return ", ".join(parts)


def classify(status: int, payload: dict[str, Any]) -> GraphError:
    err = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(err, dict):
        kind = "transient" if status >= 500 else "invalid"
        return GraphError(f"HTTP {status} without an error body", kind=kind, http_status=status)
    code = err.get("code")
    subcode = err.get("error_subcode")
    try:
        code = int(code) if code is not None else None
        subcode = int(subcode) if subcode is not None else None
    except (TypeError, ValueError):
        code = subcode = None
    if code in AUTH_CODES or status == 401:
        kind = "auth"
    elif code in RATE_CODES or subcode == PUBLISH_LIMIT_SUBCODE:
        kind = "rate"
    elif code in PERMISSION_CODES:
        kind = "permission"
    elif code in TRANSIENT_CODES or err.get("is_transient") or status >= 500:
        kind = "transient"
    else:
        kind = "invalid"
    message = str(err.get("message") or f"HTTP {status}")[:500]
    user_message = err.get("error_user_msg") or err.get("error_user_title")
    return GraphError(
        message,
        kind=kind,
        code=code,
        subcode=subcode,
        http_status=status,
        user_message=str(user_message)[:300] if user_message else None,
    )


class Transport(Protocol):
    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        file: Path | None = None,
        timeout: float = 60,
    ) -> tuple[int, dict[str, Any]]:
        """Perform a request. Raise GraphError(kind="network") when no response arrived."""


class AiohttpTransport:
    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        file: Path | None = None,
        timeout: float = 60,
    ) -> tuple[int, dict[str, Any]]:
        import aiohttp

        client_timeout = aiohttp.ClientTimeout(total=timeout, sock_connect=30)
        try:
            async with aiohttp.ClientSession(timeout=client_timeout) as session:
                if file is not None:
                    with file.open("rb") as fh:
                        async with session.request(
                            method, url, params=params, headers=headers, data=fh
                        ) as resp:
                            return resp.status, await _json(resp)
                async with session.request(
                    method, url, params=params, headers=headers, data=data
                ) as resp:
                    return resp.status, await _json(resp)
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            # Deliberately omit the URL and headers from the message.
            raise GraphError(
                f"no response from Meta ({type(exc).__name__})", kind="network"
            ) from None


async def _json(resp: Any) -> dict[str, Any]:
    text = await resp.text()
    try:
        value = json.loads(text) if text else {}
    except ValueError:
        return {"_raw": text[:300]}
    return value if isinstance(value, dict) else {"data": value}


@dataclass
class Account:
    id: str
    username: str | None = None
    name: str | None = None


@dataclass
class ContainerStatus:
    status_code: str  # IN_PROGRESS | FINISHED | ERROR | EXPIRED | PUBLISHED (or UNKNOWN)
    status: str | None = None


@dataclass
class PublishingLimit:
    usage: int
    total: int | None = None
    window_seconds: int | None = None


@dataclass
class RemoteMedia:
    id: str
    permalink: str | None = None
    timestamp: str | None = None
    caption: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class InstagramClient(Publisher):
    def __init__(
        self,
        *,
        access_token: str,
        user_id: str,
        login_type: str = "facebook",
        api_version: str = DEFAULT_API_VERSION,
        transport: Transport | None = None,
        request_timeout: float = 60,
        upload_timeout: float = 1800,
    ) -> None:
        if login_type not in GRAPH_HOSTS:
            raise ValueError("login_type must be 'facebook' or 'instagram'")
        self._token = access_token
        self.user_id = user_id
        self.login_type = login_type
        self.api_version = api_version
        self.transport: Transport = transport or AiohttpTransport()
        self.request_timeout = request_timeout
        self.upload_timeout = upload_timeout

    @property
    def documented_local_upload(self) -> bool:
        """Whether Meta documents resumable uploads for this login type."""
        return self.login_type == "facebook"

    def _url(self, path: str) -> str:
        return f"{GRAPH_HOSTS[self.login_type]}/{self.api_version}/{path.lstrip('/')}"

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        status, payload = await self.transport.request(
            method,
            self._url(path),
            params=params,
            data=data,
            headers=self._auth(),
            timeout=self.request_timeout,
        )
        if status >= 400 or (isinstance(payload, dict) and "error" in payload):
            raise classify(status, payload)
        return payload

    # ---- account -----------------------------------------------------------------------

    async def account(self) -> Account:
        data = await self._call("GET", self.user_id, params={"fields": "id,username,name"})
        return Account(
            id=str(data.get("id") or self.user_id),
            username=data.get("username"),
            name=data.get("name"),
        )

    async def publishing_limit(self) -> PublishingLimit | None:
        data = await self._call(
            "GET",
            f"{self.user_id}/content_publishing_limit",
            params={"fields": "quota_usage,config"},
        )
        rows = data.get("data") or []
        if not rows or not isinstance(rows[0], dict):
            return None
        row = rows[0]
        config = row.get("config") or {}
        return PublishingLimit(
            usage=int(row.get("quota_usage") or 0),
            total=int(config["quota_total"]) if config.get("quota_total") else None,
            window_seconds=int(config["quota_duration"]) if config.get("quota_duration") else None,
        )

    # ---- publishing --------------------------------------------------------------------

    async def create_reels_container(
        self, caption: str, *, share_to_feed: bool = True
    ) -> tuple[str, str]:
        """Create a resumable REELS container. Returns (container id, upload URI)."""
        data = await self._call(
            "POST",
            f"{self.user_id}/media",
            data={
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption,
                "share_to_feed": "true" if share_to_feed else "false",
            },
        )
        container_id = str(data.get("id") or "")
        if not container_id:
            raise GraphError("Meta did not return a container id", kind="invalid")
        uri = str(data.get("uri") or "")
        if not uri.startswith(RUPLOAD_HOST + "/"):
            # The documented shape; refuse to send the token anywhere else.
            uri = f"{RUPLOAD_HOST}/ig-api-upload/{self.api_version}/{container_id}"
        return container_id, uri

    async def upload(self, uri: str, video: Path, offset: int = 0) -> None:
        if not uri.startswith(RUPLOAD_HOST + "/"):
            raise GraphError("refusing to upload to an unexpected host", kind="invalid")
        size = video.stat().st_size
        status, payload = await self.transport.request(
            "POST",
            uri,
            headers={
                "Authorization": f"OAuth {self._token}",
                "offset": str(offset),
                "file_size": str(size),
            },
            file=video,
            timeout=self.upload_timeout,
        )
        if status >= 400 or "error" in payload or payload.get("success") is False:
            if "error" not in payload and "debug_info" in payload:
                info = payload.get("debug_info") or {}
                payload = {"error": {"message": info.get("message") or "upload failed"}}
            raise classify(status, payload)

    async def container_status(self, container_id: str) -> ContainerStatus:
        data = await self._call("GET", container_id, params={"fields": "status_code,status"})
        return ContainerStatus(
            status_code=str(data.get("status_code") or "UNKNOWN").upper(),
            status=str(data["status"]) if data.get("status") else None,
        )

    async def publish(self, container_id: str) -> str:
        data = await self._call(
            "POST", f"{self.user_id}/media_publish", data={"creation_id": container_id}
        )
        media_id = str(data.get("id") or "")
        if not media_id:
            raise GraphError("Meta did not return a media id", kind="network")
        return media_id

    async def media(self, media_id: str) -> RemoteMedia:
        data = await self._call("GET", media_id, params={"fields": "id,permalink,timestamp"})
        return RemoteMedia(
            id=str(data.get("id") or media_id),
            permalink=data.get("permalink"),
            timestamp=data.get("timestamp"),
        )

    async def recent_media(self, limit: int = 25) -> list[RemoteMedia]:
        data = await self._call(
            "GET",
            f"{self.user_id}/media",
            params={"fields": "id,caption,permalink,timestamp", "limit": str(limit)},
        )
        result = []
        for row in data.get("data") or []:
            if isinstance(row, dict) and row.get("id"):
                result.append(
                    RemoteMedia(
                        id=str(row["id"]),
                        permalink=row.get("permalink"),
                        timestamp=row.get("timestamp"),
                        caption=row.get("caption"),
                    )
                )
        return result


async def with_retries(coro_factory, attempts: int = 3, delay: float = 2.0):  # type: ignore[no-untyped-def]
    """Retry a *read-only* call on transient/network errors. Never use for media_publish."""
    for attempt in range(1, attempts + 1):
        try:
            return await coro_factory()
        except GraphError as exc:
            if exc.kind not in ("transient", "network") or attempt == attempts:
                raise
            await asyncio.sleep(delay * attempt)
    raise AssertionError("unreachable")
