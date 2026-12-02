from app.database.db import Database
from app.database.models import Job, JobStatus, MediaItem, MediaStatus
from app.database.repositories import (
    EventRepository,
    HashtagRepository,
    JobRepository,
    MediaRepository,
    PresetRepository,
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


__all__ = [
    "Database",
    "Job",
    "JobStatus",
    "MediaItem",
    "MediaStatus",
    "Repositories",
]
