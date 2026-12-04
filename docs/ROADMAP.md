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

## V2.0

- Optional **Telegram Mini App**: Home, Library (search, filters, bulk actions), video
  playback, captions editor, Queue (reorder, schedule), Activity (live progress, retry),
  Settings, Captions manager, Storage, Accounts and Diagnostics.
- **Interface modes**: Classic (default) or Mini App, switchable from either side.
- Server-verified Telegram sign-in, signed media URLs, and local-only dev server and
  end-to-end tests. See [MINI_APP.md](MINI_APP.md).

## V2.2

- **Save Video sends to your Telegram chat**, so iPhone users can save to Photos from
  Telegram instead of ending up in the Files app. **Download File** remains, and a
  setting picks which one is the main button.
- **Reddit** video collection (all common link forms, audio merged with FFmpeg, subreddit
  metadata, Reddit-specific errors).
- **Threads** links recognised and explained. Collection waits for a legitimate extractor
  (see [PLATFORMS.md](PLATFORMS.md#threads)).
- Platform consistency across both interfaces; contributor docs, security policy and
  issue templates.

## V2.3 — Stability & Quality of Life

- Times shown in your local timezone, with a timezone picker that can use the device's
  zone. Daylight saving time is handled automatically.
- Activity management: dismiss one or all failures, remove history entries, clear history.
- Compatibility previews sized from the source and labelled accurately.
- Reddit downloading intentionally disabled (links still recognised, like Threads).

## V2.4 — Publishing Automation

- Optional, explicitly confirmed automatic publishing: Manual Review (default), Instant
  and Delayed Auto-Publish, decided per link at acceptance and never retroactive.
- Individual automatic scheduling in any mode, kept separate from reminders.
- Global pause/resume (Mini App, classic dashboard, `/pause`, `/resume`), spacing between
  posts, missed-publication policies, bounded safe retries, one publication per account.
- A database-backed scheduler that reuses the existing publisher and duplicate guards.

## V2.5 — Visual Identity & Design System (this release)

- Three theme collections (Obsidian, Glacier, Studio), each in Light, Dark and System,
  chosen in Settings → Appearance with a live preview. Saved across devices, with no
  flash on start.
- A centralised semantic token system, bundled fonts, and Telegram chrome colours that
  follow the theme.
- A collapsible desktop sidebar, a tablet rail and the phone tab bar.
- A Home dashboard with an Up next countdown, a weekly timeline and an automation panel.
- Queue, Activity and Settings redesigned. Presentation only: no backend, scheduler or
  publishing changes.

## Possible next steps

- Multiple Instagram accounts with per-account automation.
- Optional in-app token refresh for Instagram Login tokens.
- Cover image / thumbnail offset and collaborators for Reels.
- Additional adapters: YouTube Shorts; Threads once yt-dlp supports it (no code change
  expected); Reddit again if extraction becomes dependable (one constant).
- CSV export.
- Mini App: push updates (Server-Sent Events) instead of polling, persistent sessions,
  upload progress for publishing, and swipe gestures in review.

## Explicit non-goals

AI captioning or categorisation, standalone web dashboards outside Telegram,
multi-tenant SaaS, payments, analytics, distributed job queues, paid downloader services,
unofficial Instagram automation.
