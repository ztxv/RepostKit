"""Publisher interface: the platform-specific half of direct publishing.

V1.0 shipped only this extension point. V1.1 implements it for Instagram Reels
(``app.publishers.instagram.InstagramClient``) and drives it from
``app.services.publishing.PublishingService``, which owns state, persistence, duplicate
prevention and reconciliation. A future publisher (e.g. TikTok) implements the same shape::

    account()                      → who we would publish as
    create_reels_container(...)    → (container id, upload URI)   persisted immediately
    upload(uri, file)              → bytes delivered
    container_status(id)           → IN_PROGRESS | FINISHED | ERROR | EXPIRED | PUBLISHED
    publish(container id)          → remote media id               the only non-idempotent step
    media(id) / recent_media()     → permalink, and reconciliation of uncertain outcomes

RepostKit never reports a publication the platform did not confirm.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.publishers.instagram import Account, ContainerStatus, PublishingLimit, RemoteMedia


class Publisher(ABC):
    login_type: str
    user_id: str

    @property
    @abstractmethod
    def documented_local_upload(self) -> bool: ...

    @abstractmethod
    async def account(self) -> Account: ...

    @abstractmethod
    async def publishing_limit(self) -> PublishingLimit | None: ...

    @abstractmethod
    async def create_reels_container(
        self, caption: str, *, share_to_feed: bool = True
    ) -> tuple[str, str]: ...

    @abstractmethod
    async def upload(self, uri: str, video: Path, offset: int = 0) -> None: ...

    @abstractmethod
    async def container_status(self, container_id: str) -> ContainerStatus: ...

    @abstractmethod
    async def publish(self, container_id: str) -> str: ...

    @abstractmethod
    async def media(self, media_id: str) -> RemoteMedia: ...

    @abstractmethod
    async def recent_media(self, limit: int = 25) -> list[RemoteMedia]: ...
