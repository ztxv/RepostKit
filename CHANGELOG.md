# Changelog

All notable changes to RepostKit. Versions follow [semantic versioning](https://semver.org/).

## [1.1.0] — 2026-12-02

### Added
- **X / Twitter collection**: `x.com`, `twitter.com`, `mobile.`/`m.` hosts, `/i/web/status`,
  `/statuses`, `/status/<id>/video/<n>`, tracking parameters, URLs inside shared text, and
  safely resolved `t.co` links (which may lead to TikTok/Instagram too). Posts with several
  videos: the first is collected, and **➕ Video n/N** buttons collect the others as
  separate items. GIF-style videos are supported. X is in library filters and diagnostics.
- **Instagram Reels publishing (optional, manual)** through Meta's official API (Facebook
  Login + resumable upload of the stored original). Confirmation screen with account, file
  and final caption. Progress (Preparing / Uploading / Processing / Publishing), results
  with permalink, error details and retry. `/instagram` connection screen: Not configured /
  Configured but unverified / Connected / Authentication expired / Unavailable /
  Operationally verified.
- Duplicate-safe publishing: one open publication per video (database-enforced), persisted
  container IDs, no blind retries, `UNCERTAIN` state with read-only reconciliation, and
  "finish" that reuses the same container. Restart recovery never publishes.
- **Notification preferences** per event (notify / silent / off), defaulting to quiet
  progress and audible outcomes.
- **Chat cleanup** (opt-in): auto-remove short notices and reviewed video cards, remove
  your link messages after collection, replace old dashboards, and **Clean Up Now** /
  `/cleanup`. Telegram messages only, within Telegram's 48 h limit.
- Diagnostics: X extraction status and failures, Instagram connection and token-expiry
  warnings, publishing jobs (in progress / uncertain / failed / last), notification and
  cleanup status. Exports include publication failures with Meta error codes.
- Optional read-only live checks: `REPOSTKIT_LIVE_X_URL`, `REPOSTKIT_LIVE_INSTAGRAM_CHECK`.

### Changed
- Download failures and duplicates now follow notification preferences. A *notify* outcome
  is sent as a new message, because Telegram doesn't notify for edits.
- Reminder text and queue screen explain manual publishing vs. reminders.
- Clearer settings and storage descriptions for media retention vs. chat cleanup.
- Redaction also covers Meta access tokens.

### Fixed
- An interrupted discard (bot stopped between recording and deleting files) is now completed
  at the next maintenance run, keeping the database and the disk consistent.

### Database
- Migration 2 (additive): `media_items.media_count`, `publications`, `chat_messages`.
  Existing data and preferences are unchanged.

## [1.0.0] — 2026-12-01

First release: TikTok and Instagram collection, review workflow, library, posting queue
and reminders, captions, duplicate detection, diagnostics, storage management, Docker.

## Commit history

| Commit | Tag | Summary |
|---|---|---|
| `cdc89e6` | `v1.0.0` | RepostKit v1: self-hosted Telegram bot for collecting and queueing short videos — TikTok/Instagram adapters (yt-dlp), safe URL parsing, persistent download pipeline with retries and recovery, FFmpeg previews/thumbnails, review workflow, library, posting queue with at-most-once reminders, caption presets and hashtag groups, duplicate detection, diagnostics with redacted export, storage/retention, owner-only access, Docker. |
| `706d2e5` | — | RepostKit V1.1 feature work: X/Twitter adapter (incl. `t.co`, multi-video posts), optional manual Instagram Reels publishing via Meta's official API with duplicate-safe state machine and reconciliation, notification preferences, opt-in Telegram chat cleanup, diagnostics extensions, Meta token redaction, interrupted-discard repair, schema migration 2, 131 new tests, documentation. |
| *(this commit)* | `v1.1.0` | Release V1.1.0: changelog commit history. |
