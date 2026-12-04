"""An offline stand-in for Instagram, used only by ``python -m app devserver
--simulate-instagram`` so the automation UI can be exercised end to end.

It never opens a network connection and has no credentials: "published" Reels exist only
in memory, with made-up example.invalid permalinks. It is never wired into the real app.
"""

from __future__ import annotations

from pathlib import Path

from app.publishers.base import Publisher
from app.publishers.instagram import Account, ContainerStatus, PublishingLimit, RemoteMedia

SIMULATED_USER_ID = "0000000000000000"


class SimulatedPublisher(Publisher):
    login_type = "facebook"

    def __init__(self) -> None:
        self.user_id = SIMULATED_USER_ID
        self._containers: dict[str, list[str]] = {}
        self._posts: list[str] = []

    @property
    def documented_local_upload(self) -> bool:
        return True

    async def account(self) -> Account:
        return Account(id=self.user_id, username="simulated_account")

    async def publishing_limit(self) -> PublishingLimit | None:
        return PublishingLimit(usage=len(self._posts), total=50)

    async def create_reels_container(
        self, caption: str, *, share_to_feed: bool = True
    ) -> tuple[str, str]:
        cid = f"SIM{len(self._containers) + 1}"
        self._containers[cid] = ["IN_PROGRESS", "FINISHED"]
        return cid, f"simulated://upload/{cid}"

    async def upload(self, uri: str, video: Path, offset: int = 0) -> None:
        return None

    async def container_status(self, container_id: str) -> ContainerStatus:
        states = self._containers[container_id]
        state = states.pop(0) if len(states) > 1 else states[0]
        return ContainerStatus(state)

    async def publish(self, container_id: str) -> str:
        media_id = f"SIMMEDIA{len(self._posts) + 1}"
        self._posts.append(media_id)
        return media_id

    async def media(self, media_id: str) -> RemoteMedia:
        return RemoteMedia(id=media_id, permalink=f"https://example.invalid/reel/{media_id}/")

    async def recent_media(self, limit: int = 25) -> list[RemoteMedia]:
        return [
            RemoteMedia(id=m, permalink=f"https://example.invalid/reel/{m}/")
            for m in reversed(self._posts[-limit:])
        ]
