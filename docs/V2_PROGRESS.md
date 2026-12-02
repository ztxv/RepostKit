# V2.0 progress checklist

Status of the RepostKit V2.0 Mini App work. ✅ done and verified by automated tests or
screenshots · 🟡 done but only verifiable in a real Telegram client · ⏭️ deliberately not
done (reason given).

## Foundation
- ✅ aiohttp web server in the bot process, off by default, bound to `127.0.0.1`
- ✅ `MINI_APP_ENABLED`, `MINI_APP_PUBLIC_URL`, `MINI_APP_HOST`, `MINI_APP_PORT` with validation
  and origin normalisation
- ✅ Shared `MediaActions` service used by the bot and the API
- ✅ Progress tracker and `/api/sync` revision for live updates
- ✅ No database migration (settings key/value table)
- ✅ Starts and stops with the bot
- 🟡 A port conflict is logged and the classic bot keeps running (implemented, not covered by a test)

## Security
- ✅ Server-side `initData` HMAC verification (cross-checked against aiogram's implementation)
- ✅ Expiry, duplicate-key, bot-user and owner-allowlist checks; `initDataUnsafe` never trusted
- ✅ In-memory random sessions (12 h, max 32), revoked or no-longer-owner sessions refused
- ✅ Same-origin + JSON-only writes, body size limit, per-IP rate limits
- ✅ CSP, `nosniff`, `no-referrer`, `frame-ancestors`, `no-store` on the API
- ✅ Whitelisted static files only. The data directory, database, logs and `.env` are never served
- ✅ Per-item, per-variant HMAC-signed media URLs (≤ 60 min), path confinement, Range support
- ✅ Bot token never sent to the frontend (tested)
- ✅ Dev server: explicit command, fake token, `127.0.0.1` only, separate data directory
- ✅ No automatic tunnels, DNS records or port forwarding

## Screens
- ✅ Home: status, add CTA, banners, stats, downloading, up next, recent, onboarding
- ✅ Add Video: detection, duplicate/in-progress warnings, force option, closing guard
- ✅ Library: grid/list, search, chips with counts, filter sheet, sorting, bulk select
- ✅ Video detail: player, actions by status, overflow menu, caption, details, undo on reject
- ✅ Caption editor: presets, hashtags, original, counter (2200), unsaved-change guard
- ✅ Queue: order view (drag, up/down, menu), scheduling sheet, upcoming by day
- ✅ Activity: active downloads, failures (details, retry, download anyway, dismiss), history
- ✅ Settings: theme, reduced motion, interface mode, downloads, content, notifications,
  chat cleanup, storage, accounts, diagnostics
- ✅ Captions manager: defaults, presets with live preview, hashtag groups
- ✅ Publishing: confirmation sheet, problems/warnings, status card, reconcile (never claims success)
- ✅ Auth gate: outside Telegram, forged data, not an owner, offline

## Telegram integration
- ✅ `ready()` once, `expand()`, vertical swipes disabled (≥ 7.7) (tested with the mock)
- ✅ Theme sync and live `themeChanged`; header/background (≥ 6.1) and bottom bar (≥ 7.10) colours
- ✅ BackButton synced with the navigation stack (tested with the mock)
- ✅ Haptics, safe-area insets, closing confirmation while editing
- ✅ Deep links (`?open=media-12`, `startapp`)
- ✅ Bot side: `web_app` buttons, chat menu button, `/app`, `/classic`, `/dashboard`, interface switch
- 🟡 Behaviour in real iOS/Android/Desktop Telegram clients was not checked (no device here)

## Quality
- ✅ 73 new Python tests; full suite 391 passed, 4 skipped (opt-in live tests)
- ✅ 16 Playwright end-to-end tests (iPhone 13 profile + widths 320–1280)
- ✅ Visual QA at 320 / 390 / 1280 px, dark and light (see [V2_QA_REPORT.md](V2_QA_REPORT.md))
- ✅ `ruff check`, `ruff format --check`, `tsc` and the Vite build pass; the build is deterministic
- ✅ CI: frontend build + "committed build is current" check + end-to-end job
- 🟡 Docker image build not run (no Docker daemon in the build sandbox)

## Documentation
- ✅ [MINI_APP.md](MINI_APP.md): setup, Cloudflare Tunnel / Tailscale / ngrok / reverse proxy, BotFather,
  security model, development, troubleshooting
- ✅ README, ARCHITECTURE, ROADMAP, CHANGELOG updated
- ✅ [V2_DEVELOPMENT_REPORT.md](V2_DEVELOPMENT_REPORT.md) with migration notes and known limitations

## Deliberately not done
- ⏭️ Pull-to-refresh: it conflicts with Telegram's swipe-to-close gesture. Data refreshes automatically.
- ⏭️ Download speed / ETA: yt-dlp's numbers are not reliable enough. Only real percentages are shown.
- ⏭️ Push updates (SSE/WebSocket): polling with an adaptive interval is simpler and enough for one owner.
- ⏭️ Persistent sessions: sessions are in memory. The app silently signs in again after a restart.
- ⏭️ Automatic publishing, AI features, fake Instagram flows: out of scope by specification.
