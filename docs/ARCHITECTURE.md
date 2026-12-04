# Architecture

RepostKit is a single Python process: an aiogram bot (long polling) on top of a few plain
services, SQLite, and the local filesystem. There is no queue broker or external database.
Since V2, an **optional** aiohttp web server in the same process serves the Telegram Mini
App. It is off by default.

<p align="center"><img src="assets/diagrams/architecture.svg" width="860" alt="RepostKit architecture: Telegram chat and Mini App reach one Python process whose bot and web API share the same services, platform adapters, SQLite and media storage"></p>

```mermaid
flowchart TB
    subgraph Telegram
      U[Owner] --- API[Bot API]
    end
    API <-->|long polling| DP[aiogram Dispatcher]
    DP --> MW[OwnerOnlyMiddleware]
    MW --> H[Handlers<br/>common · submit · media · library · captions · settings · publish]
    H --> P[Presenter<br/>cards · file delivery · job/publication messages · reminders]
    H --> SV
    P --> SV
    subgraph SV[Services]
      DL[DownloadService] --> LP[LinkParser + adapters]
      LP --> YT[yt-dlp subprocess]
      DL --> MT[MediaTools<br/>FFprobe/FFmpeg]
      QS[QueueService] ; RS[ReminderService]
      CS[CaptionService] ; SS[SettingsService]
      CL[CleanupService / Storage] ; DG[DiagnosticsService]
      PB[PublishingService] --> IGC[InstagramClient<br/>official Graph API]
      CC[ChatCleanupService]
    end
    TR[MessageTracker<br/>request middleware] -.records sent messages.-> CC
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
| `app/downloaders/` | `PlatformAdapter` interface, URL safety (`urls.py`), yt-dlp runner, TikTok/Instagram/X/Reddit/Threads adapters |
| `app/services/downloads.py` | Persistent job pipeline, retries, duplicate detection, recovery |
| `app/services/media.py` | FFprobe inspection, validation, previews, thumbnails |
| `app/services/queue.py` | Queue operations and the reminder loop |
| `app/services/captions.py` | Template rendering, presets, hashtag groups |
| `app/services/settings.py` | Telegram-editable preferences persisted in SQLite |
| `app/services/storage.py` | Data layout, path confinement, usage, temp/retention cleanup |
| `app/services/diagnostics.py` | Health checks and the redacted report |
| `app/publishers/base.py` | `Publisher` interface (platform half of publishing) |
| `app/publishers/instagram.py` | Instagram Graph API client: containers, resumable upload, status, publish, error classification |
| `app/services/publishing.py` | Publication state machine, duplicate prevention, reconciliation, connection status |
| `app/services/chat_cleanup.py` | Optional deletion of RepostKit's own Telegram messages (never media) |
| `app/bot/tracking.py` | Request middleware recording every message the bot sends |
| `app/bot/publishing_views.py` | Publish confirmation, progress, result and `/instagram` screens |
| `app/bot/` | Callback schema, cards/screens (text + keyboards), presenter, middleware, handlers |
| `app/services/actions.py` | `MediaActions`: approve/reject/save/queue/restore/delete. The bot and the API share it (V2) |
| `app/services/progress.py` | In-memory job progress and the change counter behind `/api/sync` (V2) |
| `app/services/posters.py` | Lazy poster generation for library thumbnails (V2) |
| `app/bot/miniapp.py` | Interface mode, launch URLs, `web_app` buttons and the chat menu button (V2) |
| `app/web/server.py` | aiohttp app: guard middleware (auth, Origin, rate limits, body limits, headers) and the static whitelist (V2) |
| `app/web/auth.py` | `initData` verification, in-memory sessions, signed media URLs (V2) |
| `app/web/api.py` | JSON API routes with pydantic validation (V2) |
| `app/web/delivery.py` | `DeliveryManager`: the Mini App's Save Video sends (in-flight joining, cooldown, rate and concurrency limits) (V2.2) |
| `app/web/serialize.py` | Database rows → API JSON (never exposes paths) (V2) |
| `app/web/devserver.py` | `python -m app devserver`: local-only browser development with a mock Telegram (V2) |
| `frontend/` | React + TypeScript + Vite source of the Mini App; builds into `app/web/static` (V2) |
| `frontend/src/styles/tokens.css` | Design tokens: shared scales, per-family materials and type, six palettes (V2.5) |
| `frontend/src/lib/theme.ts`, `frontend/public/theme-boot.js` | Appearance resolution, caching and pre-paint boot (V2.5) |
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
- **Publishing is a persisted state machine (V1.1).** Each attempt is a `publications` row:
  `PREPARING → UPLOADING → PROCESSING → PUBLISHING → PUBLISHED`, or `FAILED`, or
  `UNCERTAIN`. A partial unique index allows one open publication per video. The Instagram
  container ID is stored before the upload starts, and `publish_requested_at` before
  `media_publish` — the only call that can create a post. An ambiguous answer to that call
  becomes `UNCERTAIN` and is reconciled from the container's `status_code` (`PUBLISHED` vs
  `FINISHED`). It is never retried blindly. Finishing reuses the same container, which Meta
  publishes at most once. Restart recovery only reads.
- **Why Facebook Login by default.** Meta documents resumable (local-file) uploads only for
  Facebook Login. That lets RepostKit upload the stored original without running a public
  media server.
- **Chat cleanup is separate from media retention (V1.1).** `chat_messages` records what
  the bot sent (via an aiogram request middleware) and classifies it (card, status, temp,
  dashboard, file, link). Cleanup only calls `deleteMessage` on those rows, inside
  Telegram's 48-hour window, and never touches files or records. File retention stays in
  `CleanupService`.
- **Notifications** map each event to notify / silent (`disable_notification`) / off.
  Telegram never notifies for edits, so an outcome that should *notify* replaces the quiet
  progress message with a new message.

## Mini App (V2)

```mermaid
flowchart LR
    TG[Telegram client<br/>WebView] -->|HTTPS, owner's tunnel| WS
    subgraph Process[RepostKit process]
      WS[aiohttp server<br/>127.0.0.1:8080] --> G[guard middleware]
      G --> API[app/web/api.py]
      API --> SV[Same services as the bot]
      BOT[aiogram bot] --> SV
    end
    SV --> DB[(SQLite)]
