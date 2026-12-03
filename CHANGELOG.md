# Changelog

All notable changes to RepostKit. Versions follow [semantic versioning](https://semver.org/).

## [2.2.0] — Unreleased

### Added
- **Save Video sends to Telegram.** In the Mini App, **Save Video** now sends the stored
  video to your private chat with the bot as a native Telegram video. From there,
  Telegram's own save option puts it in Photos (iPhone) or Gallery (Android). Before,
  iOS saved it to the Files app. The button shows *Sending… → Sent to Telegram* or
  *Delivery failed — Retry*, with **Send again** and **Close app**. Repeated taps join
  the send already running, closing the app doesn't cancel it, and Telegram's cached
  copy is reused when available. Large originals fall back to the labelled preview;
  formats that can't play inline are sent as a file.
- **Download File** stays available (⋯ menu). A new setting, **Settings → Telegram →
  Save Video button** (`video_save_method`: *Telegram chat*, the default, or *Download
  file*), picks the main action.
- API: `POST /api/media/{id}/send` now delivers videos through a delivery manager
  (in-flight joining, a 20 s repeat guard, 12 sends a minute, 2 uploads at once) and
  returns `202` while it works. `GET /api/media/{id}/send` reports the state.
- **Reddit** collection: post, user-post, comment, gallery, `redd.it`, app-share
  (`/r/<sub>/s/<code>`) and `v.redd.it` links, all normalised to one canonical post for
  duplicate detection. DASH video and audio are merged by FFmpeg (stream copy), with a
  single-file fallback without FFmpeg. The subreddit is stored and searchable and appears
  on cards and in the Mini App, as does the poster as `u/<name>`. The new caption
  variable `{community}` holds the subreddit. Errors are worded for Reddit (no hosted
  video, still processing, login required, FFmpeg needed). Downloads are restricted to
  yt-dlp's Reddit extractor, so link posts can't redirect them elsewhere.
- **Threads** links (`threads.com`, `threads.net`, `/t/` share links) are recognised and
  named. They're explained instead of collected, because Threads requires sign-in and
  yt-dlp has no Threads extractor. No job is created, and other links in the same
  message are still collected. Collection turns on automatically if a future yt-dlp adds
  an extractor. Diagnostics shows the state.
- Mini App: platform glyphs for Reddit and Threads, the platform filter as wrapping chips,
  a subreddit pill and "no audio" detail, and Add Video marking links that can't be
  collected.
- Docs: [docs/PLATFORMS.md](docs/PLATFORMS.md) (status table, formats, limitations, live
  tests), Save Video in [docs/MINI_APP.md](docs/MINI_APP.md), Reddit, Threads and Save
  Video troubleshooting, a rewritten README with real screenshots and diagrams
  (`docs/assets/`), `CONTRIBUTING.md`, `SECURITY.md`, and issue and pull-request
  templates.
- Tests: about 110 new Python tests (delivery, Reddit/Threads parsing, safety and
  failures, a real yt-dlp + FFmpeg merge, pipeline, API and bot integration, migration
  from 2.0) and 9 new Playwright tests (Save Video success, failure and retry, Download
  File, the preference, 320–430 px fit, the Reddit filter).

### Changed
- The classic bot's **📥 Save Video** and the Mini App share one delivery path
  (`Presenter.deliver_video`).
- Creators are shown with the platform's own prefix (`@name`, or `u/name` on Reddit)
  everywhere.
- Action rows size buttons by their labels, so *Approve / Queue / Reject* never truncate
  from 320 px to 430 px. This fixes a clipped row at 320 px from 2.0.
- The development server seeds one Reddit demo item and can simulate delivery failures.

### Database
- Migration 3 (additive): `media_items.community`. Existing rows and settings are kept,
  and the new preference defaults to *Telegram chat*.

## [2.0.0] — 2026-12-02

### Added
- **Telegram Mini App** (optional, off by default), served by an aiohttp server in the bot
  process and built with React + TypeScript + Vite:
  - Home: real counts, active downloads, up next, recent videos and a guided start.
  - Add video: platform detection as you type, duplicate and in-progress warnings.
  - Library: grid/list, search, status chips with counts, filters, sorting, multi-select
    bulk actions with confirmation, and infinite scrolling with lazy posters.
  - Video detail: native playback (original or labelled preview), contextual actions,
    an undoable reject, caption editor with presets/hashtags and a 2200 limit, download,
    send to Telegram, and Instagram publishing through the existing state machine.
  - Queue: drag and up/down reordering with server-side conflict checks, reminder
    scheduling, and an upcoming view grouped by day.
  - Activity: live progress (real values only), failure details, retry, and history.
  - Settings: theme, reduced motion, interface mode, downloads, content, notifications,
    chat cleanup, storage, accounts, diagnostics and the captions manager.
  - Telegram integration: theme sync, header/bottom-bar colours, BackButton, haptics, safe
    areas, closing confirmation for unsaved edits, deep links, and version-gated features.
- **Interface modes**: Classic (default, also for existing installs) or Mini App. Switch
  from ⚙️ Settings → 🖥️ Interface or inside the app. Commands `/app`, `/classic`, `/dashboard`.
  In Mini App mode, the chat menu button opens the app and `/menu` shows a launcher.
- JSON API (`/api/*`) with server-side Telegram `initData` verification, in-memory
  sessions, same-origin writes, rate limits, strict security headers and signed,
  expiring media URLs with Range support.
- `python -m app devserver`: browser development on 127.0.0.1 with isolated demo data and
  a mock Telegram client, and no real bot token.
- Diagnostics: a Mini App row (configuration and local health). `check` shows the
  Mini App settings.
- Tests: 73 new Python tests (auth, API, security, interface modes) and 16 Playwright
  end-to-end tests (including widths from 320 px to 1280 px). CI builds the frontend,
  checks that the committed build is current, and runs the end-to-end suite.
- Docs: [docs/MINI_APP.md](docs/MINI_APP.md) (setup, tunnels, BotFather, security,
  development, troubleshooting).

### Changed
- Media lifecycle actions moved into a shared `MediaActions` service used by the bot and the
  API (same rules and messages). Transitions to the current status are idempotent.
- Docker Compose publishes the Mini App port on `127.0.0.1` only.

### Migration
- No database migration. New preferences are stored in the existing settings table, with
  defaults that keep the classic interface. Nothing is exposed unless you set
  `MINI_APP_ENABLED=true` and provide your own HTTPS address.

## [1.1.0] — 2026-12-02

### Added
- **X / Twitter collection**: `x.com`, `twitter.com`, `mobile.`/`m.` hosts, `/i/web/status`,
  `/statuses`, `/status/<id>/video/<n>`, tracking parameters, URLs inside shared text, and
  safely resolved `t.co` links (which may lead to TikTok/Instagram too). Posts with several
  videos: the first is collected, and **➕ Video n/N** buttons collect the others as
  separate items. GIF-style videos are supported. X is in library filters and diagnostics.
- **Instagram Reels publishing (optional, manual)** through Meta's official API (Facebook
  Login + resumable upload of the stored original). Confirmation screen with account, file
  and final caption. Progress (Preparing / Uploading / Processing / Publishing), results
  with permalink, error details and retry. `/instagram` connection screen: Not configured /
  Configured but unverified / Connected / Authentication expired / Unavailable /
  Operationally verified.
