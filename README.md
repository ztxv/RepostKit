# RepostKit v1

**Discover. Collect. Approve. Publish.**

![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)
![aiogram](https://img.shields.io/badge/aiogram-3-2CA5E0)
![Docker](https://img.shields.io/badge/docker-ready-2496ED)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

RepostKit v1 is a lightweight, open-source, self-hosted Telegram bot for content curators,
meme pages and social media operators. Share a TikTok or Instagram link with your bot and
it downloads the video, keeps the original safely on your machine, and gives you a clean
Telegram interface to review, caption, queue and retrieve it when you're ready to post.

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
- [Diagnostics](#diagnostics)
- [Updating dependencies](#updating-dependencies)
- [Architecture](#architecture)
- [Security](#security)
- [Known limitations](#known-limitations)
- [Roadmap](#roadmap) · [Contributing](#contributing) · [License](#license)

Detailed guides: [Setup](docs/SETUP.md) · [Architecture](docs/ARCHITECTURE.md) ·
[Troubleshooting](docs/TROUBLESHOOTING.md) · [Instagram publishing (planned)](docs/INSTAGRAM_PUBLISHING.md) ·
[Roadmap](docs/ROADMAP.md)

## Why RepostKit

The usual workflow for reposting a short video is tedious: copy the link, open a
downloader website, download, find the file, save it to the camera roll, open Instagram,
prepare the post. RepostKit turns that into:

1. Find a video on TikTok or Instagram.
2. Tap **Share → Telegram → your RepostKit bot** (or paste the link).
3. Keep scrolling. RepostKit downloads, validates and stores the video and replies with a
   playable preview and action buttons.
4. Later, review your collection, approve or queue videos, fix captions, and retrieve the
   file when you post.

Everything happens inside Telegram — no web dashboard, no public server, no port forwarding.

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

Not supported: TikTok photo/slideshow posts, Instagram stories, profiles, private or
login-restricted content you aren't entitled to. The adapter design makes adding X,
YouTube Shorts or Reddit later a self-contained change (see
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
📤 Manually marked as published: 148
⚠️ Failed jobs: 1
💾 Storage used: 1.2 GB

[🕓 Review Videos (7)] [📅 Posting Queue (12)]
[📚 Media Library]     [🕘 History]
[✍️ Caption Presets]   [⚙️ Settings]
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

**Settings in Telegram:** download quality (Original / up to 1080p / up to 720p), preview
quality (720p / 480p), default caption behaviour (default preset / random preset / none),
hashtag defaults, time zone, duplicate detection, posting reminders, error notifications,
retention (7 / 30 / 90 days / indefinitely), automatic cleanup, concurrent downloads (1–4).

## Commands

| Command | |
|---|---|
| `/start`, `/menu` | Dashboard |
| `/review` | Review pending videos one by one |
| `/queue` | Posting queue |
| `/library` | Media library |
| `/history` | Videos marked as published, activity log, failed jobs |
| `/captions` | Caption presets and hashtag groups |
| `/settings` | Preferences and storage |
| `/health` | Diagnostics |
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
4. **You publish manually in Instagram**, then tap **Mark as Published**. RepostKit v1
   never posts for you and never claims a post happened.

Reminders that came due while RepostKit was offline are delivered after it restarts.

## Diagnostics

`/health` shows version, uptime, Telegram connectivity, database integrity, storage, FFmpeg
and FFprobe ("installed, runs" only after actually executing them), yt-dlp version and age,
job counts, recent failures, and per-platform extraction status:

- **not yet verified** — no download has been attempted;
- **verified** — the most recent attempt succeeded (with time);
- **last attempt failed** — with the 24 h failure count.

**📤 Export Diagnostic Report** sends a text file with versions, health checks, settings,
recent failed jobs (including error output and stack traces), recent events and the log
tail. Tokens, cookies, authorization headers and passwords are redacted, and local paths are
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
      D[Download pipeline] --> A[Platform adapters<br/>TikTok · Instagram]
      A --> Y[yt-dlp subprocess]
      D --> M[FFprobe / FFmpeg]
      Q[Queue + reminders]
      C[Captions]
      G[Diagnostics]
      ST[Storage + cleanup]
    end
    S --> DB[(SQLite)]
    S --> FS[(data/media)]
```

- **aiogram 3** handles Telegram (long polling — no public URL needed).
- **Download pipeline** persists every job, runs yt-dlp as a killable subprocess with
  timeouts, validates with FFprobe, hashes, stores the original and creates previews.
- **SQLite** holds everything (WAL mode, single connection, serialised access).
- **Publisher interface** (`app/publishers/base.py`) is the extension point for direct
  publishing in a later release.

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
  exports are redacted.
- Downloads are size-, time- and concurrency-limited.

## Known limitations

- Extraction depends on yt-dlp and on TikTok/Instagram behaviour; it can break without
  notice until yt-dlp is updated. Instagram increasingly requires a login — use
  `YTDLP_COOKIES_FILE` with your own account's cookies if necessary.
- Standard Telegram bots can send files up to 50 MB. Larger originals stay on disk (with a
  compressed preview) unless you run a local Bot API server.
- Very long videos may not fit a watchable preview under 50 MB; RepostKit says so and keeps
  the original.
- Without FFmpeg, previews are disabled and Instagram video+audio streams can't be merged.
- No automatic Instagram publishing in V1 (planned for V1.1).
- Conversation state for text input (e.g. "send the new caption") resets if the bot restarts
  mid-input; just tap the button again.
- Designed for a single owner (or a few trusted IDs) — not a multi-tenant service.

## Roadmap

- **V1.1** — direct Instagram publishing via Meta's official API (Reels), see
  [docs/INSTAGRAM_PUBLISHING.md](docs/INSTAGRAM_PUBLISHING.md).
- More platforms (X, YouTube Shorts, Reddit) through new adapters.
- **V2** — Telegram Mini App interface.

Details: [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

Contributions are welcome — keep changes small, focused and in the spirit of the project
(simple, self-hosted, no unnecessary infrastructure).

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest                      # unit + mocked integration tests (uses FFmpeg if available)
pytest -m live -v           # optional: real downloads, see tests/test_live_smoke.py
```

Please add tests for new behaviour, never commit secrets or media, and describe what you
verified (and what you couldn't) in your pull request.

## License

[MIT](LICENSE). Respect platform terms and creators' rights: only collect and repost content
you own or have permission to use.
