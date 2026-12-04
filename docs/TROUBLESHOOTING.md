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
| This post doesn't contain a video | Photo posts aren't supported. On X, also shown when the requested video number doesn't exist. |
| X: requires a login | Protected or age-restricted post. RepostKit doesn't bypass it; cookies of an account entitled to it can be used via `YTDLP_COOKIES_FILE`. |
| X: not found | Deleted post, suspended account, or a wrong link. |
| `t.co` link "leads to a page RepostKit can't collect" | The short link points to an article or another site, not to a supported video. |
| The download took too long | Slow connection or huge file — raise `DOWNLOAD_TIMEOUT_SECONDS`. |
| URL safety checks | A short link redirected somewhere unexpected. Open it in a browser and send the final link. |

## Reddit

| Symptom | Meaning / fix |
|---|---|
| "Video downloading from Reddit is not currently supported by RepostKit." | Expected since V2.3. Reddit downloading was intentionally disabled; links are recognised but not collected, and nothing is recorded as a failure. If the post links to a TikTok, Instagram or X video, send that link instead. |
| Old failed Reddit downloads in Activity | Left over from V2.2. Open **Activity → Needs attention** and tap ✕ on each, or **Dismiss all**. **Clear history** also hides old entries. Your videos are not affected. |

## Threads

Threads links are recognised but can't be collected yet: Threads only serves posts to
signed-in visitors, and yt-dlp has no Threads extractor. Nothing is wrong with your setup.
Once yt-dlp adds support, `pip install -U yt-dlp` enables it. Details are in
[PLATFORMS.md → Threads](PLATFORMS.md#threads).

## Failed jobs

Failed jobs are listed under **🕘 History → ⚠️ Failed Jobs** and in `/health`. Nothing is
deleted automatically; **✖️ Dismiss** hides a failure.

## Previews and files

| Symptom | Fix |
|---|---|
| "No preview available… FFmpeg is not installed" | Install FFmpeg, put a portable copy in `.tools/ffmpeg/bin`, or set `FFMPEG_PATH`; restart the bot and confirm with `python -m app check`. |
| Instagram downloads have no audio / fail to merge | FFmpeg missing — yt-dlp needs it to merge video and audio streams. |
| "The original exceeds the 50 MB Telegram bot upload limit" | Expected with the public Bot API. Copy the original from `DATA_DIR/media/originals/…` or set up a local Bot API server (SETUP §7). |
| "Video is too long to fit a watchable preview" | Same — the original is kept on disk. |

## Instagram publishing

| Symptom | Fix |
|---|---|
| `/instagram` says *Not configured* | Set both `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID` in `.env` and restart. |
| `INSTAGRAM_USER_ID … must be the numeric … account ID` | Use the long numeric ID from `instagram_business_account`, not the @username (see INSTAGRAM_PUBLISHING §3). |
| 🔴 Authentication expired / code 190 | Token expired, revoked, or the Facebook password changed. Create a new token, update `.env`, restart, **🔄 Check Connection**. |
| Permission error (code 10 / 200-series) | The token lacks `instagram_content_publish` (or Page access). Regenerate it with the permissions listed in the guide. |
| 🟠 Unavailable | Meta unreachable or returned an error; check the detail text and try again. |
| Publishing limit reached | Meta's rolling 24 h limit. Try later. |
| "Not Reels-compatible" | The original is e.g. VP9/WebM, too short (< 3 s), too long or too large, and no compatible preview exists. |
| ⚠️ Publication status uncertain | The final request got no reliable answer. Tap **🔎 Check Status**. If Instagram confirms the upload wasn't published, **Finish publishing** posts that same upload (it can't post twice). Check your profile if in doubt. Nothing is retried automatically. |
| Failed with "Interrupted by a restart" | The bot stopped before publishing. Nothing was posted; publish again. |
| Can't discard / mark as published | The video has an open or uncertain publication. Resolve it first. |
| Instagram Login type warning | Meta documents local-file uploads only for Facebook Login; see INSTAGRAM_PUBLISHING §1. |

## Publishing automation

