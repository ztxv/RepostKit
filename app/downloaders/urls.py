"""URL extraction, validation, normalisation and safe short-link resolution.

Security model:
* only http(s) URLs on an explicit allowlist of platform hostnames are accepted;
* URLs with embedded credentials or unusual ports are rejected;
* short links are resolved hop-by-hop *without* automatic redirects; every hop must stay
  on the allowlist, use HTTPS, and resolve to public IP addresses (no SSRF into the LAN).
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urljoin, urlsplit

from app.downloaders.base import (
    DownloadError,
    ErrorCode,
    ParsedLink,
    PlatformAdapter,
    UnsafeUrl,
    UnsupportedUrl,
)

# Candidate URLs inside free text (with or without scheme).
_URL_CANDIDATE_RE = re.compile(
    r"(?i)\b(?:[a-z][a-z0-9+.-]*://[^\s<>\"']+"
    r"|(?:[a-z0-9-]+\.)*(?:tiktok\.com|instagram\.com|twitter\.com|x\.com|t\.co"
    r"|reddit\.com|redd\.it|threads\.com|threads\.net)/[^\s<>\"']*)"
)
_TRAILING = ".,;:!?)]}>'\"»”’"
MAX_LINKS_PER_MESSAGE = 5
MAX_REDIRECTS = 5

Fetcher = Callable[[str], Awaitable[tuple[int, str | None]]]
HostResolver = Callable[[str], Awaitable[list[str]]]

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def extract_candidates(text: str | None, extra_urls: Iterable[str] = ()) -> list[str]:
    """Pull URL-looking substrings out of a shared message (deduplicated, in order)."""
    found: list[str] = []
    for url in list(extra_urls) + [m.group(0) for m in _URL_CANDIDATE_RE.finditer(text or "")]:
        url = url.strip().rstrip(_TRAILING)
        if url and url not in found:
            found.append(url)
    return found


class LinkParser:
    def __init__(self, adapters: Iterable[PlatformAdapter]) -> None:
        self.adapters = list(adapters)
        self._by_host: dict[str, PlatformAdapter] = {}
        for adapter in self.adapters:
            for host in adapter.hosts:
                self._by_host[host] = adapter

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset(self._by_host)

    def adapter_for(self, platform: str) -> PlatformAdapter:
        for adapter in self.adapters:
            if adapter.platform == platform:
                return adapter
        raise KeyError(platform)

    def is_supported_host(self, url: str) -> bool:
        try:
            self._split(url)
        except (UnsafeUrl, UnsupportedUrl):
            return False
        return True

    def _split(self, url: str) -> tuple[str, str, PlatformAdapter]:
        raw = url.strip()
        if not re.match(r"(?i)^[a-z][a-z0-9+.-]*://", raw):
            raw = "https://" + raw
        try:
            parts = urlsplit(raw)
            port = parts.port
        except ValueError as exc:
            raise UnsafeUrl(f"malformed URL: {exc}") from None
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise UnsafeUrl(f"scheme {scheme!r} is not allowed")
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise UnsafeUrl("URLs with embedded credentials are not allowed")
        if port not in (None, 80, 443):
            raise UnsafeUrl("non-standard ports are not allowed")
        host = (parts.hostname or "").lower().rstrip(".")
        if not host or not host.isascii():
            raise UnsafeUrl("invalid host name")
        adapter = self._by_host.get(host)
        if adapter is None:
            raise UnsupportedUrl(f"host {host!r} is not a supported platform")
        path = parts.path or "/"
        if "\\" in path or "\x00" in path:
            raise UnsafeUrl("invalid characters in path")
        return host, path, adapter

    def parse(self, url: str) -> ParsedLink:
        host, path, adapter = self._split(url)
        return adapter.parse(host, path, url.strip())

    def parse_message(
        self, text: str | None, extra_urls: Iterable[str] = ()
    ) -> tuple[list[ParsedLink], list[str]]:
        """Return (supported links, rejected candidates) found in a message."""
        links: list[ParsedLink] = []
        rejected: list[str] = []
        seen: set[str] = set()
        for candidate in extract_candidates(text, extra_urls):
            try:
                link = self.parse(candidate)
            except (UnsupportedUrl, UnsafeUrl):
                rejected.append(candidate)
                continue
            key = link.canonical_url
            if key not in seen:
                seen.add(key)
                links.append(link)
            if len(links) >= MAX_LINKS_PER_MESSAGE:
                break
        return links, rejected

    async def resolve(
        self,
        link: ParsedLink,
        fetch: Fetcher | None = None,
        resolve_host: HostResolver | None = None,
    ) -> ParsedLink:
        """Follow a short link safely until it reaches a canonical video URL."""
        if not link.needs_resolution:
            return link
        fetch = fetch or default_fetch
        resolve_host = resolve_host or default_resolve_host
        url = link.canonical_url
        for _ in range(MAX_REDIRECTS + 1):
            host, _path, _adapter = self._split(url)
            if not url.lower().startswith("https://"):
                raise UnsafeUrl("redirects must stay on HTTPS")
            await ensure_public_host(host, resolve_host)
            status, location = await fetch(url)
            if status in (301, 302, 303, 307, 308) and location:
                url = urljoin(url, location)
                generic = self.adapter_for(link.platform).generic_shortener
                try:
                    parsed = self.parse(url)
                except UnsupportedUrl as exc:
                    if generic:
                        # t.co links can point anywhere; a non-video target is not an attack.
                        raise UnsupportedUrl(
                            f"the short link leads to a page RepostKit can't collect ({exc})"
                        ) from None
                    raise UnsafeUrl(f"short link redirected off-platform ({exc})") from None
                if not parsed.needs_resolution:
                    if parsed.platform != link.platform and not generic:
                        raise UnsafeUrl("short link redirected to a different platform")
                    return ParsedLink(
                        platform=parsed.platform,
                        original_url=link.original_url,
                        canonical_url=parsed.canonical_url,
                        source_id=parsed.source_id,
                        kind=parsed.kind,
                    )
                continue
            if 200 <= status < 300:
                raise UnsupportedUrl("short link did not lead to a video page")
            if status == 404:
                raise DownloadError(ErrorCode.NOT_FOUND, f"short link returned HTTP {status}")
            if status == 429:
                raise DownloadError(ErrorCode.RATE_LIMITED, "short link returned HTTP 429")
            if status >= 500:
                raise DownloadError(ErrorCode.NETWORK, f"short link returned HTTP {status}")
            raise UnsupportedUrl(f"short link returned HTTP {status}")
        raise UnsafeUrl("too many redirects")


async def ensure_public_host(host: str, resolve_host: HostResolver) -> None:
    try:
        addresses = await resolve_host(host)
    except OSError as exc:
        raise DownloadError(ErrorCode.NETWORK, f"DNS lookup failed for {host}: {exc}") from None
    if not addresses:
        raise DownloadError(ErrorCode.NETWORK, f"DNS lookup returned nothing for {host}")
    for addr in addresses:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
        if not ip.is_global:
            raise UnsafeUrl(f"{host} resolves to a non-public address")


async def default_resolve_host(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


# Shorteners that answer browsers with an HTML "meta refresh" page instead of a redirect.
META_REFRESH_HOSTS = frozenset({"t.co"})
_META_REFRESH_RE = re.compile(
    r"""(?is)<meta[^>]+http-equiv=["']?refresh["']?[^>]+content=["']?\d+\s*;\s*url=([^"'>\s]+)"""
)
_CLI_UA = "RepostKit-link-resolver/1.1"


def meta_refresh_target(html: str) -> str | None:
    m = _META_REFRESH_RE.search(html)
    return m.group(1).replace("&amp;", "&") if m else None


async def default_fetch(url: str) -> tuple[int, str | None]:
    import aiohttp  # local import keeps module import cheap for tests

    timeout = aiohttp.ClientTimeout(total=15)
    host = (urlsplit(url).hostname or "").lower()
    # t.co sends a plain HTTP redirect to non-browser clients.
    ua = _CLI_UA if host in META_REFRESH_HOSTS else _BROWSER_UA
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": ua}) as session,
            session.get(url, allow_redirects=False) as resp,
        ):
            if resp.status == 200 and host in META_REFRESH_HOSTS:
                body = (await resp.content.read(65536)).decode("utf-8", "replace")
                target = meta_refresh_target(body)
                if target:
                    # Treated exactly like a redirect: the target is re-validated hop by hop.
                    return 303, target
            return resp.status, resp.headers.get("Location")
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise DownloadError(ErrorCode.NETWORK, f"could not resolve short link: {exc}") from None
