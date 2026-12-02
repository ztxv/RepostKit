# Roadmap

## RepostKit v1 (this release)

Collection from TikTok and Instagram, review workflow, media library, posting queue with
reminders, captions and hashtag presets, duplicate detection, diagnostics, storage
management, Docker deployment. **Manual publishing only.**

## V1.1 — direct Instagram publishing (planned)

- Implement `app/publishers/base.py::Publisher` for the Instagram Platform API (Reels).
- Settings screen to connect an account (token stored in deployment config, not chat).
- "Publish now" / "Publish at scheduled time" for queued videos, with real status polling
  and honest results. See [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md).

## Later

- Additional adapters: X, YouTube Shorts, Reddit (see ARCHITECTURE → Adding a platform).
- Bulk actions in the library (approve / discard several).
- Optional export of the library as CSV.

## V2

- Telegram Mini App for richer browsing and editing, keeping Telegram as the only client.

## Explicit non-goals

AI captioning or categorisation, web dashboards, multi-tenant SaaS, payments, analytics,
distributed job queues, paid downloader services.
