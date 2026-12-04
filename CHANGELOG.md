# Changelog

All notable changes to RepostKit. Versions follow [semantic versioning](https://semver.org/).

## [2.5.0] — Unreleased

**Visual Identity & Design System.** This release changes presentation only. Publishing,
scheduling, downloading and the Instagram service are unchanged, and **changing the
theme never touches publishing modes, schedules or the automation pause.**
See [docs/APPEARANCE.md](docs/APPEARANCE.md).

### Added
- **Three theme collections, each with Light, Dark and System modes:**
  - **Obsidian** (default), industrial minimalism;
  - **Glacier**, soft futurism;
  - **Studio**, editorial minimalism.
- **Settings → Appearance** with live mini-previews of every collection, a colour-mode
  switch, Reduce motion and a preview built from real components on sample data.
- **Persistence and startup:**
  - The choice is saved on the server (`theme_family` plus the existing `theme`), so it
    follows you across devices.
  - A local cache and a small boot script paint it before the app starts, with no flash
    of the default theme.
  - System mode follows Telegram, then the device.
- **Telegram integration.** Header, background and bottom-bar colours are synced to the
  active theme (feature-detected).
- **A centralised token system** (`frontend/src/styles/tokens.css`): colours, materials,
  typography, radii, spacing, layout and motion, all semantic.
- **Bundled fonts**, no CDN: Geist, Geist Mono, Inter and Newsreader (all OFL-1.1, variable
  woff2). Numbers use tabular figures, and CJK and emoji fall back to system fonts.
- **Navigation shell.** The bottom tab bar stays on phones. Tablets get an icon rail.
  Desktop gets a sidebar with counts and a Collect button, which collapses to the rail
  (with tooltips) and remembers that per device.
- **Home dashboard:**
  - a status header showing Instagram and the publishing mode;
  - an integrated collect field and a compact metrics strip (real data only);
  - an **Up next** card with a countdown that tells an *Automatic publication* apart from
    a *Reminder only*;
  - a **weekly timeline** built from existing schedules (week navigation; tap a day to
    list its items);
  - an automation panel with pause/resume;
  - an adaptive recent-media strip or grid.
- **Queue:**
  - a summary of queued, automatic, reminder and unscheduled items;
  - rows that state *Auto*, *Reminder* or *Manual review*;
  - a schedule view grouped into *Needs attention*, *Paused*, each day, and *Not
    scheduled*.
- **Activity.** Events are grouped by day, each with an icon and a text tag.
- **Tests:**
  - token completeness and WCAG AA contrast for all six appearances;
  - appearance helpers, the timeline and week maths in a non-UTC zone;
  - Playwright: switching, persistence, Telegram System mode, explicit override, theme
    changes not mutating automation, queue or captions, sidebar collapse, rail and tab
    bar, and 320 px in every collection;
  - an opt-in visual QA matrix (`E2E_VISUAL=<dir>`) covering six appearances across eight
    viewport sizes.

### Changed
- Settings is regrouped: Appearance, Content & schedule, Publishing, Telegram, System and
  About. Theme and Reduce motion moved into the Appearance page.
- Library, Video, Queue, Activity and Settings are restyled on the new tokens. Layout,
  actions and behaviour are unchanged.

### Backend
- One new setting, `theme_family` (`obsidian` | `glacier` | `studio`, default `obsidian`).
  It is validated and stored in the existing settings table. No migration.
- `theme-boot.js` is added to the static whitelist and served with `no-cache`.

## [2.4.0]

**Publishing Automation.** RepostKit can now publish to Instagram on its own, but only
when you turn that on. **Manual Review stays the default.** Installing, updating,
migrating or restarting never enables anything.
See [docs/PUBLISHING_AUTOMATION.md](docs/PUBLISHING_AUTOMATION.md).

### Added
- **Publishing modes.**
  - **Manual Review** is the default and is unchanged.
  - **Instant Auto-Publish** publishes as soon as processing finishes.
  - **Delayed Auto-Publish** waits 5/15/30 min, 1/2/6/12 h, 1/2/7 days, or a custom delay
    from 1 minute to 30 days, counted from processing completion.
  - Enabling a mode requires an explicit confirmation. It shows the account, delay,
    spacing, caption behaviour and missed-publication rule, plus an authorization
    statement.
  - The decision is made once, when a link is accepted, and stored with the download.
    Nothing already in the library is ever enrolled.
- **Individual automatic scheduling, in any mode.** Use presets, an exact date and time,
  or typed text in the classic bot. A confirmation shows the account, local time and
  caption. **Reminders stay separate and never publish.**
- **Queue integration.** Automatic items show a status pill (*Auto-Publish scheduled*,
  *Paused*, *Publishing*, *Needs attention*…), their local time and a countdown. Actions:
  Edit Caption, Reschedule, Publish Now, Pause/Resume, Cancel (keeps the video and
  caption), Return to Manual Review, View Video. Items that are already publishing say
  they can no longer be canceled.
- **Global pause/resume.** Available in the Mini App, the classic dashboard and the new
  `/pause` and `/resume` commands. It persists across restarts, and it doesn't affect
  downloads or manual publishing. Resuming reports overdue items.
- **Space Out Automatic Posts.** Choose Off, 5/15/30 min, 1/2/6/12/24 h, or a custom value
  of up to 7 days. Manual publications count toward the gap.
- **Caption behaviour** for automatic posts: the video's default caption, a specific
  preset, a random preset, attribution only, or no caption. It is rendered once and stays
  editable until publishing. A deleted preset falls back to the default caption.
- **Missed-publication rule.** *Hold for review* (default), *Publish when available* (one
  at a time, at least 5 minutes apart), or *Cancel*. A 15-minute grace period applies.
- **Notifications.**
  - New: *automatic publication scheduled*, *upcoming* (off/5/15/30/60 min before) and
    *missed or held*.
  - Unchanged: success (with the Reel link) and failure.
  - Each is sent once.
- **Mini App.**
  - *Settings → Publishing automation*: mode cards, status, master pause, preferences.
  - A paused banner with Resume on Home and the Queue.
  - **Next automatic publication** on Home.
  - An automatic-publication card and actions on the video page.
- **Classic dashboard.**
  - `/automation` (`/auto`) with mode, pause, preferences and the scheduled list.
  - 🤖 **Auto-Publish…** on video cards.
  - Publishing status on the dashboard.
- **Diagnostics.** They now cover:
  - the publishing mode, the scheduler's health and the last automatic publication;
  - the open schedules (in the exported report);
  - manual vs automatic origin for each publication.
- **API.** All routes need a session:
  - `GET /api/automation`;
  - `PUT /api/automation/mode`;
  - `POST /api/automation/pause|resume`;
  - `POST /api/media/{id}/auto-schedule` (with `preview`);
  - `PUT|DELETE /api/schedules/{id}`;
  - `POST /api/schedules/{id}/pause|resume`.
- **Dev server.** `--simulate-instagram` adds an offline simulated account, used by the
  Playwright suite. It never contacts Meta.
- **Tests.**
  - 52 new Python tests, run against scripted fakes and a deterministic clock. They cover:
    - defaults, confirmation and no retro-enrollment;
    - delays, captions and presets;
    - reminders vs publishing;
    - reschedule/cancel races and pause;
    - missed policies, spacing and account concurrency;
    - ambiguous outcomes, bounded retries, auth holds and restart recovery;
    - retention, DST, API auth and validation;
    - the classic commands.
  - 3 Playwright tests, including mobile, light/dark and 320px.

### Changed
- **One publication per Instagram account at a time**, manual or automatic. A manual
  publish while another is running is refused with a clear message, instead of running
  both.
- Videos with an open automatic schedule or publication are excluded from retention
  cleanup.
- Leaving the queue cancels a pending automatic schedule. The video and its caption are
  kept. This covers unqueue, mark published, *Move to end* and manual publishing.
- A queued video can be returned to manual review (*Queued → Pending review*).
- Calendar times are built in a DST-safe way. A time skipped by the spring-forward change
  moves forward; a time repeated in the fall-back hour uses the first occurrence.
- Publication rows record their origin (`manual`/`auto`), the schedule and the error
  category.

### Database
- Migration 4 (forward-only, non-destructive):
  - adds `publish_schedules`;
  - adds `jobs.auto_publish`;
  - adds `publications.origin`, `schedule_id` and `error_kind`.
- Existing data is untouched and nothing is enrolled.

## [2.3.0] — Unreleased

**Stability & Quality of Life.** A focused update: correct local times, tidier Activity,
honest previews, and Reddit downloading intentionally switched off. TikTok, Instagram
and X (Twitter) collection and the Instagram publishing workflow are unchanged.

### Added
- **Timezone picker with device detection.** *Settings → Content & schedule → Timezone*
  lists zones by city with their current offset (for example *New York · GMT-5*). When
  the device's zone differs from the configured one, a one-tap **Use this device's
  timezone** appears. Any valid IANA zone can be stored. It is saved on the server, so
  the Classic bot and the Mini App show the same times.
- **Activity management.** Dismiss a failed or duplicate download with its ✕, mark every
  failure as read with **Dismiss all**, remove single history entries, and **Clear
  history**. Bulk actions ask for confirmation first. The Activity badge updates
  immediately. Clearing hides old entries without deleting them, and never touches
  videos, captions, favourites, the queue, publications or downloads in progress. The
  Classic activity log follows the same cleared state.
- API: `POST /api/activity/dismiss-all`, `POST /api/activity/clear`,
  `DELETE /api/events/{id}` (all session-protected).
- Tests: 27 new Python tests (time zones and daylight saving time, midnight
  boundaries, countdowns, unsupported Reddit submissions, activity dismissal and badges,
  preview sizing with real FFmpeg), 13 frontend unit tests run with Node's built-in test
  runner (`npm test`, no new dependencies, also in CI), and 3 Playwright tests. The
  Reddit tests were updated for the new behaviour, and the dormant extractor keeps its
  offline coverage.

### Changed
- **Compatibility previews are sized from the source.** When an original has to be
  converted for playback (for example HEVC or VP9 to H.264), the preview's bitrate is now
  capped at about twice the source's (with a 600 kbps floor), instead of always using
  the 720p cap. On the clip that prompted this, a 285 KB HEVC original, the preview went
  from 2.9 MB to 0.7 MB, still H.264/AAC at 720p. High-bitrate sources and Telegram's
  size limit are handled exactly as before. Compatible originals still play directly.
- Previews are labelled accurately. "Smaller preview" is used only when the preview is
  smaller. Otherwise the Mini App and the Classic card say it is an H.264 copy made for
  compatibility and name the original's codec.
- The custom reminder picker is pre-filled in the configured timezone, which is also how
  the server reads it.
- Supported-platform hints in the bot, the Mini App and the API now list TikTok,
  Instagram and X (Twitter).

### Fixed
- **Absolute times showed in UTC** (for example 9:38 PM on Dec 3 appeared as 2:38 AM on
  Dec 4). Storage and formatting were correct, but the effective zone was UTC (from
  `TZ` in `.env`), and the Mini App's timezone picker couldn't change it: it received
  the zone list as plain strings and rendered empty rows. Times are still stored in UTC
  and converted exactly once, with an IANA zone, so standard and daylight time apply
  automatically. Relative countdowns were already correct and are unchanged.
- `test_token_expiry_warnings` failed every evening west of UTC, because it compared a
  local date with the service's UTC date.

### Deprecated
- **Reddit downloading is intentionally disabled.** Extraction was unreliable, because
  Reddit refuses logged-out access from many networks, and Reddit saw little practical
  use. Reddit links are still recognised, like Threads links, and answered with "Video
  downloading from Reddit is not currently supported by RepostKit." No yt-dlp or FFmpeg
  process runs, no job is created, nothing is retried, and nothing counts as a failure.
  Reddit videos already in the library are unaffected. This is a deliberate product
  decision, not a regression. The adapter and its offline tests are kept, and
  `DOWNLOADS_ENABLED` in `app/downloaders/reddit.py` restores support.

### Database
- No migration. The *Clear history* cutoff (`activity_cleared_at`) is stored in the
  existing settings table, and 2.2 databases open unchanged.

## [2.2.0] — 2026-12-03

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