```

- **One process, one source of truth.** The web server starts beside the dispatcher when
  `MINI_APP_ENABLED=true`. API handlers call the same services (`MediaActions`,
  `QueueService`, `CaptionService`, `SettingsService`, `PublishingService`, `DownloadService`)
  that the bot's handlers use. Lifecycle rules therefore can't diverge.
- **Authentication.** The client sends the raw `initData` string to
  `POST /api/auth/session`. The server checks Telegram's HMAC (`WebAppData` key derived from
  the bot token), rejects duplicate keys, expired launches (more than 24 h old), bot users
  and anyone not in `TELEGRAM_OWNER_ID`. It then issues a random bearer token kept only in
  memory (12 h, at most 32 sessions). `initDataUnsafe` is never used for identity. RepostKit
  has no owner-discovery mode: configuration fails without at least one numeric
  `TELEGRAM_OWNER_ID`, so the web server can't run with no owner.
- **Request guard.** Every `/api/*` request except sign-in and health needs a valid session
  whose user is still an owner. Writes need `Content-Type: application/json` and, when an
  `Origin` is sent, the configured public origin. Per-IP rate limits apply (stricter for
  sign-in), and bodies are capped. Responses get CSP, `nosniff`, `no-referrer`,
  `frame-ancestors` limited to Telegram, and `no-store` for the API.
- **Static files.** Only files that the build produced under `app/web/static` are served.
  The data directory is never a static root.
- **Media.** Files are streamed only through `GET /api/files/{id}/{variant}`. The URL
  carries an HMAC over (id, variant, expiry, download), valid for at most 60 minutes, and is
  handed out only inside authenticated API responses. Paths are resolved from the database
  and confined to `DATA_DIR`. Range requests are supported for seeking.
- **Freshness.** `GET /api/sync` returns a revision number (SQLite `total_changes` + the
  progress counter). The client polls it every 1.5 s while jobs are active (5 s otherwise,
  paused when hidden) and invalidates its queries when the revision changes. This avoids
  WebSockets and still reflects changes made from the bot within seconds.
- **Interface mode.** `interface_mode` (`classic` default / `miniapp`) is stored in the
  existing settings key/value table, so no migration is needed. In Mini App mode `/menu`
  shows a launcher and the chat menu button opens the app. `/classic` always shows the old
  dashboard. Switching never deletes or stops anything.
- **Frontend.** React 19, TanStack Query and plain CSS tokens. It uses a per-tab navigation
  stack synced with Telegram's BackButton, and bottom sheets for actions. Telegram features
  are feature-detected by WebApp version. The build is deterministic and committed, so the
  Python package and Docker image need no Node.

## Appearance (V2.5)

- **Presentation only.** An appearance is two attributes on `<html>`:
  - `data-family` (`obsidian` | `glacier` | `studio`);
  - `data-theme` (`light` | `dark`, the resolved scheme).

  Every colour, radius, font and shadow is a CSS custom property in `tokens.css`, layered
  as `:root`, then family, then family × scheme. Switching re-renders nothing.
- **Persistence.** The server setting `theme_family` (new) and `theme` (existing: `system`,
  `light` or `dark`) are stored in the settings table. They go through the same validated
  `PATCH /api/settings`, and that path cannot reach publishing or the scheduler. A
  localStorage copy feeds `theme-boot.js`, an external file because the CSP forbids inline
  scripts, which sets the attributes before first paint.
- **Telegram.** System mode resolves from Telegram's `colorScheme` and `themeChanged`, then
  `prefers-color-scheme`. Chrome colours come from the palette's `--chrome-top` and
  `--chrome-bottom`.
- **Timeline.** The Home week view (`src/lib/timeline.ts`) is a read-only projection of the
  queue (automatic publications and reminders) and published videos. It is not a second
  scheduler.

See [APPEARANCE.md](APPEARANCE.md).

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

## Publishing flow

```mermaid
sequenceDiagram
    participant U as Owner
    participant B as Bot
    participant P as PublishingService
    participant M as Meta API
    U->>B: 📲 Publish to Instagram
    B-->>U: confirmation (account · file · final caption)
    U->>B: ✅ Publish now
    B->>P: start() — INSERT publication (unique open row)
    P->>M: content_publishing_limit
    P->>M: POST /media (REELS, resumable) → container id (saved)
    P->>M: POST rupload…/{container} (file bytes)
    loop until FINISHED / ERROR / timeout
      P->>M: GET /{container}?fields=status_code
    end
    P->>P: save publish_requested_at
    P->>M: POST /media_publish (once)
    alt answer received
      M-->>P: media id → PUBLISHED (+ permalink)
    else timeout / 5xx
      P->>M: GET /{container} status_code
      M-->>P: PUBLISHED → PUBLISHED · otherwise UNCERTAIN (user checks/finishes)
    end
    P-->>B: result → message (notify/silent per preference)
```

## Publishing automation (V2.4)

`app/services/automation.py` decides **when** an authorized video may be published.
Publishing itself is always `PublishingService.start(..., schedule_id=…)`, the same
pipeline as a manual tap. Full user-facing behaviour:
[PUBLISHING_AUTOMATION.md](PUBLISHING_AUTOMATION.md).

```mermaid
stateDiagram-v2
    [*] --> SCHEDULED: enroll (link accepted in an auto mode)<br/>or schedule a single video
    SCHEDULED --> PAUSED: pause item
    PAUSED --> SCHEDULED: resume item
    SCHEDULED --> CLAIMED: due · atomic claim
    CLAIMED --> PUBLISHING: publication row created (same transaction)
    CLAIMED --> SCHEDULED: restart / busy account
    PUBLISHING --> PUBLISHED
    PUBLISHING --> UNCERTAIN: ambiguous (reconcile, never retried)
    PUBLISHING --> SCHEDULED: safe failure, attempts < 3
    PUBLISHING --> FAILED: retries exhausted / invalid
    PUBLISHING --> HELD: auth rejected
    SCHEDULED --> HELD: missed (policy hold) · Instagram unavailable
    SCHEDULED --> CANCELED: cancel · missed (policy cancel) · left the queue
    HELD --> SCHEDULED: reschedule
    FAILED --> SCHEDULED: reschedule
```

How it works:
- **Enrollment.** `DownloadService.submit` asks `enrollment_for_new_link()` and stores the
  answer as JSON in `jobs.auto_publish`. Nothing is enrolled later from settings: when the
  video is ready, `enroll(job, item)` reads only the job's decision.
- **Invariants.** These are enforced in the repositories, inside transactions:
  - at most one open schedule per video (a partial unique index);
  - a schedule only lives while its video is `QUEUED` (`MediaRepository.transition`
    cancels it when the video leaves);
  - one running publication per account (`AccountBusy`, for manual publications too);
  - a manual publication cancels the video's pending schedule;
  - an automatic publication requires its schedule to still be `CLAIMED`
    (`ScheduleSuperseded`), so a reschedule or cancel that wins the race always takes
    effect.
- **Worker.** `run_forever()` ticks every 30 s or when poked. Each tick:
  1. settles finished publications;
  2. sends upcoming notices (claimed once);
  3. stops here if automation is paused;
  4. holds due items if Instagram is unavailable;
  5. applies the missed policy to items first seen more than 15 min late;
  6. starts at most one publication, respecting spacing. The spacing anchor is the latest
     non-failed publication (manual or automatic) and the last scheduled slot; overdue
     backlogs get at least 5 min between posts.
- **Restarts.** `recover()` releases `CLAIMED` schedules that have no publication.
  Publications interrupted before `media_publish` come back as `INTERRUPTED` and return to
  their schedule, so the missed policy applies.

## X / Twitter adapter

`app/downloaders/x.py` normalises every supported form to
`https://x.com/<user|i>/status/<id>[/video/<n>]`. The duplicate key is the post ID for the
first video and `<id>/<n>` for the others. yt-dlp returns a post with several videos as a
playlist. RepostKit always downloads one entry (`--playlist-items n`) and records the
playlist size (`media_count`), so the card can offer the remaining videos. `t.co` is
resolved with the same hop-by-hop safety rules. Because it is a generic shortener, it may
lead to another supported platform. An off-platform target is rejected without being
fetched.

## Reddit adapter (V2.2, downloading disabled in V2.3)

Since V2.3 `RedditAdapter.unavailable_reason()` returns a fixed "not currently supported"
message because `DOWNLOADS_ENABLED = False`, so Reddit goes down the same "recognised,
not collectable" path as Threads: the bot and `/api/jobs` answer without creating a job,
and `download()` refuses (non-transient `UNSUPPORTED`, no subprocess) for any job that
reaches it anyway. Everything below is the dormant extractor, still covered by offline
tests via `RedditAdapter(enabled=True)`.

`app/downloaders/reddit.py` accepts post, user-post, comment, gallery, `redd.it`,
app-share (`/r/<sub>/s/<code>`) and video (`v.redd.it/<id>`, `/video/<id>`) links. Every
post form normalises to `https://www.reddit.com/comments/<id>/`, and the source ID is the
lowercase post ID, so a post is a duplicate however it was shared. Share and video links
are resolved hop by hop with the usual safety rules.

Downloads pass `--use-extractors reddit`. A link post that points to YouTube or anywhere
else is therefore never followed: there is no server-side request forgery through a
`url_transparent` result. Reddit serves DASH video and audio separately. With FFmpeg the
format selector is `bv*+ba/b` and the two are merged by stream copy. Without FFmpeg it
falls back to `b[ext=mp4]/b`. `YtDlpAdapter.can_merge()` decides which. The subreddit is
stored in `media_items.community` (`r/<name>`); the poster is shown as `u/<name>` through
`creator_handle()`. `reddit_error()` rewrites yt-dlp failures into Reddit-specific
messages (no hosted video, still processing, login wall, FFmpeg missing).

## Threads adapter (V2.2)

`app/downloaders/threads.py` recognises and normalises Threads links. It returns
`unavailable_reason()` while the installed yt-dlp has no Threads extractor (checked once
against the installed yt-dlp's extractor list, cached). The bot, the API's inspect/submit routes and
diagnostics consult `unavailable_reason()`: links are named, explained and never turned
into jobs. If a job reaches the adapter anyway (for example, a resumed job), it fails
cleanly with `UNSUPPORTED`. When yt-dlp gains an extractor, the same adapter downloads
through it, restricted with `--use-extractors`. See [PLATFORMS.md](PLATFORMS.md#threads)
for why there is no workaround.

## Save Video delivery (V2.2)

`Presenter.deliver_video()` is the one delivery path for the classic **📥 Save Video**
button and the Mini App. It reuses a cached Telegram `file_id`. Otherwise it uploads the
original with `sendVideo` when it's natively playable and within the upload limit, sends
it as a document when it isn't playable inline, and sends the labelled preview when the
original is too large. It returns a `VideoDelivery` (outcome, status, `as_video`).

In the Mini App, `POST /api/media/{id}/send` hands the work to `DeliveryManager`. The
manager joins a send already in flight, answers "already sent" for 20 s afterwards
(unless `again: true`), limits each user to 12 sends a minute and runs 2 uploads at once.
The request waits up to 8 s, then returns `202` with the state, and the app polls
`GET /api/media/{id}/send`. The destination is always the signed-in owner's own chat.
Exceptions are logged and never returned to the client.

## Adding a platform

1. Create `app/downloaders/<platform>.py` with a subclass of `YtDlpAdapter` (or
   `PlatformAdapter` for a non-yt-dlp source): set `platform`, `display_name`, `emoji`,
   `hosts`, optional `short_hosts`/`creator_fields`, and implement `parse()` to return a
   `ParsedLink` with a canonical URL and source ID (raise `UnsupportedUrl` otherwise).
2. Register it in `default_adapters()` and add its name/emoji to `PLATFORM_NAMES`/
   `PLATFORM_EMOJI` in `app/downloaders/__init__.py` (and `HANDLE_PREFIX` if creators
   aren't `@handles`). Add the hosts to the candidate regex in `app/downloaders/urls.py`.
3. Set `extractors = ("<yt-dlp extractor>",)` so downloads can't wander to other sites.
4. Override `unavailable_reason()` if collection can be impossible in some environments.
5. Add a glyph for the Mini App in `frontend/src/components/ui.tsx` (`PlatformGlyph`).
6. Add URL tests (see `tests/test_reddit_threads.py`) and scripted yt-dlp scenarios in
   `tests/fake_ytdlp.py`.

The pipeline, duplicate detection, library filters and diagnostics pick it up automatically.

## Schema changes

Append a new SQL script to `MIGRATIONS` in `app/database/schema.py`. Migrations run inside a
transaction at startup and are tracked with `PRAGMA user_version`; never edit old scripts.

| Version | Release | Changes |
|---|---|---|
| 1 | 1.0 | Initial schema |
| 2 | 1.1 | `media_items.media_count`; `publications` (+ partial unique index for open publications); `chat_messages`. Additive only. |
| 3 | 2.2 | `media_items.community` (e.g. the subreddit). Additive; existing rows keep `NULL`. |
| 4 | 2.4 | `publish_schedules` (+ partial unique index: one open schedule per video); `jobs.auto_publish`; `publications.origin`, `schedule_id`, `error_kind`. Additive; nothing is enrolled. |

V2.0 adds **no migration**; V2.2's `video_save_method` preference likewise lives in the
`settings` table. New preferences (interface mode, theme, reduced motion,
library view) live in the existing `settings` key/value table with defaults.
