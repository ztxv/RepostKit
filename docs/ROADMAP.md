# Roadmap

## V1.0

Collection from TikTok and Instagram, review workflow, media library, posting queue with
reminders, captions and hashtag presets, duplicate detection, diagnostics, storage
management, Docker deployment. Manual publishing only.

## V1.1 (this release)

- X / Twitter video collection (x.com, twitter.com, mobile links, `t.co`, multi-video posts).
- Optional **manual** Instagram Reels publishing through Meta's official API, with
  confirmation, persisted state, duplicate prevention and reconciliation of uncertain
  outcomes. See [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md).
- Notification preferences (notify / silent / off per event).
- Optional Telegram chat cleanup (separate from media retention).
- Diagnostics for X and publishing.

## Possible next steps

- **Unattended publishing at the scheduled time** — only as an explicitly enabled
  setting, reusing the V1.1 state machine and duplicate guards. Until then, scheduled times
  are reminders.
- Optional in-app token refresh for Instagram Login tokens.
- Cover image / thumbnail offset and collaborators for Reels.
- Additional adapters: YouTube Shorts, Reddit.
- Bulk actions in the library; CSV export.

## Explicit non-goals

AI captioning or categorisation, Telegram Mini Apps, standalone web dashboards,
multi-tenant SaaS, payments, analytics, distributed job queues, paid downloader services,
unofficial Instagram automation.
