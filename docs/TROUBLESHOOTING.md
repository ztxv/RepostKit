# Troubleshooting

Start with `/health` in Telegram or `python -m app check` on the machine. For anything
non-obvious, tap **📤 Export Diagnostic Report** and share the file (credentials are
redacted) with whoever is helping you.

## Startup

| Symptom | Fix |
|---|---|
| `TELEGRAM_BOT_TOKEN is not set` | Copy `.env.example` to `.env` in the folder you start RepostKit from and fill it in. |
| `Telegram rejected TELEGRAM_BOT_TOKEN` | Token typo or revoked. Get a fresh one from @BotFather (`/token`). |
| `Could not reach Telegram` | No internet, firewall, or proxy blocking `api.telegram.org`. |
| `Python 3.12.x has a known typing bug…` | Upgrade to the latest Python 3.12 patch or use 3.13/3.14. |
| `TerminatedByOtherGetUpdates` / conflict in logs | The same bot token is running twice (e.g. local + Docker). Stop one. |
| Bot says "This RepostKit bot is private" to you | Your ID isn't in `TELEGRAM_OWNER_ID`. The reply shows your ID — add it and restart. |

## Downloads

| Error | Meaning / fix |
|---|---|
| Media extraction failed | The platform changed. Update yt-dlp (`pip install -U yt-dlp` or rebuild the Docker image), then **🔁 Retry**. |
| The platform requires a login | Common on Instagram. If you're entitled to the content, configure `YTDLP_COOKIES_FILE` (see SETUP §8). |
| Rate-limiting | Wait a while; avoid bursts of many links. RepostKit retries transient errors automatically (3 attempts). |
| This video is private or restricted | RepostKit does not bypass access controls. |
| Not found | Deleted, or the link is wrong. |
| Larger than the configured maximum | Raise `MAX_FILE_SIZE_MB` if you really want it. |
| This post doesn't contain a video | Photo posts aren't supported. |
| The download took too long | Slow connection or huge file — raise `DOWNLOAD_TIMEOUT_SECONDS`. |
| URL safety checks | A short link redirected somewhere unexpected. Open it in a browser and send the final link. |

Failed jobs are listed under **🕘 History → ⚠️ Failed Jobs** and in `/health`. Nothing is
deleted automatically; **✖️ Dismiss** hides a failure.

## Previews and files

| Symptom | Fix |
|---|---|
| "No preview available… FFmpeg is not installed" | Install FFmpeg, put a portable copy in `.tools/ffmpeg/bin`, or set `FFMPEG_PATH`; restart the bot and confirm with `python -m app check`. |
| Instagram downloads have no audio / fail to merge | FFmpeg missing — yt-dlp needs it to merge video and audio streams. |
| "The original exceeds the 50 MB Telegram bot upload limit" | Expected with the public Bot API. Copy the original from `DATA_DIR/media/originals/…` or set up a local Bot API server (SETUP §7). |
| "Video is too long to fit a watchable preview" | Same — the original is kept on disk. |

## Reminders

- Check **⚙️ Settings → Posting reminders: On** and the **time zone**.
- Reminders for times that passed while RepostKit was off are sent at the next start.
- A reminder is sent once per planned time; rescheduling re-arms it.

## Storage

- **⚙️ Settings → 💾 Storage** shows usage and can clean temporary files.
- Retention cleanup only removes *rejected* and *published* videos older than the chosen
  period that are not ⭐ saved. Pending, approved and queued videos are never removed
  automatically.

## Updating yt-dlp safely

```bash
# local
pip install -U yt-dlp && python -m app check
# docker
docker compose build --pull --no-cache && docker compose up -d
```

If a new yt-dlp release causes problems, pin the previous one: `pip install yt-dlp==<version>`.

## Logs

`DATA_DIR/logs/repostkit.log` (rotated, 3 × 5 MB), also printed to the console /
`docker compose logs`. Set `LOG_LEVEL=DEBUG` temporarily for more detail. Secrets are
redacted in all log output.
