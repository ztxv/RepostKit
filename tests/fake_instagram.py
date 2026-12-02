"""Scripted stand-in for Meta's API. Never touches the network; records every call."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.publishers.base import Publisher
from app.publishers.instagram import (
    Account,
    ContainerStatus,
    GraphError,
    PublishingLimit,
    RemoteMedia,
)

IG_USER = "17841400000000001"
TOKEN = "EAAGtestTOKENvalue0123456789abcdefABCDEF"


class FakePublisher(Publisher):
    login_type = "facebook"

    def __init__(self) -> None:
        self.user_id = IG_USER
        self.calls: list[tuple[str, Any]] = []
        self.account_error: GraphError | None = None
        self.limit: PublishingLimit | None = PublishingLimit(usage=0, total=50)
        self.create_error: GraphError | None = None
        self.upload_error: GraphError | None = None
        self.processing: list[str] = ["IN_PROGRESS", "FINISHED"]
        self.status_error: GraphError | None = None
        self.publish_error: GraphError | None = None
        self.publish_succeeds_despite_error = False
        self.containers: dict[str, str] = {}
        self.captions: dict[str, str] = {}
        self._progress: dict[str, deque[str]] = {}
        self.posts: list[tuple[str, str, str]] = []  # (media id, container id, caption)

    @property
    def documented_local_upload(self) -> bool:
        return self.login_type == "facebook"

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.calls if n == name)

    async def account(self) -> Account:
        self.calls.append(("account", None))
        if self.account_error:
            raise self.account_error
        return Account(id=self.user_id, username="my_creator")

    async def publishing_limit(self) -> PublishingLimit | None:
        self.calls.append(("limit", None))
        return self.limit

    async def create_reels_container(
        self, caption: str, *, share_to_feed: bool = True
    ) -> tuple[str, str]:
        self.calls.append(("create", caption))
        if self.create_error:
            raise self.create_error
        cid = f"C{len(self.containers) + 1}"
        self.containers[cid] = "IN_PROGRESS"
        self.captions[cid] = caption
        self._progress[cid] = deque(self.processing)
        return cid, f"https://rupload.facebook.com/ig-api-upload/v27.0/{cid}"

    async def upload(self, uri: str, video: Path, offset: int = 0) -> None:
        self.calls.append(("upload", (uri, video.name, video.stat().st_size)))
        if self.upload_error:
            raise self.upload_error

    async def container_status(self, container_id: str) -> ContainerStatus:
        self.calls.append(("status", container_id))
        if self.status_error:
            raise self.status_error
        if self.containers[container_id] not in ("PUBLISHED",):
            queue = self._progress[container_id]
            if queue:
                self.containers[container_id] = queue.popleft()
        return ContainerStatus(self.containers[container_id])

    def _post(self, container_id: str) -> str:
        media_id = f"M{len(self.posts) + 1}"
        self.posts.append((media_id, container_id, self.captions[container_id]))
        self.containers[container_id] = "PUBLISHED"
        return media_id

    async def publish(self, container_id: str) -> str:
        self.calls.append(("publish", container_id))
        state = self.containers[container_id]
        if state == "PUBLISHED":
            raise GraphError("container already published", kind="invalid", code=9007)
        if state != "FINISHED":
            raise GraphError(
                "media not ready", kind="invalid", code=9007, subcode=2207027, http_status=400
            )
        if self.publish_error:
            if self.publish_succeeds_despite_error:
                self._post(container_id)
            raise self.publish_error
        return self._post(container_id)

    async def media(self, media_id: str) -> RemoteMedia:
        self.calls.append(("media", media_id))
        return RemoteMedia(id=media_id, permalink=f"https://www.instagram.com/reel/{media_id}/")

    async def recent_media(self, limit: int = 25) -> list[RemoteMedia]:
        self.calls.append(("recent", limit))
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")
        return [
            RemoteMedia(
                id=mid,
                permalink=f"https://www.instagram.com/reel/{mid}/",
                timestamp=now,
                caption=caption,
            )
            for mid, _cid, caption in reversed(self.posts)
        ]


class FakeTransport:
    """Records raw HTTP requests made by the real InstagramClient."""

    def __init__(self, responses: list[tuple[int, dict[str, Any]] | Exception]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    async def request(
        self, method, url, *, params=None, data=None, headers=None, file=None, timeout=60
    ):  # type: ignore[no-untyped-def]
        self.requests.append(
            {
                "method": method,
                "url": url,
                "params": params,
                "data": data,
                "headers": headers,
                "file": file,
            }
        )
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response
