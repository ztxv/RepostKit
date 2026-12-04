from app.database.db import Database
from app.database.models import Job, JobStatus, MediaItem, MediaStatus
from app.database.repositories import (
    ChatMessageRepository,
    EventRepository,
    HashtagRepository,
    JobRepository,
    MediaRepository,
    PresetRepository,
    PublicationRepository,
    ScheduleRepository,
    SettingsRepository,
)


class Repositories:
    """Bundle of all repositories sharing one database."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.media = MediaRepository(db)
        self.jobs = JobRepository(db)
        self.presets = PresetRepository(db)
        self.hashtags = HashtagRepository(db)
        self.settings = SettingsRepository(db)
        self.events = EventRepository(db)
        self.publications = PublicationRepository(db)
        self.messages = ChatMessageRepository(db)
        self.schedules = ScheduleRepository(db)


__all__ = [
    "Database",
    "Job",
    "JobStatus",
    "MediaItem",
    "MediaStatus",
    "Repositories",
]
