"""Extension point for future direct publishing (planned for V1.1: Instagram Graph API).

V1 ships **no** publisher. RepostKit never reports a publication that did not happen;
the only "published" state in V1 is the owner manually marking a video as published.

A future implementation (see docs/INSTAGRAM_PUBLISHING.md) would roughly do::

    await publisher.validate_account()
    upload = await publisher.upload(video_path, caption)        # create container + upload
    while (await publisher.processing_status(upload)).state == "IN_PROGRESS": ...
    result = await publisher.publish(upload)                     # media_publish
    await publisher.result(result.publish_id)                    # permalink etc.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AccountStatus:
    ok: bool
    account_name: str | None = None
    detail: str = ""


@dataclass
class UploadHandle:
    container_id: str


@dataclass
class ProcessingStatus:
    state: str  # IN_PROGRESS | FINISHED | ERROR | EXPIRED | PUBLISHED
    detail: str = ""


@dataclass
class PublishResult:
    publish_id: str
    permalink: str | None = None


class Publisher(ABC):
    name: str

    @abstractmethod
    async def validate_account(self) -> AccountStatus: ...

    @abstractmethod
    async def upload(self, video: Path, caption: str) -> UploadHandle: ...

    @abstractmethod
    async def processing_status(self, handle: UploadHandle) -> ProcessingStatus: ...

    @abstractmethod
    async def publish(self, handle: UploadHandle) -> PublishResult: ...

    @abstractmethod
    async def result(self, publish_id: str) -> PublishResult: ...
