<div align="center">

<img src="docs/assets/branding/logo.svg" width="72" height="72" alt="RepostKit logo">

# RepostKit

**Discover. Collect. Approve. Publish.**

A self-hosted Telegram bot and Mini App for people who repost short videos. Share a TikTok, Instagram or X link with your bot. RepostKit keeps the original on your machine and lets you review, caption, queue and save it from Telegram. When you confirm, it can also publish to Instagram through Meta's official API.

[![CI](https://github.com/ztxv/RepostKit/actions/workflows/ci.yml/badge.svg)](https://github.com/ztxv/RepostKit/actions/workflows/ci.yml)
![Python 3.12–3.14](https://img.shields.io/badge/python-3.12%E2%80%933.14-3776AB?logo=python&logoColor=white)
![aiogram 3](https://img.shields.io/badge/aiogram-3-2CA5E0?logo=telegram&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)
![Telemetry: none](https://img.shields.io/badge/telemetry-none-7C5CE6)
[![License: MIT](https://img.shields.io/badge/license-MIT-a6b598)](LICENSE)

[Quick start](#quick-start) &nbsp;·&nbsp; [Platforms](#supported-platforms) &nbsp;·&nbsp; [Mini App](#the-mini-app) &nbsp;·&nbsp; [Save Video](#saving-videos-to-your-phone) &nbsp;·&nbsp; [Security](#security) &nbsp;·&nbsp; [Docs](#documentation)

</div>

<p align="center">
  <img src="docs/assets/screenshots/hero.png" width="860" alt="The RepostKit Mini App in three looks: the Home dashboard in Obsidian Dark, the Library grid in Glacier Light, and a video after Save Video sent it to Telegram in Studio Dark">
</p>

<p align="center"><sub>Screenshots of the Mini App running on the development server's demo data with a simulated Instagram account. The videos are generated test patterns and the creators are made up.</sub></p>

---

## About

Reposting a short video usually means a downloader website, a hunt through your files, a
trip to the camera roll and a caption written from memory. With RepostKit you tap
**Share → Telegram → your bot** and keep scrolling. The bot downloads and checks the
video, stores the original untouched, and replies with a playable card. Later you go
through your collection, approve and queue what you like, fix captions, and save the
video to your phone when it's time to post.

It runs on your own computer or server, with SQLite and the local disk, and
needs no open ports. You can use the classic in-chat bot, the optional Mini App inside
Telegram, or both: they share the same data.

> RepostKit is for content you own or are allowed to download and repost. It doesn't
> bypass private accounts, logins, DRM or download restrictions.

## Features

- **One-tap collection.** Send a link, or a whole message with several links, tracking
  parameters and short links. Each video is downloaded, validated with FFprobe and stored
  in original quality.
- **Save Video, the iPhone-friendly way.** In the Mini App, **Save Video** sends the
  video to your chat with the bot as a normal Telegram video. From there, Telegram's own
  **Save to Photos** puts it in your camera roll, not the Files app.
  [How it works](#saving-videos-to-your-phone).
- **Review workflow.** Approve, queue, reject, star or discard. The classic bot walks you
  through videos one at a time; the Mini App adds bulk actions.
- **Library.** Search by creator, caption, subreddit or `#id`. Filter by platform and
  status, sort by date, and browse as a grid or a list.
- **Posting queue.** Drag to reorder and plan times. Reminders arrive with the video and
  caption ready, survive restarts and are never sent twice. A reminder never publishes.
  Times are shown in your timezone (pick one, or use your phone's, in Settings), with
  daylight saving time handled automatically.
- **Captions.** Presets with `{creator}`, `{platform}`, `{source_url}`,
  `{original_caption}` and `{community}`, reusable hashtag groups, a default or random
  preset, per-video edits and one-tap copy.
- **Duplicate detection.** By platform ID, canonical URL and file hash, so the same video
  shared three different ways is stored once.
- **Instagram publishing (optional).** Publish an approved video as a Reel through Meta's
  official Graph API, after a confirmation that shows the final caption and account.
  Duplicate-safe and restart-safe.
- **Publishing automation (optional, off by default).** Turn on Instant or Delayed
  Auto-Publish for links you send from then on, or schedule single videos to publish
  automatically. Explicit confirmation, a global pause (`/pause`), spacing between posts,
  a missed-publication rule and a database-backed scheduler that never double-posts.
  [Guide](docs/PUBLISHING_AUTOMATION.md).
- **Failure recovery.** Failed jobs keep their link and a plain-language reason. Transient
  errors retry on their own. Interrupted jobs resume after a restart. Dismiss failures
  one by one or all at once, and clear old activity, without touching your videos.
- **Diagnostics.** `/health` checks Telegram, the database, storage, FFmpeg, yt-dlp and
  each platform. One tap exports a redacted report you can share safely.
- **Owner only.** Only the Telegram user IDs you list can use it, in the chat and in the
  Mini App.

## Supported platforms

| Platform | Status | Collects |
|---|---|---|
| 🎵 TikTok | Implemented | Videos, including `vm.`/`vt.` short links |
| 📸 Instagram | Implemented | Reels and video posts (a login may be needed; see [cookies](docs/PLATFORMS.md#cookies)) |
| 𝕏 X (Twitter) | Implemented | Posts with video or GIF video, `t.co` links, posts with several videos |
| 👽 Reddit | Unsupported, links recognised | Nothing. Downloading was intentionally disabled in 2.3 (unreliable extraction, little demand). Links are recognised and answered with a short note; no job is created. |
| 🧵 Threads | Unsupported, links recognised | Nothing yet. Threads only shows posts to signed-in visitors, and yt-dlp has no Threads extractor. **New in 2.2** |

**Implemented** means built and covered by offline tests. None of these platforms was
live-tested during V2.2 development. Reddit and Threads links are recognised so they are
never reported as unknown, but RepostKit doesn't download from them. Every format,
limitation and error message is listed in **[docs/PLATFORMS.md](docs/PLATFORMS.md)**,
along with how to run the opt-in live tests on your own setup.

Extraction is powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp). Each download is
locked to its platform's extractor. When a platform changes and downloads start failing,
[update yt-dlp](#updating).

## The Mini App

An optional app that opens inside Telegram, on the same library, queue and settings as
the bot. Choose one of three looks, **Obsidian**, **Glacier** or **Studio**, each in light,
dark or system mode ([docs/APPEARANCE.md](docs/APPEARANCE.md)). It tints Telegram's bars
to match, uses the native back button and haptics, and works from 320 px phones to desktop,
where a collapsible sidebar replaces the tab bar.

<p align="center">
  <img src="docs/assets/screenshots/add-video.png" width="200" alt="Add video in Obsidian Light, detecting TikTok, X and Threads links from one message, with Threads explained">
  &nbsp;
  <img src="docs/assets/screenshots/queue.png" width="200" alt="The queue's schedule view in Glacier Dark, with reminders and an automatic publication grouped by day">
  &nbsp;
  <img src="docs/assets/screenshots/appearance.png" width="200" alt="Settings, Appearance in Studio Light: the three collections, colour mode and Reduce motion">
  &nbsp;
  <img src="docs/assets/screenshots/activity.png" width="200" alt="Activity in Obsidian Dark: a download in progress and a failure that needs attention">
</p>

### Three looks, light and dark

Pick a collection in **Settings → Appearance**. Each one comes in Light, Dark and System,
which follows Telegram. Your choice syncs across devices, loads with no flash and never
touches publishing or schedules. Every text colour meets WCAG AA contrast.

<p align="center">
  <img src="docs/assets/screenshots/themes.png" width="860" alt="The Home dashboard in all six appearances: Obsidian, Glacier and Studio, each in light and dark">
</p>

| Collection | Character |
|---|---|
| **Obsidian** *(default)* | Industrial minimalism. Near-black, hairline rules, monospace labels, a violet accent. |
| **Glacier** | Soft futurism. Cool blue-grey layers, frosted bars, generous rounding. |
| **Studio** | Editorial minimalism. Warm paper tones, ruled metrics, serif headings. |

On a computer the Mini App becomes a dashboard with a sidebar that collapses to an icon
rail:

<p align="center">
  <img src="docs/assets/screenshots/desktop-home.png" width="860" alt="The desktop dashboard in Glacier Light: sidebar, metrics, Up next with a countdown, the weekly timeline, publishing mode and downloads">
</p>

| Screen | What it does |
|---|---|
| **Home** | Status, real counts, an Up next countdown (automatic vs reminder), a weekly timeline, the automation panel, live downloads and any failures. |
| **Add video** | Paste a link or a message. Platforms are detected as you type, and duplicates and unsupported links are flagged before you submit. |
| **Library** | Grid or list, search, status chips, platform filter, multi-select bulk actions. |
| **Video** | Playback, **Save Video**, status actions, caption editor, source link, Instagram publishing. |
| **Queue** | Drag-and-drop ordering, reminders and automatic publications, clearly labelled, plus a schedule view grouped by day. |
| **Activity** | Downloads in progress, failures with retry, and history grouped by day. |
| **Settings** | Appearance (theme collection and mode, with preview), every preference, the captions manager, storage, accounts and diagnostics. |

Telegram only opens Mini Apps over HTTPS, so you need a public address that you control,
such as a Cloudflare Tunnel, Tailscale Funnel or your own reverse proxy. RepostKit never
opens ports or creates tunnels itself. Setup takes four steps:
[docs/MINI_APP.md](docs/MINI_APP.md).

## Saving videos to your phone

<p align="center">
  <img src="docs/assets/diagrams/save-video-flow.svg" width="860" alt="Tap Save Video; your RepostKit server sends the video to your bot chat; it arrives as a native Telegram video; Telegram's save option puts it in Photos or Gallery">
</p>

A Mini App is a web page. On iPhone, anything a web page downloads goes to the **Files**
app, and no website, Mini App or bot can write straight into Photos. A video in a
Telegram chat, though, can be saved to Photos in two taps. So since 2.2:

- **Save Video** (the main button) sends the video to your chat with the bot. Open the
  chat, tap the video, then **Save to Photos** on iPhone or **Save to Gallery** on
  Android. The button shows *Sending…*, then *Sent to Telegram*. Repeated taps don't send
  copies, and closing the app mid-send is fine.
- The original is sent when Telegram can play it. Larger files get a labelled preview
  (the original stays on disk), and formats that can't play inline are sent as a file.
- **Download File** is still available from the **⋯** menu, or as the main button via
  **Settings → Telegram → Save Video button**.

The classic bot's **📥 Save Video** uses the same delivery code.

## Quick start

You need a Telegram account, Docker, and a bot token from
[@BotFather](https://t.me/BotFather).

```bash
git clone https://github.com/ztxv/RepostKit.git
cd RepostKit
cp .env.example .env        # set TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_ID
docker compose up -d
```

Open your bot in Telegram and send `/start`. Don't know your user ID? Start with
`TELEGRAM_OWNER_ID=0`, message the bot, and it replies with your ID.

Without Docker you need Python 3.12+ and FFmpeg:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app check   # validates config, storage, FFmpeg, yt-dlp and the token
python -m app         # runs the bot
```

Step-by-step guides for Windows, macOS, Linux, VPS and Docker are in
[docs/SETUP.md](docs/SETUP.md).

| Command | What it runs |
|---|---|
| `python -m app` | The bot (and the Mini App server, if enabled) |
| `python -m app check` | Configuration and dependency check, without starting |
| `python -m app devserver --seed` | Local Mini App development with demo data and a mock Telegram, no real token |
| `docker compose up -d` | The bot in Docker, with FFmpeg included and data in a named volume |

## Configuration

Only the first two settings are required. Everything else has a sensible default, and
everyday preferences are changed in Telegram (**⚙️ Settings** or the Mini App) and stored
in SQLite.

| Variable | Default | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | Bot token from BotFather. Keep it secret. |
| `TELEGRAM_OWNER_ID` | — | Allowed Telegram user ID(s), comma-separated. |
| `TZ` | `UTC` | Default time zone for reminders (changeable in Settings). |
| `DATA_DIR` | `./data` | Database, media and logs. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `MAX_CONCURRENT_DOWNLOADS` | `2` | Parallel downloads, 1–4. |
| `TELEGRAM_API_BASE_URL` | — | Self-hosted Bot API server, for files over 50 MB. |
| `TELEGRAM_UPLOAD_LIMIT_MB` | `50` | Largest upload to Telegram (up to 2000 with a local server). |
| `MAX_FILE_SIZE_MB` | `500` | Largest video RepostKit will download. |
| `DOWNLOAD_TIMEOUT_SECONDS` | `300` | Limit per download attempt. |
| `PROCESSING_TIMEOUT_SECONDS` | `600` | Limit for FFmpeg preview encoding. |
| `FFMPEG_PATH` / `FFPROBE_PATH` | PATH | FFmpeg location if it isn't on PATH. |
| `YTDLP_COOKIES_FILE` | — | Cookies for content that needs *your* login. Treat it as a password. |
| `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID` | — | Optional Instagram publishing ([guide](docs/INSTAGRAM_PUBLISHING.md)). |
| `INSTAGRAM_LOGIN_TYPE` | `facebook` | `facebook` (recommended) or `instagram`. |
| `INSTAGRAM_API_VERSION` | `v27.0` | Graph API version. |
| `INSTAGRAM_TOKEN_EXPIRES_AT` | — | `YYYY-MM-DD`, for expiry warnings on 60-day tokens. |
| `INSTAGRAM_SHARE_TO_FEED` | `true` | Also show published Reels in the profile grid. |
| `MINI_APP_ENABLED` | `false` | Run the Mini App web server in the bot process. |
| `MINI_APP_PUBLIC_URL` | — | Public `https://` address of your tunnel or proxy. |
| `MINI_APP_HOST` / `MINI_APP_PORT` | `127.0.0.1` / `8080` | Where the local web server listens. |

Every variable is explained in [`.env.example`](.env.example).

## Commands

| Command | |
|---|---|
| `/start`, `/menu` | Dashboard (in Mini App mode, a launcher) |
| `/app` | Open the Mini App |
| `/classic`, `/dashboard` | The classic in-chat dashboard |
| `/review` | Review pending videos one by one |
| `/queue` · `/library` · `/history` | Posting queue · media library · published, activity and failures |
| `/captions` | Caption presets and hashtag groups |
| `/settings` | Preferences and storage |
| `/health` | Diagnostics and the redacted report |
| `/instagram` | Instagram publishing status and connection check |
| `/automation` (`/auto`) | Publishing automation: mode, pause, preferences, scheduled list |
| `/pause` · `/resume` | Pause or resume all automatic publishing |
| `/cleanup` | Tidy this chat (asks first; never deletes videos) |
| `/help` · `/cancel` | Help · cancel the current text input |

## How it works

<p align="center">
  <img src="docs/assets/diagrams/architecture.svg" width="860" alt="Architecture: Telegram chat and Mini App reach one Python process; the aiogram bot and aiohttp web API share services, platform adapters (yt-dlp and FFmpeg), SQLite and media on disk, and optionally Meta's Graph API">
</p>

- **One process.** The aiogram bot (long polling, so no public URL is needed) and the
  optional aiohttp server for the Mini App run on one event loop, with one database
  connection and one download queue.
- **Shared services.** Both interfaces call the same code, so they always agree.
- **Download pipeline.** Every job is persisted. yt-dlp runs as a killable subprocess with
  timeouts, locked to the platform's extractor. FFprobe validates the result, the file is
  hashed and stored, and a preview is made when the original is too large or can't play.
- **Media lifecycle:** received → downloading → processing → *pending review* →
  approved / queued / rejected → marked published. Approval never means published.

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Security

- **Owner only.** Every chat update and every Mini App request is checked against
  `TELEGRAM_OWNER_ID`. The Mini App verifies Telegram's signed launch data on the server
  (HMAC-SHA256, 24-hour maximum age) and never trusts client-side user data.
- **Safe links.** Only web links on an explicit host allowlist are accepted, with no
  embedded credentials or unusual ports. Short
  links are resolved one hop at a time, and every hop must stay on the platform, use
  HTTPS and resolve to public IP addresses, so links can't reach your home network.
- **Contained downloads.** yt-dlp and FFmpeg run with argument lists (never a shell),
  hard timeouts and size limits, each locked to one extractor. Files get generated names
  and stay inside `DATA_DIR`.
- **No secrets in the open.** Tokens and cookies live in `.env` (git-ignored). They are
  never sent to Telegram or the browser, and they're redacted from logs, stored errors
  and diagnostic exports. The Meta token is sent only in headers to Meta's API hosts.
- **Mini App hardening.** Off by default and bound to `127.0.0.1`. Short-lived
  in-memory sessions, per-item signed media URLs that expire, a strict CSP, Origin checks
  on writes, and rate limits. Save Video only ever sends to the signed-in owner's chat.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Updating

RepostKit never updates itself. Most extraction fixes ship in yt-dlp:

```bash
pip install -U yt-dlp && python -m app check                    # local install
docker compose build --pull --no-cache && docker compose up -d  # Docker
```

`requirements.txt` pins versions for reproducible installs; `pip install -U yt-dlp` moves
past the pin on purpose. Threads collection will turn on by itself if a future yt-dlp
adds a Threads extractor.

## Limitations

- Extraction depends on yt-dlp and on each platform. It can break without notice until
  yt-dlp catches up.
- Instagram can refuse logged-out access. A cookies file from your own account helps
  where you're entitled to the content.
- Reddit and Threads videos can't be collected (see [PLATFORMS.md](docs/PLATFORMS.md)).
  Reddit downloading was intentionally disabled in 2.3.
- The standard Bot API uploads up to 50 MB. Larger originals stay on disk with a
  compressed preview, unless you run a local Bot API server.
- Saving to Photos is always your own tap in Telegram. No bot or Mini App can write to
  your photo library.
- Without FFmpeg there are no previews, and Instagram audio can't be merged.
- Instagram publishing is Reels only. It's manual (tap and confirm) unless you enable
  publishing automation; reminders never post. Automatic publishing needs RepostKit
  running on your computer at the scheduled time, and a publication Instagram has
  started can't be canceled.
- The Mini App needs a public HTTPS address that you provide. It refreshes by polling,
  not push.
- Designed for one owner (or a few trusted IDs), not as a multi-user service.

## Documentation

| Guide | |
|---|---|
| [Setup](docs/SETUP.md) | Installation on every OS, Docker, BotFather, first end-to-end test |
| [Platforms](docs/PLATFORMS.md) | Link formats, status, limitations and live tests per platform |
| [Mini App](docs/MINI_APP.md) | Tunnels, BotFather, Save Video, security model, frontend development |
| [Instagram publishing](docs/INSTAGRAM_PUBLISHING.md) | Meta app, tokens and the publishing state machine |
| [Publishing automation](docs/PUBLISHING_AUTOMATION.md) | Auto-Publish modes, scheduling, pause, spacing, missed and failed publications |
| [Appearance](docs/APPEARANCE.md) | Theme collections, tokens, Telegram colours, accessibility rules, adding a theme |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Errors and fixes, including Save Video |
| [Architecture](docs/ARCHITECTURE.md) | Code map, pipeline, delivery, adding a platform, schema history |
| [Roadmap](docs/ROADMAP.md) · [Changelog](CHANGELOG.md) | What's done and what might come next |
| [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) | How to help and how to report issues |

## Development

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest                  # offline: mocked yt-dlp and Telegram, real FFmpeg when installed
pytest -m live -v       # optional real downloads, see docs/PLATFORMS.md

cd frontend && npm ci
npm test                # unit tests (Node's built-in runner)
npm run build           # type-check and build into app/web/static (committed)
npm run test:e2e        # Playwright against a seeded dev server, 320 px to 1280 px
```

CI runs lint, the test suite on Python 3.12–3.14, a Docker build and the frontend unit
tests, build and end-to-end tests. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).

## Disclaimer

RepostKit is an independent project. It isn't affiliated with or endorsed by Telegram,
TikTok, Meta (Instagram, Threads), X or Reddit. Their names are used only to describe
compatibility. Respect each platform's terms and creators' rights: collect and repost only
content you own or have permission to use.
