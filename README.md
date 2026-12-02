# RepostKit v2.0

**Discover. Collect. Approve. Publish.**

![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)
![aiogram](https://img.shields.io/badge/aiogram-3-2CA5E0)
![Docker](https://img.shields.io/badge/docker-ready-2496ED)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

RepostKit is a lightweight, open-source, self-hosted Telegram bot for content curators,
meme pages and social media operators. Share a TikTok, Instagram or X (Twitter) link with
your bot and it downloads the video, keeps the original safely on your machine, and gives
you a clean Telegram interface to review, caption, queue and retrieve it — and, optionally,
publish it to Instagram as a Reel through Meta's official API when *you* confirm it.

**New in V2:** an optional **Telegram Mini App**, a touch-friendly app inside Telegram with
a library grid, video playback, a drag-to-reorder queue, live download progress and every
setting, running on the same data as the bot. Use whichever interface you prefer, and
switch at any time. See [Mini App](#mini-app-v2).

> RepostKit is for content you own or are authorised to download and redistribute. It does
> not bypass private accounts, logins, DRM or download restrictions.

---

## Contents

- [Why RepostKit](#why-repostkit)
- [Features](#features)
- [Supported platforms](#supported-platforms)
- [What it looks like](#what-it-looks-like)
- [Quick start](#quick-start)
- [Installation](#installation) · [BotFather](#create-your-bot-with-botfather) · [User ID](#find-your-telegram-user-id)
- [Configuration reference](#configuration-reference)
- [Commands](#commands)
- [Workflows](#workflows)
- [Mini App (V2)](#mini-app-v2)
- [Instagram publishing](#instagram-publishing) · [Notifications & chat cleanup](#notifications-and-chat-cleanup)
- [Diagnostics](#diagnostics)
- [Updating dependencies](#updating-dependencies)
- [Architecture](#architecture)
- [Security](#security)
- [Known limitations](#known-limitations)
- [Roadmap](#roadmap) · [Contributing](#contributing) · [License](#license)

Detailed guides: [Setup](docs/SETUP.md) · [Architecture](docs/ARCHITECTURE.md) ·
[Troubleshooting](docs/TROUBLESHOOTING.md) · [Mini App](docs/MINI_APP.md) · [Instagram publishing](docs/INSTAGRAM_PUBLISHING.md) ·
[Roadmap](docs/ROADMAP.md) · [Changelog](CHANGELOG.md) · [V2 report](docs/V2_DEVELOPMENT_REPORT.md)

## Why RepostKit

The usual workflow for reposting a short video is tedious: copy the link, open a
downloader website, download, find the file, save it to the camera roll, open Instagram,
prepare the post. RepostKit turns that into:

1. Find a video on TikTok, Instagram or X.
2. Tap **Share → Telegram → your RepostKit bot** (or paste the link).
3. Keep scrolling. RepostKit downloads, validates and stores the video and replies with a
   playable preview and action buttons.
4. Later, review your collection, approve or queue videos, fix captions, and retrieve the
   file when you post — or tap **📲 Publish to Instagram** and confirm.

Everything happens inside Telegram, with no port forwarding. The classic bot needs no
public server. The optional Mini App needs an HTTPS address that you choose, for example
a Cloudflare Tunnel.

## Features

- **One-tap collection** — send a link (with or without surrounding text, tracking
  parameters or short-link redirects) and the bot does the rest.
- **Original quality kept** — the original file is stored untouched. When it is too big
  for Telegram or not natively playable, an H.264/AAC preview is generated separately.
- **Review workflow** — approve, reject, save, queue, edit captions or discard, one video at
  a time with previous/next navigation.
- **Media library** — paginated, filterable by platform and status, sortable by date.
- **Posting queue** — reorder, plan posting times, get reminders with the video and caption
  ready, mark as published. Reminders survive restarts and are never sent twice.
- **Instagram publishing (optional, V1.1)** — publish an approved or queued video as a Reel
  through Meta's official API, after a confirmation that shows the final caption and the
  destination account. Duplicate-safe (see [Instagram publishing](#instagram-publishing)).
- **Notification preferences (V1.1)** — choose notify / silent / off per event; progress
  updates are always quiet.
- **Chat cleanup (V1.1, opt-in)** — auto-remove short notices and reviewed video cards,
  replace old dashboards, or tidy the chat on demand. Never deletes videos or records.
- **Captions** — presets with `{creator}`, `{platform}`, `{source_url}`, `{original_caption}`
  variables, a default or random preset, reusable hashtag groups, per-video overrides and
  one-tap "Get Caption" for copying.
- **Duplicate detection** — by platform media ID, canonical URL and SHA-256 file hash, with
  an explicit "Download Again" option.
- **Diagnostics** — `/health` dashboard and a one-tap, credential-redacted diagnostic report
  for when a platform changes and extraction breaks.
- **Failure recovery** — failed jobs keep their URL and error, can be retried, and are never
  silently dropped. Transient errors retry automatically (bounded). Jobs interrupted by a
  restart resume automatically.
- **Storage management** — usage report, temporary-file cleanup, optional retention policy
  that never touches pending, approved, queued or ⭐ saved videos.
- **Single-owner security** — allowlisted Telegram user IDs; everyone else is blocked on
  every message and button.
- **Easy deployment** — plain Python or Docker Compose, long polling, SQLite, only two
  required settings.

## Supported platforms

| Platform  | Supported in V1                                                                 |
|-----------|----------------------------------------------------------------------------------|
| TikTok    | Videos: `tiktok.com/@user/video/…`, `vm.tiktok.com/…`, `vt.tiktok.com/…`, `tiktok.com/t/…`, `m.tiktok.com/v/….html`, embed links |
| Instagram | Reels and video posts: `/reel/…`, `/reels/…`, `/p/…`, `/tv/…`, `/<user>/reel/…`, `/share/…` links |
| X (Twitter) | Posts with video or GIF-style video: `x.com/<user>/status/<id>`, `twitter.com/…`, `mobile.`/`m.` variants, `/i/web/status/…`, `/status/<id>/video/<n>`, `t.co/…` short links (resolved safely) |

**X posts with several videos:** the first video is collected; the card shows
**➕ Video 2/3…** buttons to collect the others as separate library items (each with its own
duplicate check). `…/video/<n>` means the n-th *video* of the post.

Not supported: TikTok photo/slideshow posts, Instagram stories, profiles, X image-only
posts, Spaces and protected/age-restricted posts (unless your own cookies entitle you), and
any private or login-restricted content you aren't entitled to. Adding YouTube Shorts or
Reddit later is a self-contained change (see
[Architecture](docs/ARCHITECTURE.md#adding-a-platform)).

Extraction is powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp). Platforms change
often; when downloads start failing, [update yt-dlp](#updating-dependencies).

## What it looks like

*Illustrative examples of the Telegram messages (not screenshots).*

```
RepostKit
Discover. Collect. Approve. Publish.

System: 🟢 Online
🕓 Pending review: 7
📅 Queued videos: 12
⭐ Saved videos: 24
📤 Published: 148
⚠️ Failed jobs: 1
💾 Storage used: 1.2 GB

[🕓 Review Videos (7)] [📅 Posting Queue (12)]
[📚 Media Library]     [🕘 History]
[✍️ Caption Presets]   [⚙️ Settings]
[📲 Instagram]         [🧽 Tidy Chat]
[🩺 Diagnostics]       [❓ Help]
```

After you share a link, a single status message updates in place
(`⏳ Queued → 🔎 Retrieving → ⬇️ Downloading 45% → ⚙️ Processing → 🖼️ Preparing preview`)
and is replaced by the video:

```
🎬 Video ready

Source: 🎵 TikTok
Creator: @originalcreator
Duration: 00:24 · Resolution: 1080 × 1920
File size: 8.4 MB
Status: 🕓 Pending review

Suggested caption:
│ Credit: @originalcreator

[✅ Approve]      [📅 Add to Queue]
[✏️ Edit Caption] [📋 Get Caption]
[📥 Save Video]
[🚫 Reject]       [🗑️ Discard]
[🔗 Original Source]
[🏠 Dashboard]
```

A failed download keeps your link:

```
❌ Download failed
Platform: Instagram
Error: The platform requires a login to view this video.

Your URL has been retained. You can retry this job later.

[🔁 Retry] [🔍 View Error]
[📤 Export Diagnostics] [✖️ Dismiss]
```

## Quick start

You need: a Telegram account, Python 3.12+ **or** Docker, and FFmpeg (bundled in Docker).

```bash
git clone https://github.com/ztxv/RepostKit.git
cd RepostKit
cp .env.example .env        # Windows (PowerShell): Copy-Item .env.example .env
# edit .env: set TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_ID
docker compose up -d
```

Open your bot in Telegram and send `/start`.

## Installation

### Local (Windows, macOS, Linux)

1. **Python 3.12 or newer** (3.13 / 3.14 recommended). On 3.12 use the latest patch release —
   early builds such as 3.12.2 have a `typing` bug that breaks aiogram (RepostKit prints a
   clear message if it detects it).
   - Windows: [python.org](https://www.python.org/downloads/) installer (tick "Add to PATH").
   - macOS: `brew install python@3.13` · Linux: your package manager.
2. **FFmpeg + FFprobe** (needed for previews, validation and merging Instagram streams):
   - Windows: `winget install Gyan.FFmpeg` (then open a new terminal), or download a build from
     [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) and either set `FFMPEG_PATH` to its `bin`
     folder or extract it so the files sit at `RepostKit/.tools/ffmpeg/bin/ffmpeg.exe` and
     `ffprobe.exe` (found automatically; `.tools/` is git-ignored).
   - macOS: `brew install ffmpeg` · Debian/Ubuntu: `sudo apt install ffmpeg`.
3. **Clone and install:**

   ```bash
   git clone https://github.com/ztxv/RepostKit.git
   cd RepostKit
   python -m venv .venv
   # Windows:   .venv\Scripts\activate
   # macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. **Configure:** `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`) and set
   `TELEGRAM_BOT_TOKEN` and `TELEGRAM_OWNER_ID` (see below).
5. **Check and start:**

   ```bash
   python -m app check   # validates config, storage, FFmpeg, yt-dlp and the Telegram token
   python -m app         # runs the bot (Ctrl+C to stop)
   ```

To keep it running in the background, use Docker, a systemd service, or Windows Task
Scheduler (see [docs/SETUP.md](docs/SETUP.md)).

### Docker

```bash
cp .env.example .env     # set TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_ID
docker compose up -d     # build and start in the background
docker compose logs -f   # follow logs
```

- FFmpeg/FFprobe are included in the image; the container runs as a non-root user.
- Data (database, media, logs) lives in the named volume `repostkit-data` and survives
  `docker compose down`, rebuilds and container recreation.
- `restart: unless-stopped` brings the bot back after reboots; a heartbeat-based
  `HEALTHCHECK` reports container health.
- Copy files out of the volume (e.g. originals too large for Telegram):
  `docker compose cp repostkit:/data/media/originals ./originals`
- Leave `FFMPEG_PATH`/`FFPROBE_PATH` unset for Docker.

### Create your bot with BotFather

1. In Telegram, open [@BotFather](https://t.me/BotFather) and send `/newbot`.
2. Choose a display name and a username ending in `bot`.
3. Copy the token (`123456789:AA…`) into `TELEGRAM_BOT_TOKEN`. Keep it secret — anyone with
   the token controls the bot. If it leaks, use `/revoke` in BotFather.

### Find your Telegram user ID

Easiest: put any number (e.g. `TELEGRAM_OWNER_ID=0`) in `.env`, start RepostKit, and message
your bot — it replies *"This RepostKit bot is private. Your Telegram user ID is …"*. Put that
number in `TELEGRAM_OWNER_ID` and restart. (Alternatively ask a bot such as @userinfobot.)
Multiple owners can be comma-separated.

## Configuration reference

Only the first two are required. Everyday preferences are changed from **⚙️ Settings** in
Telegram and stored in SQLite.

| Variable | Default | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | Bot token from BotFather. |
| `TELEGRAM_OWNER_ID` | — | Allowed Telegram user ID(s), comma-separated. |
| `TZ` | `UTC` | Default time zone for schedules (IANA name). Overridable in Settings. |
| `DATA_DIR` | `./data` | Database, media, temp files and logs. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `MAX_CONCURRENT_DOWNLOADS` | `2` | Initial parallel downloads (1–4). Overridable in Settings. |
| `TELEGRAM_API_BASE_URL` | — | URL of a self-hosted Telegram Bot API server (optional). |
| `TELEGRAM_UPLOAD_LIMIT_MB` | `50` | Largest file sent through Telegram (Bot API: 50; local server: up to 2000). |
| `MAX_FILE_SIZE_MB` | `500` | Largest video RepostKit will download. |
| `DOWNLOAD_TIMEOUT_SECONDS` | `300` | Hard limit per download attempt. |
| `PROCESSING_TIMEOUT_SECONDS` | `600` | Hard limit for FFmpeg preview encoding. |
| `FFMPEG_PATH` / `FFPROBE_PATH` | PATH, then `.tools/ffmpeg/bin` | FFmpeg/FFprobe binary or folder, if not on PATH. |
| `YTDLP_COOKIES_FILE` | — | Netscape cookies file for content requiring *your* login. Treat as a password. |
| `INSTAGRAM_ACCESS_TOKEN` | — | *Optional.* Meta access token for publishing. Treat as a password. |
| `INSTAGRAM_USER_ID` | — | *Optional.* Numeric Instagram professional account ID. |
| `INSTAGRAM_LOGIN_TYPE` | `facebook` | `facebook` (recommended: documented local-file upload) or `instagram`. |
| `INSTAGRAM_API_VERSION` | `v27.0` | Graph API version. |
| `INSTAGRAM_TOKEN_EXPIRES_AT` | — | *Optional* `YYYY-MM-DD`; enables expiry warnings for 60-day tokens. |
| `INSTAGRAM_SHARE_TO_FEED` | `true` | Also show published Reels in the profile grid. |
| `MINI_APP_ENABLED` | `false` | *Optional (V2).* Run the Mini App web server in the bot process. |
| `MINI_APP_PUBLIC_URL` | — | Public `https://` address that reaches the web server (tunnel/proxy). |
| `MINI_APP_HOST` | `127.0.0.1` | Interface the web server listens on (Docker sets `0.0.0.0` inside the container). |
| `MINI_APP_PORT` | `8080` | Port of the local web server. |

**Settings in Telegram:** download quality (Original / up to 1080p / up to 720p), preview
quality (720p / 480p), default caption behaviour (default preset / random preset / none),
hashtag defaults, time zone, duplicate detection, posting reminders, background error
alerts, retention (7 / 30 / 90 days / indefinitely), automatic media cleanup, concurrent
downloads (1–4), **🔔 Notifications** and **🧽 Chat Cleanup** (V1.1), and **🖥️ Interface**
(Classic Telegram or Mini App, V2). The Mini App's own preferences (theme, reduced motion,
library view) are stored in the same place.

## Commands

| Command | |
|---|---|
| `/start`, `/menu` | Dashboard (in Mini App mode: a launcher for the Mini App) |
| `/app` | Open the Mini App (V2) |
| `/classic`, `/dashboard` | Always the classic in-chat dashboard (V2) |
| `/review` | Review pending videos one by one |
| `/queue` | Posting queue |
| `/library` | Media library |
| `/history` | Videos marked as published, activity log, failed jobs |
| `/captions` | Caption presets and hashtag groups |
| `/settings` | Preferences and storage |
| `/health` | Diagnostics |
| `/instagram` | Instagram publishing status and connection check |
| `/cleanup` | Tidy up this chat (asks first) |
| `/help` | Help |
| `/cancel` | Cancel the current text input |

## Workflows

### Media lifecycle

```mermaid
stateDiagram-v2
    [*] --> RECEIVED: link shared
    RECEIVED --> DOWNLOADING
    DOWNLOADING --> PROCESSING
    PROCESSING --> PENDING_REVIEW: stored + validated
    RECEIVED --> FAILED
    DOWNLOADING --> FAILED
    PROCESSING --> FAILED
    FAILED --> RECEIVED: retry
    PENDING_REVIEW --> APPROVED
    PENDING_REVIEW --> QUEUED
    PENDING_REVIEW --> REJECTED
    APPROVED --> QUEUED
    QUEUED --> APPROVED: back to library
    APPROVED --> MARKED_PUBLISHED
    QUEUED --> MARKED_PUBLISHED: you posted it
    MARKED_PUBLISHED --> APPROVED: undo
    REJECTED --> PENDING_REVIEW: restore
    PENDING_REVIEW --> DISCARDED
    APPROVED --> DISCARDED
    QUEUED --> DISCARDED
    REJECTED --> DISCARDED
    MARKED_PUBLISHED --> DISCARDED
```

The left half is the download *job*; from `PENDING_REVIEW` on it is the stored *video*.
**⭐ Saved** is a separate flag that protects a video from retention cleanup.

### Review and manage

- **✅ Approve** — reviewed and ready for posting later. *Approval never means published.*
- **📅 Add to Queue** — approves and appends to the posting queue; optionally plan a time.
- **✏️ Edit Caption** — write your own (variables allowed), apply a preset, add a hashtag
  group, use the original caption, or clear it.
- **📥 Save Video** — sends you the file and marks it ⭐ saved (kept by retention cleanup).
- **📋 Get Caption** — sends the caption as plain text; long-press to copy.
- **🚫 Reject** — hides the video (recoverable from the library).
- **🗑️ Discard** — after confirmation, deletes the files; the record stays so the link is
  recognised later.

**Files larger than Telegram's limit:** the original is kept on disk; you receive a
compressed preview labelled as such, with the original's size and its path in your data
folder. To receive large originals through Telegram, run a
[local Telegram Bot API server](https://github.com/tdlib/telegram-bot-api) and set
`TELEGRAM_API_BASE_URL` and `TELEGRAM_UPLOAD_LIMIT_MB` (up to 2000).

### Posting queue

1. **📅 Add to Queue** from any card. Reorder with ⬆️/⬇️ in the queue view.
2. **⏰ Schedule** — in 1 h / 3 h, next 8 PM, tomorrow 9 AM / 12 PM / 6 PM, or type a time:
   `18:00`, `6pm`, `tomorrow 9am`, `2026-12-24 18:00`, `+2h`. Times use your configured zone.
3. At the planned time RepostKit sends **"Your next post is ready"** with the video and
   buttons: Retrieve Video, Get Caption, Mark as Published, Reschedule, Skip (moves it to
   the end of the queue).
4. Publish: tap **📲 Publish to Instagram** (if configured) and confirm, or post it yourself
   in Instagram and tap **Mark as Published**.

Reminders that came due while RepostKit was offline are delivered after it restarts.

**Manual publishing vs. reminders vs. future scheduling:** in V1.1 a planned time only
sends a reminder. Nothing is ever published without your tap and confirmation.
Unattended "publish at the scheduled time" is a possible future feature and is **not**
part of this release.

## Mini App (V2)

The Mini App is a full interface for RepostKit that opens inside Telegram:

- **Home**: real counts, active downloads, the next queued video and a guided start.
- **Library**: grid or list, search, filters, bulk actions and lazy-loaded posters.
- **Video**: native playback (original or labelled preview), contextual actions, a
  caption editor with presets and hashtags, download, send to Telegram, and Instagram
  publishing when it is configured.
- **Queue**: drag or up/down reordering and reminder scheduling. Nothing auto-posts.
- **Activity**: live progress (real values only), failures with retry, and history.
- **Settings**: every preference, captions manager, storage, accounts and diagnostics.

It follows Telegram's light/dark theme and uses the native back button and haptics. It
works from 320 px phones to desktop.

**Enabling it** (full guide: [docs/MINI_APP.md](docs/MINI_APP.md)):

1. In `.env`, set `MINI_APP_ENABLED=true`. The web server listens on `127.0.0.1:8080`.
2. Give it a public HTTPS address with a tunnel you run, such as
   `cloudflared tunnel --url http://127.0.0.1:8080`, Tailscale Funnel, ngrok or your own
   reverse proxy. RepostKit never opens ports or creates tunnels by itself.
3. Set `MINI_APP_PUBLIC_URL=https://…` and restart.
4. Optional: BotFather → *Bot Settings → Configure Mini App* with the same URL.
5. Choose **⚙️ Settings → 🖥️ Interface → Mini App** if you want it as the main interface.
   Classic stays the default, and `/classic` always brings back the in-chat dashboard.

**Security:** Telegram's signed launch data is verified on the server (HMAC, expiry,
owner allowlist). Sessions are short-lived and in memory only. Media uses expiring
per-item signed URLs. Only the built frontend is served, never your data directory.
Details are in [docs/MINI_APP.md](docs/MINI_APP.md#security-model).

## Instagram publishing

Optional. RepostKit works fully without any Meta credentials.

1. Set up Meta credentials once — step by step in
   [docs/INSTAGRAM_PUBLISHING.md](docs/INSTAGRAM_PUBLISHING.md) (Creator or Business account
   linked to a Facebook Page, a Meta app in Standard Access, a Page access token).
2. Add `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID` to `.env`, restart, open
   `/instagram` and tap **🔄 Check Connection**.
3. On an approved or queued video tap **📲 Publish to Instagram**, review the final caption,
   the destination account and the file, and tap **✅ Publish now**.
4. A quiet progress message shows *Preparing → Uploading → Processing → Publishing*; the
   result arrives as a separate message with the post's link.

How it stays safe:

- The stored **original** is uploaded (losslessly re-packaged for Instagram); the compressed
  Telegram preview is used only if the original isn't Reels-compatible, and you're told.
- One open publication per video, enforced by the database: repeated taps, timeouts and
  restarts can't start a second post. A video RepostKit already published is never
  published again.
- If the final publish request times out, RepostKit **does not retry**. It marks the
  attempt **Publication status uncertain** and asks Instagram what happened. Finishing an
  unconfirmed attempt reuses the same upload, which Instagram can publish only once.
- A video is marked published only after Instagram confirms it. Failures leave the video
  in the library/queue unchanged, with the error and a retry button.
- Connection status: Not configured · Configured but unverified · Connected ·
  Authentication expired · Unavailable · Operationally verified (a real publish succeeded).
- Tokens are never shown in Telegram, diagnostics or logs.

## Notifications and chat cleanup

**🔔 Settings → Notifications** — for each event choose 🔔 Notify, 🔕 Silent (Telegram's
`disable_notification`) or, where nothing important is lost, ✖️ Off:

| Event | Default |
|---|---|
| Download started | 🔕 Silent |
| Download completed | 🔔 Notify |
| Download failed | 🔔 Notify |
| Duplicate detected | 🔕 Silent |
| Posting reminder | 🔔 Notify |
| Publication successful / failed | 🔔 Notify |

Progress updates edit one message and never make a sound. Bots can't pick a sound per
message; to give RepostKit its own sound, open the bot chat → tap its name → Notifications
→ Sound (iPhone and Android).

**🧽 Settings → Chat Cleanup** (all off by default):

- remove short notices (duplicate/hint messages) after 1, 5 or 30 minutes;
- remove video cards of *reviewed* videos after 1, 6 or 24 hours (cards awaiting review and
  anything being published are kept);
- remove *your* link message once its video is collected (only if you turn this on);
- replace the previous dashboard when you open `/menu`;
- **Clean Up Now** — removes RepostKit's messages from the last 48 hours, after confirming.

Chat cleanup deletes **Telegram messages only** — never videos, captions, queue entries or
library records; get any video back from 📚 Media Library. Telegram lets bots delete
messages only while they are under 48 hours old, so older messages stay. This is separate
from **media retention** (Settings → Retention / Automatic media cleanup), which deletes
*files on disk* for old rejected/published videos.

## Diagnostics

`/health` shows version, uptime, Telegram connectivity, database integrity, storage, FFmpeg
and FFprobe ("installed, runs" only after actually executing them), yt-dlp version and age,
job counts, recent failures (including X), per-platform extraction status (TikTok,
Instagram, X), Instagram publishing status (connection, token-expiry warnings, jobs in
progress / uncertain / failed, last publication), notification and cleanup settings:

- **not yet verified** — no download has been attempted;
- **verified** — the most recent attempt succeeded (with time);
- **last attempt failed** — with the 24 h failure count.

**📤 Export Diagnostic Report** sends a text file with versions, health checks, settings,
recent failed jobs (including error output and stack traces), recent publications with
their Instagram/Meta error codes, recent events and the log tail. Tokens, cookies, authorization headers and passwords are redacted, and local paths are
replaced with `<DATA_DIR>`/`~`, so you can share it with a developer or coding assistant.

See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for common problems.

## Updating dependencies

RepostKit never updates its own executables. Update manually:

```bash
# Local install (inside the activated venv)
pip install -U yt-dlp            # most extraction fixes ship here
python -m app check

# Docker
docker compose build --pull --no-cache && docker compose up -d
```

`requirements.txt` pins versions for reproducible installs; `pip install -U yt-dlp` moves
past the pin intentionally. To update everything, bump the versions in `requirements.txt`
and `pyproject.toml`, reinstall, and run the tests (`pip install -r requirements-dev.txt &&
pytest`). Only install packages from PyPI / official sources.

## Architecture

```mermaid
flowchart LR
    U[You in Telegram] -->|link / buttons| TG[Telegram Bot API]
    TG <-->|long polling| B[aiogram bot<br/>auth middleware · handlers]
    B --> S[Services]
    subgraph S [Services]
      D[Download pipeline] --> A[Platform adapters<br/>TikTok · Instagram · X]
      A --> Y[yt-dlp subprocess]
      D --> M[FFprobe / FFmpeg]
      Q[Queue + reminders]
      C[Captions]
      G[Diagnostics]
      ST[Storage + cleanup]
      P[Publishing] --> IG[Meta Graph API<br/>official, optional]
      CC[Chat cleanup]
    end
    S --> DB[(SQLite)]
    S --> FS[(data/media)]
    MA[Mini App in Telegram<br/>React] -.->|HTTPS via your tunnel<br/>optional| W[aiohttp web server<br/>same process]
    W --> S
```

- **aiogram 3** handles Telegram (long polling — no public URL needed).
- **Download pipeline** persists every job, runs yt-dlp as a killable subprocess with
  timeouts, validates with FFprobe, hashes, stores the original and creates previews.
- **SQLite** holds everything (WAL mode, single connection, serialised access).
- **Mini App (V2, optional)**: an aiohttp server in the same process serves the prebuilt
  React app (`app/web/static`) and a JSON API (`app/web/api.py`). The API calls the same
  services as the bot handlers, so both interfaces always show the same data.
- **Publishing** (`app/services/publishing.py` + `app/publishers/instagram.py`) persists
  every publication and its Instagram upload ID, and reconciles uncertain outcomes instead
  of retrying them.

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Security

- Only user IDs in `TELEGRAM_OWNER_ID` can use the bot; the check runs before every handler
  for messages, buttons and all other update types.
- Only `https`/`http` links on an explicit hostname allowlist are accepted; embedded
  credentials and unusual ports are rejected; short links are resolved hop-by-hop, every hop
  must stay on the allowlist over HTTPS and resolve to public IP addresses (no SSRF).
- yt-dlp and FFmpeg are invoked with argument lists (never a shell), with `--` before URLs,
  hard timeouts and process-tree kill.
- Files use generated names; every stored path is confined to `DATA_DIR`.
- Callback data is typed and validated; IDs are re-checked against the database.
- External metadata is stripped of control characters and HTML-escaped.
- Secrets live in `.env` (git-ignored), never in Telegram messages; logs, stored errors and
  exports are redacted (including Meta access tokens).
- The Meta token is sent only in `Authorization` headers to `graph.facebook.com` /
  `graph.instagram.com` / `rupload.facebook.com` — never in URLs. No password login,
  browser automation or unofficial Instagram APIs are used.
- Downloads are size-, time- and concurrency-limited.
- Mini App (V2): disabled by default and bound to `127.0.0.1`. It verifies Telegram's
  signed `initData` on the server (HMAC-SHA256, 24 h maximum age, owner allowlist) and never
  trusts `initDataUnsafe`. The bot token is never sent to the browser. API sessions are
  random, in memory and expire after 12 h. Writes require the app's own `Origin` and JSON.
  Media links are signed per item and variant, expire within an hour, and are
  path-confined. Responses carry strict security headers (CSP, `nosniff`,
  `no-referrer`). Exposing it to the internet is always your own explicit step.

## Known limitations

- Extraction depends on yt-dlp and on TikTok/Instagram behaviour; it can break without
  notice until yt-dlp is updated. Instagram increasingly requires a login — use
  `YTDLP_COOKIES_FILE` with your own account's cookies if necessary.
- Standard Telegram bots can send files up to 50 MB. Larger originals stay on disk (with a
  compressed preview) unless you run a local Bot API server.
- Very long videos may not fit a watchable preview under 50 MB; RepostKit says so and keeps
  the original.
- Without FFmpeg, previews are disabled and Instagram video+audio streams can't be merged.
- Instagram publishing is manual (tap + confirm). Scheduled times send reminders only.
- Meta documents local-file (resumable) uploads only for the **Facebook Login** setup; the
  `instagram` login type is unverified for publishing. Reels only (no carousels, stories,
  cover images or collaborators yet).
- RepostKit does not refresh Meta tokens automatically; use a non-expiring Page token
  (recommended) or renew the 60-day token yourself.
- X: protected and age-restricted posts need your own cookies; image-only posts aren't
  supported.
- Chat cleanup can't remove messages older than 48 hours (Telegram rule).
- Conversation state for text input (e.g. "send the new caption") resets if the bot restarts
  mid-input; just tap the button again.
- Designed for a single owner (or a few trusted IDs) — not a multi-tenant service.
- Mini App: needs a public HTTPS address that you provide. Sign-in sessions are kept in
  memory, so the app signs in again silently after a restart. Progress refreshes every few
  seconds by polling, not by push.

## Roadmap

- **V1.1**: X/Twitter collection, manual Instagram Reels publishing, notification
  preferences and chat cleanup.
- **V2.0 (this release)**: the optional Telegram Mini App and the Classic/Mini App
  interface modes.
- Next — optional unattended publishing at the scheduled time (explicitly enabled),
  more platforms (YouTube Shorts, Reddit).

Details: [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

Contributions are welcome — keep changes small, focused and in the spirit of the project
(simple, self-hosted, no unnecessary infrastructure).

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest                      # unit + mocked integration tests (uses FFmpeg if available)
pytest -m live -v           # optional: real downloads, see tests/test_live_smoke.py
cd frontend && npm ci && npm run build && npx playwright test   # Mini App (V2)
```

Please add tests for new behaviour, never commit secrets or media, and describe what you
verified (and what you couldn't) in your pull request.

## License

[MIT](LICENSE). Respect platform terms and creators' rights: only collect and repost content
you own or have permission to use.
