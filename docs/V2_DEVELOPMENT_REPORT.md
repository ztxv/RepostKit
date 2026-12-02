# RepostKit V2.0 development report

## 1. Summary

V2.0 adds an optional **Telegram Mini App** to RepostKit without rebuilding the bot. A small
aiohttp server runs in the same process as the aiogram bot. It serves a prebuilt React app
and a JSON API that calls the **same services** as the bot, so both interfaces always show
the same library, queue, captions and settings. Classic stays the default. Existing
installs see no change until the owner sets `MINI_APP_ENABLED=true` and provides their own
HTTPS address.

## 2. What was built

| Area | Result |
|---|---|
| Backend | `app/web/` (server, auth, API, serialisation, dev server); `MediaActions`, `ProgressTracker`, posters; Mini App bot integration (`app/bot/miniapp.py`) |
| API | 45 routes: auth, bootstrap, sync, dashboard, media (list/detail/actions/bulk/caption/send/collect-more), signed files, publishing, queue (move/schedule), links/jobs, activity, captions, settings, storage, chat cleanup, accounts, diagnostics |
| Frontend | React 19 + TypeScript + Vite + TanStack Query, plain CSS tokens, about 5,700 lines. Gzipped build: about 92 KB main JS, 16 KB vendor, 8 KB CSS, plus 2 lazily loaded chunks |
| Screens | Home, Add Video, Library, Video detail, Caption editor, Queue, Activity, Settings (+ Downloads, Content, Notifications, Chat, Storage, Accounts, Diagnostics), Captions manager, Publishing |
| Bot | Interface modes, `/app`, `/classic`, `/dashboard`, `web_app` buttons on cards and the dashboard, chat menu button, Settings → 🖥️ Interface |
| Tooling | `python -m app devserver` with a mock Telegram client; Playwright end-to-end suite; CI jobs |
| Docs | `MINI_APP.md`, README, ARCHITECTURE, ROADMAP, CHANGELOG, progress checklist, QA report, this report |

## 3. Security implementation

- **Identity** comes only from Telegram's signed `initData`, verified on the server with HMAC-SHA256
  (secret derived from the bot token with `WebAppData`). Checks: signature (constant-time),
  duplicate keys, `auth_date` at most 24 h old and not in the future, `user` present and not a
  bot, user ID in `TELEGRAM_OWNER_ID`. `initDataUnsafe` is never read for identity. Knowing a
  user ID is not enough.
- **No owner-discovery bypass:** configuration requires at least one numeric owner ID, so
  the web server can't run without an authorised owner.
- **Sessions:** 256-bit random bearer tokens, in memory, 12 h, at most 32. They are checked
  again against the owner list on every request.
- **Bot token** stays on the server. A test asserts that it never appears in any response.
- **Writes:** JSON only, same `Origin` as the configured public URL, size-limited, rate-limited.
  No CORS headers are ever sent.
- **Files:** only the build output is served statically. Media is streamed by ID through
  HMAC-signed URLs, bound to item, variant, expiry and download flag, valid ≤ 60 min.
  Paths come from the database and are confined to `DATA_DIR`. Discarded items return 410.
- **Headers:** CSP (`script-src 'self' telegram.org`), `frame-ancestors` for Telegram Web,
  `nosniff`, `no-referrer`, `no-store` for the API.
- **Exposure:** binds to `127.0.0.1` by default. Docker publishes `127.0.0.1:8080` only.
  RepostKit never creates tunnels, DNS records or port forwards. The docs explain the
  options and leave the decision to the owner.
- **Dev mode:** a separate explicit command with a fake token, a separate data directory and
  `127.0.0.1`. It isn't reachable from the production entry point.

## 4. Verification

**Ran and passed**

| Check | Result |
|---|---|
| `pytest` (full suite) | 391 passed, 4 skipped (opt-in live network tests) |
| New Python tests | 73 (`tests/test_web.py`, `tests/test_miniapp_bot.py`) |
| Playwright end-to-end | 16 / 16 |
| `ruff check`, `ruff format --check` | clean |
| TypeScript (`tsc -b`) + `vite build` | clean; rebuilding produces identical files |
| Visual QA | 56 screenshots (14 screens/states × 4 theme/width combinations), no console errors. See [V2_QA_REPORT.md](V2_QA_REPORT.md) |
| CI workflow YAML | parses |

**Not verified (couldn't be run here)**

- **Inside a real Telegram client.** All Telegram behaviour was exercised through a mock
  bridge that sends genuinely signed `initData`. It is *not* confirmed live in Telegram.
- **Docker image build.** There's no Docker daemon in the build sandbox. The Dockerfile
  change is small (the static build is committed, so no Node stage is needed).
- **Cloudflare Tunnel / Tailscale / ngrok.** These are documented but not run.
- **The new CI jobs** have not run on GitHub yet.
- Screen readers and an automated contrast audit.

## 5. Decisions and trade-offs

- **aiohttp instead of FastAPI:** aiohttp is already installed with aiogram, so there are
  no new runtime dependencies, and it shares the event loop with the bot.
- **Integer IDs + signed file URLs:** IDs alone grant nothing. Every file URL is signed
  and short-lived.
- **In-memory sessions:** nothing secret is stored on disk. The app signs in again silently
  after a restart.
- **Polling `/api/sync` instead of WebSockets:** it's simple and works through any
  tunnel. It polls every 1.5 s while jobs run, otherwise every 5 s, and pauses when hidden.
- **No pull-to-refresh:** it conflicts with Telegram's swipe-down-to-close. Data refreshes
  on its own.
- **No download speed/ETA:** only real percentages are shown. The bar is indeterminate when
  the total size is unknown.
- **Jobs started from the Mini App** have no Telegram chat, so they don't post progress
  messages in the chat. Results still appear in the app and the bot's library.
- **Removing from the queue has no undo:** the original position can't be restored exactly.
- **Dirty sheets:** closing the whole Mini App asks for confirmation (Telegram's closing
  confirmation). Dismissing a single sheet with the scrim or back button doesn't ask.
- **The built frontend is committed**, so Python-only installs and Docker need no Node. CI
  fails if the committed build is out of date.

## 6. Migration notes (1.1 → 2.0)

- **No database migration.** New preferences (`interface_mode`, `theme`, `reduced_motion`,
  `library_view`) live in the existing `settings` key/value table with defaults.
- **Behaviour is unchanged by default:** `MINI_APP_ENABLED=false` and the interface stays
  Classic. Upgrade with `git pull` + `pip install -r requirements.txt` (or rebuild the image).
- To try the Mini App, follow [MINI_APP.md](MINI_APP.md). To go back, switch the interface to
  Classic (or send `/classic`) and optionally set `MINI_APP_ENABLED=false`. Nothing is deleted.
- `docker-compose.yml` now maps `127.0.0.1:8080:8080`. This is harmless when the Mini App is
  disabled.

## 7. Known limitations

- A public HTTPS address is required for Telegram to open the app. The owner provides it.
- Sessions don't survive a restart (silent re-sign-in).
- Instagram publishing progress inside the Mini App is shown by status, not by upload bytes.
- The app was designed and tested at 320–1280 px. Very old Telegram clients (WebApp API
  < 6.1) get the app without native header colours.

## 8. Suggested next steps

1. Enable it on your server, open it from Telegram on your phone, and report anything off,
   especially safe areas, keyboard behaviour and video playback over your tunnel.
2. Let the new CI jobs run on GitHub.
3. Possible later work: SSE push updates, byte-level publishing progress, swipe gestures for
   review, and persistent sessions.
