"""SQLite schema and lightweight forward-only migrations (tracked with PRAGMA user_version).

To change the schema later, append a new SQL script to ``MIGRATIONS``; never edit old ones.
"""

from __future__ import annotations

MIGRATIONS: list[str] = [
    # 1 — initial schema
    """
    CREATE TABLE media_items (
        id                  INTEGER PRIMARY KEY,
        platform            TEXT NOT NULL,
        source_id           TEXT,
        original_url        TEXT NOT NULL,
        canonical_url       TEXT NOT NULL,
        creator             TEXT,
        original_caption    TEXT,
        caption             TEXT NOT NULL DEFAULT '',
        duration            REAL,
        width               INTEGER,
        height              INTEGER,
        file_size           INTEGER,
        video_codec         TEXT,
        audio_codec         TEXT,
        container           TEXT,
        sha256              TEXT,
        original_path       TEXT,
        preview_path        TEXT,
        preview_size        INTEGER,
        thumbnail_path      TEXT,
        preview_note        TEXT,
        tg_card_file_id     TEXT,
        tg_original_file_id TEXT,
        status              TEXT NOT NULL,
        saved               INTEGER NOT NULL DEFAULT 0,
        queue_position      INTEGER,
        scheduled_at        TEXT,
        reminded_at         TEXT,
        published_at        TEXT,
        discarded_reason    TEXT,
        files_deleted       INTEGER NOT NULL DEFAULT 0,
        job_id              INTEGER,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL,
        CHECK ((status = 'QUEUED') = (queue_position IS NOT NULL))
    );
    CREATE INDEX idx_media_source ON media_items(platform, source_id);
    CREATE INDEX idx_media_canonical ON media_items(canonical_url);
    CREATE INDEX idx_media_sha ON media_items(sha256);
    CREATE INDEX idx_media_status ON media_items(status, created_at);

    CREATE TABLE jobs (
        id                INTEGER PRIMARY KEY,
        url               TEXT NOT NULL,
        canonical_url     TEXT,
        platform          TEXT,
        source_id         TEXT,
        status            TEXT NOT NULL,
        attempts          INTEGER NOT NULL DEFAULT 0,
        force             INTEGER NOT NULL DEFAULT 0,
        error_code        TEXT,
        error_message     TEXT,
        error_detail      TEXT,
        media_id          INTEGER REFERENCES media_items(id),
        duplicate_of      INTEGER REFERENCES media_items(id),
        chat_id           INTEGER,
        status_message_id INTEGER,
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL,
        finished_at       TEXT
    );
    CREATE INDEX idx_jobs_status ON jobs(status, created_at);
    CREATE INDEX idx_jobs_source ON jobs(platform, source_id);

    CREATE TABLE caption_presets (
        id         INTEGER PRIMARY KEY,
        name       TEXT NOT NULL,
        template   TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE hashtag_groups (
        id         INTEGER PRIMARY KEY,
        name       TEXT NOT NULL,
        tags       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE events (
        id         INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        level      TEXT NOT NULL,
        kind       TEXT NOT NULL,
        message    TEXT NOT NULL,
        media_id   INTEGER,
        job_id     INTEGER
    );
    CREATE INDEX idx_events_created ON events(created_at);
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)
