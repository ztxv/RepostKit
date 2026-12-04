"""Application container: one object holding every service, injected into handlers as ``app``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.config import Config
from app.database import Repositories
from app.downloaders import LinkParser
from app.services.automation import AutomationService
from app.services.captions import CaptionService
from app.services.chat_cleanup import ChatCleanupService
from app.services.diagnostics import DiagnosticsService
from app.services.downloads import DownloadService
from app.services.media import MediaTools
from app.services.publishing import PublishingService
from app.services.queue import QueueService
from app.services.settings import SettingsService
from app.services.storage import CleanupService, Storage

if TYPE_CHECKING:
    from app.bot.presenter import Presenter


@dataclass
class AppContext:
    config: Config
    repos: Repositories
    storage: Storage
    settings: SettingsService
    media_tools: MediaTools
    parser: LinkParser
    captions: CaptionService
    queue: QueueService
    cleanup: CleanupService
    downloads: DownloadService
    diagnostics: DiagnosticsService
    publishing: PublishingService
    chat: ChatCleanupService
    automation: AutomationService
    presenter: Presenter = field(init=False)

    @property
    def upload_limit(self) -> int:
        return self.config.upload_limit_bytes
