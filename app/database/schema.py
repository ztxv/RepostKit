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
    # 2 — V1.1: X multi-video posts, Instagram publications, Telegram chat-message tracking.
    # Additive only: no existing column or row is changed.
    """
    ALTER TABLE media_items ADD COLUMN media_count INTEGER;

    CREATE TABLE publications (
        id                   INTEGER PRIMARY KEY,
        media_id             INTEGER NOT NULL REFERENCES media_items(id),
        target               TEXT NOT NULL DEFAULT 'instagram',
        account_id           TEXT,
        account_name         TEXT,
        status               TEXT NOT NULL,
        caption              TEXT NOT NULL DEFAULT '',
        source_variant       TEXT,
        container_id         TEXT,
        container_status     TEXT,
        publish_requested_at TEXT,
        remote_media_id      TEXT,
        permalink            TEXT,
        published_at         TEXT,
        error_code           TEXT,
        error_subcode        TEXT,
        error_message        TEXT,
        error_detail         TEXT,
        chat_id              INTEGER,
        status_message_id    INTEGER,
        created_at           TEXT NOT NULL,
        updated_at           TEXT NOT NULL,
        finished_at          TEXT
    );
    CREATE INDEX idx_publications_media ON publications(media_id, id);
    CREATE INDEX idx_publications_status ON publications(status, id);
    -- At most one unfinished (or unresolved) publication per video: the database itself
    -- refuses a second one, so repeated taps can never start a duplicate post.
    CREATE UNIQUE INDEX idx_publications_one_open ON publications(media_id, target)
        WHERE status IN ('PREPARING', 'UPLOADING', 'PROCESSING', 'PUBLISHING', 'UNCERTAIN');

    CREATE TABLE chat_messages (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        kind        TEXT NOT NULL DEFAULT 'bot',
        media_id    INTEGER,
        job_id      INTEGER,
        sent_at     TEXT NOT NULL,
        delete_at   TEXT,
        deleted_at  TEXT,
        UNIQUE (chat_id, message_id)
    );
    CREATE INDEX idx_chat_messages_due ON chat_messages(deleted_at, delete_at);
    CREATE INDEX idx_chat_messages_sent ON chat_messages(deleted_at, sent_at);
    """,
    # 3 — V2.2: the community a video was posted in (e.g. "r/videos" on Reddit).
    # Additive only: existing rows keep NULL, nothing is rewritten.
    """
    ALTER TABLE media_items ADD COLUMN community TEXT;
    """,
    # 4 — V2.4: publishing automation. Additive only: existing rows keep their values
    # (publications default to origin 'manual'; jobs default to no automatic enrollment).
    """
    ALTER TABLE jobs ADD COLUMN auto_publish TEXT;
    ALTER TABLE publications ADD COLUMN origin TEXT NOT NULL DEFAULT 'manual';
    ALTER TABLE publications ADD COLUMN schedule_id INTEGER;
    ALTER TABLE publications ADD COLUMN error_kind TEXT;

    CREATE TABLE publish_schedules (
        id                   INTEGER PRIMARY KEY,
        media_id             INTEGER NOT NULL REFERENCES media_items(id),
        target               TEXT NOT NULL DEFAULT 'instagram',
        account_id           TEXT,
        account_name         TEXT,
        origin               TEXT NOT NULL,
        status               TEXT NOT NULL,
        scheduled_at         TEXT NOT NULL,
        requested_at         TEXT,
        caption_source       TEXT,
        authorized_at        TEXT NOT NULL,
        job_id               INTEGER,
        publication_id       INTEGER REFERENCES publications(id),
        attempts             INTEGER NOT NULL DEFAULT 0,
        due_seen_at          TEXT,
        claimed_at           TEXT,
        notified_upcoming_at TEXT,
        hold_reason          TEXT,
        last_error           TEXT,
        cancel_reason        TEXT,
        created_at           TEXT NOT NULL,
        updated_at           TEXT NOT NULL,
        finished_at          TEXT
    );
    CREATE INDEX idx_schedules_due ON publish_schedules(status, scheduled_at);
    CREATE INDEX idx_schedules_media ON publish_schedules(media_id, id);
    -- At most one open automatic schedule per video and destination.
    CREATE UNIQUE INDEX idx_schedules_one_open ON publish_schedules(media_id, target)
        WHERE status IN ('SCHEDULED', 'PAUSED', 'CLAIMED', 'PUBLISHING', 'HELD', 'UNCERTAIN',
                         'FAILED');
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)
