# Architecture

RepostKit is a single Python process: an aiogram bot (long polling) on top of a few plain
services, SQLite, and the local filesystem. No web server, queue broker or external database.

```mermaid
flowchart TB
    subgraph Telegram
      U[Owner] --- API[Bot API]
    end
    API <-->|long polling| DP[aiogram Dispatcher]
    DP --> MW[OwnerOnlyMiddleware]
    MW --> H[Handlers<br/>common · submit · media · library · captions · settings]
    H --> P[Presenter<br/>cards · file delivery · job messages · reminders]
    H --> SV
    P --> SV
    subgraph SV[Services]
      DL[DownloadService] --> LP[LinkParser + adapters]
      LP --> YT[yt-dlp subprocess]
      DL --> MT[MediaTools<br/>FFprobe/FFmpeg]
      QS[QueueService] ; RS[ReminderService]
      CS[CaptionService] ; SS[SettingsService]
      CL[CleanupService / Storage] ; DG[DiagnosticsService]
    end
    SV --> R[Repositories] --> DB[(SQLite · WAL)]
    SV --> FS[(DATA_DIR/media)]
```

## Code map

| Path | Responsibility |
|---|---|
| `app/main.py` | Startup validation, wiring, background loops, `check`/`healthcheck` commands |
| `app/config.py` | Environment configuration (pydantic-settings) with friendly errors |
| `app/context.py` | `AppContext` — the container injected into handlers as `app` |
| `app/database/` | Schema + migrations (`PRAGMA user_version`), models, lifecycle rules, repositories |
| `app/downloaders/` | `PlatformAdapter` interface, URL safety (`urls.py`), yt-dlp runner, TikTok/Instagram adapters |
| `app/services/downloads.py` | Persistent job pipeline, retries, duplicate detection, recovery |
| `app/services/media.py` | FFprobe inspection, validation, previews, thumbnails |
| `app/services/queue.py` | Queue operations and the reminder loop |
| `app/services/captions.py` | Template rendering, presets, hashtag groups |
| `app/services/settings.py` | Telegram-editable preferences persisted in SQLite |
| `app/services/storage.py` | Data layout, path confinement, usage, temp/retention cleanup |
| `app/services/diagnostics.py` | Health checks and the redacted report |
| `app/publishers/base.py` | Future publishing interface (no implementation in V1) |
| `app/bot/` | Callback schema, cards/screens (text + keyboards), presenter, middleware, handlers |
| `app/utils/` | Redaction, safe subprocess runner, logging, time and text helpers |

## Key decisions

- **Jobs vs. media items.** A *job* tracks acquisition of a link (and keeps the URL and error
  if it fails). A *media item* exists only once a valid file is stored. This keeps the
  library free of half-finished entries and makes failures recoverable.
- **Lifecycle enforced twice.** Allowed transitions live in `MEDIA_TRANSITIONS`; the schema
  also has a `CHECK` that a video is `QUEUED` iff it has a queue position.
- **One SQLite connection + one asyncio lock.** Every statement/transaction is serialised,
  so concurrent jobs never interleave inside a transaction. WAL mode keeps it fast.
- **yt-dlp as a subprocess.** Hard timeouts with process-tree kill, bounded memory in the bot
  process, and upgrades via `pip install -U yt-dlp` without code changes.
- **Originals are immutable.** Previews/thumbnails are separate files under
  `media/previews` and `media/thumbnails`. Telegram `file_id`s are cached so re-sending a
  video doesn't re-upload it.
- **At-most-once reminders.** A reminder is claimed with a conditional `UPDATE … WHERE
  reminded_at IS NULL`; only one tick can win. Transient Telegram errors release the claim
  for a retry; permanent ones don't (no endless loops).
- **Restart safety.** Active jobs are resumed (bounded to 5 interruptions), overdue
  reminders are delivered, temp files from interrupted runs are cleaned.
- **Presenter isolates Telegram.** Core services know nothing about aiogram; the presenter
  implements the pipeline's `JobObserver` and the reminder sender. This keeps services
  testable without Telegram.
- **Fresh routers per dispatcher.** Handlers register on a small `Routes` table, and
  `build_router()` creates new aiogram routers each time.

## Download pipeline

```mermaid
sequenceDiagram
    participant U as Owner
    participant B as Bot
    participant D as DownloadService
    participant Y as yt-dlp
    participant F as FFmpeg
    U->>B: shares link
    B->>D: parse + create job (persisted)
    B-->>U: "Link received" status message
    D->>D: resolve short link (allowlist, HTTPS, public IPs)
    D->>D: duplicate check (source ID / canonical URL)
    D->>Y: download (timeout, max size, quality)
    Y-->>D: file + info.json + progress
    D->>F: ffprobe validate → SHA-256 dedupe → move original
    D->>F: thumbnail, preview if too big / not playable
    D->>B: job_ready(item)
    B-->>U: video card (status message removed)
```

Transient errors (network, timeout, rate limit) retry up to 3 attempts with backoff;
everything else fails immediately with a stable error code and a redacted technical detail.

## Adding a platform

1. Create `app/downloaders/<platform>.py` with a subclass of `YtDlpAdapter` (or
   `PlatformAdapter` for a non-yt-dlp source): set `platform`, `display_name`, `emoji`,
   `hosts`, optional `short_hosts`/`creator_fields`, and implement `parse()` to return a
   `ParsedLink` with a canonical URL and source ID (raise `UnsupportedUrl` otherwise).
2. Register it in `default_adapters()` and add its name/emoji to `PLATFORM_NAMES`/
   `PLATFORM_EMOJI` in `app/downloaders/__init__.py`.
3. Add URL tests to `tests/test_urls.py`.

The pipeline, duplicate detection, library filters and diagnostics pick it up automatically.

## Schema changes

Append a new SQL script to `MIGRATIONS` in `app/database/schema.py`. Migrations run inside a
transaction at startup and are tracked with `PRAGMA user_version`; never edit old scripts.