- Duplicate-safe publishing: one open publication per video (database-enforced), persisted
  container IDs, no blind retries, `UNCERTAIN` state with read-only reconciliation, and
  "finish" that reuses the same container. Restart recovery never publishes.
- **Notification preferences** per event (notify / silent / off), defaulting to quiet
  progress and audible outcomes.
- **Chat cleanup** (opt-in): auto-remove short notices and reviewed video cards, remove
  your link messages after collection, replace old dashboards, and **Clean Up Now** /
  `/cleanup`. Telegram messages only, within Telegram's 48 h limit.
- Diagnostics: X extraction status and failures, Instagram connection and token-expiry
  warnings, publishing jobs (in progress / uncertain / failed / last), notification and
  cleanup status. Exports include publication failures with Meta error codes.
- Optional read-only live checks: `REPOSTKIT_LIVE_X_URL`, `REPOSTKIT_LIVE_INSTAGRAM_CHECK`.

### Changed
- Download failures and duplicates now follow notification preferences. A *notify* outcome
  is sent as a new message, because Telegram doesn't notify for edits.
- Reminder text and queue screen explain manual publishing vs. reminders.
- Clearer settings and storage descriptions for media retention vs. chat cleanup.
- Redaction also covers Meta access tokens.

### Fixed
- An interrupted discard (bot stopped between recording and deleting files) is now completed
  at the next maintenance run, keeping the database and the disk consistent.

### Database
- Migration 2 (additive): `media_items.media_count`, `publications`, `chat_messages`.
  Existing data and preferences are unchanged.

## [1.0.0] — 2026-12-01

First release: TikTok and Instagram collection, review workflow, library, posting queue
and reminders, captions, duplicate detection, diagnostics, storage management, Docker.

## Commit history

| Commit | Tag | Summary |
|---|---|---|
| `cdc89e6` | `v1.0.0` | RepostKit v1: self-hosted Telegram bot for collecting and queueing short videos — TikTok/Instagram adapters (yt-dlp), safe URL parsing, persistent download pipeline with retries and recovery, FFmpeg previews/thumbnails, review workflow, library, posting queue with at-most-once reminders, caption presets and hashtag groups, duplicate detection, diagnostics with redacted export, storage/retention, owner-only access, Docker. |
| `706d2e5` | — | RepostKit V1.1 feature work: X/Twitter adapter (incl. `t.co`, multi-video posts), optional manual Instagram Reels publishing via Meta's official API with duplicate-safe state machine and reconciliation, notification preferences, opt-in Telegram chat cleanup, diagnostics extensions, Meta token redaction, interrupted-discard repair, schema migration 2, 131 new tests, documentation. |
| *(this commit)* | `v1.1.0` | Release V1.1.0: changelog commit history. |