| Symptom | Fix |
|---|---|
| Can't turn on Instant/Delayed Auto-Publish | Instagram must be configured and its token accepted. Check `/instagram`. The confirmation box must be ticked. |
| A video I sent didn't publish automatically | Only links sent **after** enabling a mode are enrolled. Check the mode at the moment you sent it (Activity log). Schedule it individually with **Automatically publish**. |
| Nothing publishes at the scheduled time | Is automation paused (`/resume`)? Is RepostKit running? Times are checked every 30 s; spacing or another publication in progress can delay it. The queue shows the actual time. |
| *Needs attention — missed* | It was due more than 15 min ago while RepostKit was off or paused. Reschedule, publish now or cancel, or change the missed-publication rule. |
| *Needs attention — token rejected* | Renew the Instagram token, restart, **🔄 Check Connection**, then reschedule the held items. |
| *Publishing kept failing* | Three safe attempts failed (network or Meta errors). Check `/health` and the publication error, then reschedule or publish manually. |
| *Instagram didn't confirm…* (uncertain) | Never retried automatically. Use **🔎 Check Status** on the publication, as for manual publishing. |
| "Another video is being published to this Instagram account" | Only one publication runs per account. Wait for it to finish. |
| Can't cancel | Publishing has started. Instagram can't undo it; wait for the result. |
| Time is an hour off around a DST change | Times follow the time zone in *Settings → Content & schedule*. A skipped time (02:30 on spring-forward) runs at 03:30. |

## Notifications and chat cleanup

- No sound for "download started"? That is the default (🔕 Silent). Change it in
  **⚙️ Settings → 🔔 Notifications**. Progress updates are edits and never make a sound.
- To give RepostKit its own sound, set it in Telegram: open the bot chat → tap its name →
  Notifications → Sound. Bots can't choose sounds per message.
- Chat cleanup removed nothing? Telegram only lets bots delete messages younger than 48
  hours. RepostKit only removes messages it sent itself after V1.1 started recording them,
  plus your link messages if you enabled that.
- A card disappeared and you need the video: open **📚 Media Library**. Chat cleanup never
  deletes videos, captions or queue entries.

## Reminders

- Reminders only message you. They never publish (see *Publishing automation* above).
- Check **⚙️ Settings → Posting reminders: On** and the **time zone**.
- Reminders for times that passed while RepostKit was off are sent at the next start.
- A reminder is sent once per planned time; rescheduling re-arms it.

## Storage

- **⚙️ Settings → 💾 Storage** shows usage and can clean temporary files.
- Retention cleanup only removes *rejected* and *published* (manually marked or published
  to Instagram) videos older than the chosen period, counted from the day they were
  collected, that are not ⭐ saved. It runs every 6 hours when **Automatic media cleanup**
  is on, or on demand from the Storage screen. It deletes the video, preview and thumbnail
  files; the record stays (status *discarded*) so the link is still recognised as a
  duplicate. Pending, approved, queued and in-publication videos are never removed
  automatically.
- If the bot stopped in the middle of discarding a video, the remaining files are deleted
  at the next maintenance run so the disk and the database agree.

## Updating yt-dlp safely

```bash
# local
pip install -U yt-dlp && python -m app check
# docker
docker compose build --pull --no-cache && docker compose up -d
```

If a new yt-dlp release causes problems, pin the previous one: `pip install yt-dlp==<version>`.

## Mini App (V2)

**"Save Video" put the video in the Files app on my iPhone.** That was the V2.0 behaviour
(a browser download). Since V2.2, **Save Video** sends the video to your chat with the bot
instead. Open the chat, tap the video, then use Telegram's own save option (on iPhone:
**Save to Photos**). If the button still says **Download File**, change **Settings →
Telegram → Save Video button** to **Telegram chat**.

**"Delivery failed — Retry".** Telegram refused the upload (network trouble, or the bot
was blocked). Tap **Retry**. If it keeps failing, make sure you haven't blocked or stopped
the bot (send it `/start`), and check `/health` → Telegram.

See the troubleshooting section of [MINI_APP.md](MINI_APP.md#troubleshooting)
("Open RepostKit in Telegram", sign-in refused, blank screen, tunnel errors, videos that won't play).

## Logs

`DATA_DIR/logs/repostkit.log` (rotated, 3 × 5 MB), also printed to the console /
`docker compose logs`. Set `LOG_LEVEL=DEBUG` temporarily for more detail. Secrets are
redacted in all log output.
