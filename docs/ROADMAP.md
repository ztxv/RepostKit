# Roadmap

## V1.0

Collection from TikTok and Instagram, review workflow, media library, posting queue with
reminders, captions and hashtag presets, duplicate detection, diagnostics, storage
management, Docker deployment. Manual publishing only.

## V1.1

- X / Twitter video collection (x.com, twitter.com, mobile links, `t.co`, multi-video posts).
- Optional **manual** Instagram Reels publishing through Meta's official API, with
  confirmation, persisted state, duplicate prevention and reconciliation of uncertain
  outcomes. See [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md).
- Notification preferences (notify / silent / off per event).
- Optional Telegram chat cleanup (separate from media retention).
- Diagnostics for X and publishing.

## V2.0 (this release)

- Optional **Telegram Mini App**: Home, Library (search, filters, bulk actions), video
  playback, captions editor, Queue (reorder, schedule), Activity (live progress, retry),
  Settings, Captions manager, Storage, Accounts and Diagnostics.
- **Interface modes**: Classic (default) or Mini App, switchable from either side.
- Server-verified Telegram sign-in, signed media URLs, and local-only dev server and
  end-to-end tests. See [MINI_APP.md](MINI_APP.md).

## Possible next steps

- **Unattended publishing at the scheduled time** — only as an explicitly enabled
  setting, reusing the V1.1 state machine and duplicate guards. Until then, scheduled times
  are reminders.
- Optional in-app token refresh for Instagram Login tokens.
- Cover image / thumbnail offset and collaborators for Reels.
- Additional adapters: YouTube Shorts, Reddit.
- CSV export.
- Mini App: push updates (Server-Sent Events) instead of polling, persistent sessions,
  upload progress for publishing, and swipe gestures in review.

## Explicit non-goals

AI captioning or categorisation, standalone web dashboards outside Telegram,
multi-tenant SaaS, payments, analytics, distributed job queues, paid downloader services,
unofficial Instagram automation.
