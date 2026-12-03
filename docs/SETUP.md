# Setup guide

This expands on the README's installation section with platform-specific details,
running RepostKit in the background, and the first end-to-end test.

## 1. Prerequisites

| | Local install | Docker |
|---|---|---|
| Python | 3.12+ (3.13/3.14 recommended; latest 3.12.x patch if on 3.12) | included |
| FFmpeg + FFprobe | install separately | included |
| Git | to clone (or download the ZIP) | same |

## 2. Telegram bot and owner ID

1. Talk to [@BotFather](https://t.me/BotFather): `/newbot` → name → username ending in `bot`.
2. Copy the token into `.env` as `TELEGRAM_BOT_TOKEN`.
3. Owner ID: set `TELEGRAM_OWNER_ID=0`, start RepostKit, send any message to your bot. It
   replies with your numeric user ID. Put it in `.env` and restart.

Optional BotFather polish: `/setdescription`, `/setabouttext` (e.g. "Discover. Collect.
Approve. Publish."), `/setuserpic`. Commands are registered automatically at startup.

## 3. Windows

```powershell
winget install Gyan.FFmpeg          # or download from gyan.dev and set FFMPEG_PATH
git clone https://github.com/ztxv/RepostKit.git
cd RepostKit
py -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env                        # set TELEGRAM_BOT_TOKEN and TELEGRAM_OWNER_ID
python -m app check
python -m app
```

RepostKit looks for FFmpeg in this order: `FFMPEG_PATH` (if set), then PATH, then a portable
copy in the repository's `.tools\ffmpeg\bin` folder (git-ignored). For FFmpeg anywhere else,
set e.g. `FFMPEG_PATH=C:\ffmpeg\bin` (the folder or the `ffmpeg.exe` file; `ffprobe.exe` next
to it is found automatically). Relative paths are tried against the current directory and
then the repository root. `python -m app check` and `/health` show which copy was found.

**Run in the background on Windows:** create a Task Scheduler task "At log on" running
`C:\path\to\RepostKit\.venv\Scripts\python.exe` with arguments `-m app` and "Start in"
`C:\path\to\RepostKit`. Or use Docker Desktop.

## 4. macOS

```bash
brew install python@3.13 ffmpeg
git clone https://github.com/ztxv/RepostKit.git && cd RepostKit
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && open -e .env
python -m app check && python -m app
```

## 5. Linux (and VPS)

```bash
sudo apt install python3 python3-venv ffmpeg git     # Debian/Ubuntu
git clone https://github.com/ztxv/RepostKit.git && cd RepostKit
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && nano .env
python -m app check
```

systemd service (`/etc/systemd/system/repostkit.service`):

```ini
[Unit]
Description=RepostKit Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=repostkit
WorkingDirectory=/opt/RepostKit
ExecStart=/opt/RepostKit/.venv/bin/python -m app
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

`sudo systemctl daemon-reload && sudo systemctl enable --now repostkit` ·
logs: `journalctl -u repostkit -f` (also in `data/logs/repostkit.log`).

A VPS needs **no inbound ports**: RepostKit uses long polling (outbound HTTPS only).

## 6. Docker

```bash
cp .env.example .env      # PowerShell: Copy-Item .env.example .env
docker compose up -d
docker compose logs -f
docker compose exec repostkit python -m app check
```

- Data is in the named volume `repostkit-data` (`/data` inside the container).
- Back up: `docker compose cp repostkit:/data ./repostkit-backup`.
- Prefer a host folder? Replace the volume line with `- ./data:/data` and make sure the
  folder is writable by UID 10001 (`sudo chown -R 10001 ./data` on Linux).

## 7. Optional: large files with a local Bot API server

The public Bot API limits bot uploads to 50 MB. A self-hosted
[telegram-bot-api](https://github.com/tdlib/telegram-bot-api) server raises this to 2000 MB.
Run it (it needs your own `api_id`/`api_hash` from my.telegram.org), then set:

```
TELEGRAM_API_BASE_URL=http://localhost:8081
TELEGRAM_UPLOAD_LIMIT_MB=2000
```

Before switching an existing bot to a local server, call `logOut` on the public API as
described in the Bot API documentation.

## 8. Optional: cookies for content that needs your login

Some Instagram content is only available when logged in, and Reddit sometimes refuses
logged-out access from servers and VPNs. If you are entitled to it (e.g.
your own account), export cookies in Netscape format with a browser extension, save them as
`cookies.txt` in the RepostKit folder (git-ignored) and set `YTDLP_COOKIES_FILE=./cookies.txt`.
Cookies are credentials: keep the file private, and expect them to expire.

## 9. Optional: Instagram publishing

Follow [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md) to create a Meta app and a Page
access token, then add `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID` to `.env` and
restart. Without them, everything else works as before.

## 10. First live end-to-end test

1. `python -m app check` → every line ✔ (FFmpeg lines may show `!` if not installed).
2. `python -m app` → log shows `Connected to Telegram as @yourbot` and
   `RepostKit is running`.
3. In Telegram: `/start` → dashboard with zeros, System 🟢 Online.
4. From another account (or ask a friend): message the bot → "This bot is private".
5. Share a TikTok video you're allowed to download → status message updates → video card
   appears with creator, duration, resolution, size and suggested caption.
6. Tap **📥 Save Video** → the file arrives; save it to your camera roll from Telegram.
7. Tap **✅ Approve**, then **📅 Add to Queue** → **In 1 hour** (or type `+2m` via
   ✍️ Enter a Time to test quickly) → wait for the "Your next post is ready" reminder.
8. Share the same link again → "♻️ Video already exists".
9. Share an Instagram Reel → same flow (if it fails with "requires a login", see step 8 of
   this guide).
10. Restart the bot → `/library` still lists your videos; `/health` shows TikTok/Instagram
    "verified".
11. `/health` → **📤 Export Diagnostic Report** → open the file and confirm no token appears.

### Testing X / Twitter (V1.1)

1. In the X app tap **Share → Telegram → your bot** on a post with a video (or copy the link
   and paste it). Links with `?s=20&t=…`, `twitter.com`, `mobile.twitter.com` and `t.co`
   short links all work.
2. The card shows **Source: 𝕏 X (Twitter)** and the poster's handle as creator.
3. For a post with several videos, the card says so and offers **➕ Video 2/N** buttons;
   each collects that video as its own library item.
4. Share the same post again (e.g. the `twitter.com` form) → **♻️ Video already exists**.
5. `/health` → **X (Twitter) extraction: verified**. Library → 🌐 filter → *X (Twitter)*.
6. Optional automated check (real network, read-only):
   `REPOSTKIT_LIVE_X_URL=https://x.com/<user>/status/<id> pytest -m live -k x -v`.

Protected or age-restricted posts fail with "requires a login" (RepostKit doesn't bypass
it); deleted posts fail with "not found". Both keep the link for **🔁 Retry**.

### Testing Reddit (V2.2)

1. In the Reddit app tap **Share → Copy link** on a post with a Reddit-hosted video (or
   **Share → Telegram → your bot**) and send it. `reddit.com/r/…/comments/…`, `redd.it/…`,
   `…/s/…` share links and `v.redd.it/…` all work.
2. The card shows **Source: 👽 Reddit** and the poster as `u/<name>`. Play it: the video
   should have sound if the original does (FFmpeg merges Reddit's separate audio).
3. Share the same post in another form (e.g. `redd.it/<id>`) → **♻️ Video already exists**.
4. Share a text or image post → "doesn't contain a Reddit-hosted video", with no job left
   behind.
5. Optional automated check (real network, read-only):
   `REPOSTKIT_LIVE_REDDIT_URL=https://www.reddit.com/r/<sub>/comments/<id>/ pytest -m live -k reddit -v`.

If every Reddit link fails with "Reddit asked for a login", Reddit is refusing your
network; see [TROUBLESHOOTING.md → Reddit](TROUBLESHOOTING.md#reddit).

### Testing Save Video in the Mini App (V2.2)

1. Open the Mini App → any video → **Save Video**. The button shows **Sending…**, then
   **Sent to Telegram**.
2. Open the bot chat: the video is there and plays inline. Tap it → **⋯ / Save to Photos**
   (iPhone) or **Save to Gallery** (Android). It should land in Photos, not Files.
3. Tap **Save Video** again right away → "Already in your Telegram chat" (no duplicate).
   **Send again** sends a second copy deliberately.

## 11. Restarting after an update

```bash
git pull                                  # or download the new release
# local:  stop the bot (Ctrl+C or your service), then
pip install -r requirements.txt
python -m app check
python -m app
# Docker:
docker compose build --pull && docker compose up -d
```

The database upgrades itself on first start (V1.1 adds new tables/columns only; existing
videos, queue, captions and settings are kept). Make a copy of `DATA_DIR` first if you like
— with the bot stopped, copy the whole folder.

**Upgrading to V2.0:** there is no database migration, and the bot keeps its classic
interface. The optional Mini App stays off until you enable it. See
[MINI_APP.md](MINI_APP.md) and the migration notes in
[V2_DEVELOPMENT_REPORT.md](V2_DEVELOPMENT_REPORT.md#6-migration-notes-11--20).
