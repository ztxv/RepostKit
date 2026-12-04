# RepostKit Mini App (V2)

RepostKit V2 adds a **Telegram Mini App**: a touch-friendly interface that opens inside
Telegram and works on the same library, queue, settings and downloads as the classic bot.
It is optional. With the Mini App disabled (the default), RepostKit behaves exactly like V1.

- [What you get](#what-you-get)
- [Saving videos to your phone](#saving-videos-to-your-phone) (V2.2)
- [How it works](#how-it-works)
- [Setup](#setup)
  - [1. Enable the web server](#1-enable-the-web-server)
  - [2. Give it a public HTTPS address](#2-give-it-a-public-https-address)
  - [3. Tell RepostKit the address and restart](#3-tell-repostkit-the-address-and-restart)
  - [4. Register it with BotFather](#4-register-it-with-botfather)
  - [5. Choose your interface](#5-choose-your-interface)
- [Docker](#docker)
- [Interface modes](#interface-modes)
- [Security model](#security-model)
- [Developing the frontend](#developing-the-frontend)
- [Troubleshooting](#troubleshooting)

## What you get

| Screen | What it does |
| --- | --- |
| **Home** | A status header showing Instagram and the publishing mode, an integrated collect field, and real counts (to review, approved, queued, published). **Up next** shows a countdown and says whether it is an *Automatic publication* or a *Reminder only*. A **weekly timeline** is built from your existing schedules: step between weeks and tap a day to list its items. The automation panel has pause/resume. Also active downloads with real progress, recent videos, and failed downloads. A guided start when the library is empty. |
| **Add video** | Paste a link or a whole message. The platform is detected as you type, and duplicates and links that are already downloading are flagged. Collection runs in the background and survives closing the app. |
| **Library** | Grid or list (remembered), search by creator, caption or `#id`, status chips with counts, platform filter, newest/oldest first, incremental loading. Long-press or **Select** for bulk approve, queue, reject or discard (confirmation required). |
| **Video** | Native playback of the original, or of the preview when the original can't play in a WebView: a smaller copy when the original is over Telegram's limit, or an H.264 copy when its format (e.g. HEVC or VP9) doesn't play everywhere. Each is labelled as such. **Save Video** (sent to your Telegram chat, see below), status actions, caption editor with presets, hashtags and the original caption, copy, **Download File**, open the source, scheduling, and Instagram publishing when it is configured. |
| **Queue** | Drag-and-drop or up/down/top/end reordering (saved on the server, rolled back if it fails), reminder scheduling in your timezone, and an upcoming-by-day view. **Schedule…** asks whether you want a reminder (never posts) or automatic publication. Automatic items show their status, local time and countdown, with Edit Caption, Reschedule, Publish Now, Pause, Cancel and Return to Manual Review. |
| **Activity** | Downloads in progress, failures with a plain-language reason, retry, "download anyway" for duplicates, technical details behind a disclosure, and the event history. Dismiss a failure or history entry with its ✕, mark every failure as read with **Dismiss all**, or **Clear history** (asks first). Dismissing and clearing never touch videos, captions, favourites, the queue, publications or downloads in progress. |
| **Settings** | **Appearance**: three theme collections, each with Light, Dark and System, a live preview and Reduce motion (see [APPEARANCE.md](APPEARANCE.md)). Also **Publishing automation** (mode, pause, delay, spacing, caption, missed rule and heads-up; see [PUBLISHING_AUTOMATION.md](PUBLISHING_AUTOMATION.md)), downloads, captions and hashtags (with live preview), content and timezone, notifications, chat tidiness, storage and retention, accounts, and diagnostics. Every option maps to a setting the bot also uses. |

The design follows Telegram's light/dark scheme unless you pick one, and tints Telegram's
header and bars to match. It respects safe areas and uses Telegram's native back button and
haptics. It works from 320 px phones up to desktop:
- **phones** have a bottom tab bar;
- **tablets** have an icon rail;
- **desktop** has a sidebar that collapses to the rail.

The theme collections are **Obsidian** (default), **Glacier** and **Studio**. Changing them
never affects publishing, schedules or automation. See [APPEARANCE.md](APPEARANCE.md).

## Saving videos to your phone

<p align="center"><img src="assets/diagrams/save-video-flow.svg" width="860" alt="Tap Save Video, RepostKit sends the video to your bot chat as a native Telegram video, then use Telegram's save option"></p>

**Save Video**, under the player, sends the stored video to your private chat with the
bot as a normal Telegram video. Open the chat, tap the video, and use Telegram's own save
option: **Save to Photos** on iPhone, **Save to Gallery** on Android.

Why it works this way: a Mini App is a web page. When it downloads a file (Telegram's
`downloadFile`, or any browser download), iOS saves it to the **Files** app. No web page,
Mini App or bot can write straight into the Photos library. A video that arrives in a
Telegram chat, though, can be saved to Photos in two taps, and Telegram handles the
gallery permission itself.

<p align="center">
  <img src="assets/screenshots/detail-reddit.png" width="230" alt="Video screen with the Save Video button">
  &nbsp;
  <img src="assets/screenshots/save-video-sending.png" width="230" alt="Save Video while sending">
  &nbsp;
  <img src="assets/screenshots/save-video-sent.png" width="230" alt="Save Video after sending: Sent to Telegram, with Send again and Close app">
</p>
<p align="center"><sub>Demo data from the development server, where delivery is simulated.</sub></p>

What the button does:

- **Sending…** → **Sent to Telegram**, with a short note on where to find the video and
  links to **Send again** or **Close app**. Closing the app while it sends is fine: the
  upload continues on the server, and reopening the video shows the result.
- **Repeated taps don't send copies.** A tap while it's sending joins the same upload, and
  a tap right after it was sent just reminds you it's in the chat. **Send again** is
  always deliberate.
- **Reuses Telegram's copy.** If Telegram already has the file (from the collection card
  or an earlier send), it's re-sent instantly without uploading again.
- **Original quality.** The stored original is sent when Telegram can play it inline. A
  format that can't play inline is sent as a file instead (and the note says so). A video
  larger than Telegram's upload limit (50 MB on the standard Bot API) is sent as the
  labelled compressed preview, and the original stays on disk.
- **Failures are explained.** "Delivery failed — Retry" appears with a plain reason. The
  error details stay in your logs.
- It always goes to the owner who tapped it, never to another chat. Uploads are limited
  to 12 a minute and 2 at a time.

**Download File** is still there: in the **⋯** menu, or as the main button if you set
**Settings → Telegram → Save Video button** to **Download file**. It uses Telegram's
download sheet where the client supports it (Bot API 8.0+), and otherwise opens the signed
file link in the browser. On iPhone that ends up in Files, which suits some workflows.

The classic bot's **📥 Save Video** button uses the same delivery code, so both interfaces
behave the same.

## How it works

```
Telegram app ──opens──▶ https://your-public-address/ ──tunnel/proxy──▶ 127.0.0.1:8080
                                                                        │
                                       RepostKit process ───────────────┘
                                       ├─ aiogram bot (long polling, unchanged)
                                       ├─ aiohttp web server: Mini App + JSON API
                                       └─ the same services, database and download worker
```

- The web server runs **inside the bot process** on the same event loop. There is one
  worker, one database connection and one download queue, so nothing competes. It adds no
  new Python dependencies (aiohttp already ships with aiogram).
- The frontend (React + TypeScript) is **prebuilt** into `app/web/static`. You don't need
  Node.js to run RepostKit.
- The bot keeps using long polling, and no webhook is involved. Only the Mini App page and
  its API need the public HTTPS address.

## Setup

### 1. Enable the web server

In `.env`:

```env
MINI_APP_ENABLED=true
MINI_APP_HOST=127.0.0.1
MINI_APP_PORT=8080
```

Restart RepostKit. The log shows `Mini App web server listening on http://127.0.0.1:8080`.
Opening that address in a normal browser shows "Open RepostKit in Telegram". That's
expected: the app only works with the signed launch data Telegram provides.

`127.0.0.1` means only programs on the same computer can connect. Keep it that way unless
your tunnel or proxy runs on another machine.

### 2. Give it a public HTTPS address

Telegram opens Mini Apps only over **public HTTPS**, so the local server needs an address
the Telegram app can reach. **RepostKit never creates tunnels, DNS records or port
forwards by itself.** You choose and run one of the options below, and you can stop it at
any time. You don't need to open ports on your router.

**Cloudflare Tunnel (recommended, free)** creates an outbound-only connection from your
computer to Cloudflare. Install
[`cloudflared`](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/),
then pick one:

- *Quick test (no account, the address changes every run):*

  ```bash
  cloudflared tunnel --url http://127.0.0.1:8080
  ```

  It prints an address like `https://random-words.trycloudflare.com`. This is fine for
  trying the Mini App, but you'll need to update `MINI_APP_PUBLIC_URL` and BotFather every
  time it changes.

- *Permanent address (needs a domain on Cloudflare):*

  ```bash
  cloudflared tunnel login
  cloudflared tunnel create repostkit
  cloudflared tunnel route dns repostkit repostkit.example.com
  cloudflared tunnel run --url http://127.0.0.1:8080 repostkit
  ```

  To run it at startup, see Cloudflare's guide to
  [running a tunnel as a service](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/configure-tunnels/local-management/as-a-service/).

**Alternatives:**

- **Tailscale Funnel**: `tailscale funnel 8080` publishes the port at
  `https://<machine>.<tailnet>.ts.net`.
- **ngrok**: `ngrok http 8080`. A reserved domain keeps the address stable.
- **Your own reverse proxy** (Caddy, nginx, Traefik) on a server with a domain and TLS,
  forwarding to the RepostKit host. If the proxy is on another machine, set
  `MINI_APP_HOST` to an address that machine can reach, and restrict it with a firewall.

Whatever you use, forward the **whole site**: `/`, `/assets/*` and `/api/*`.

### 3. Tell RepostKit the address and restart

```env
MINI_APP_PUBLIC_URL=https://repostkit.example.com
```

The value must be plain `https://` with no credentials, query string or `#fragment`.
After a restart, the **Mini App** row in Diagnostics (in the bot and in the app) shows
whether that address reaches this RepostKit: it calls `/api/health` through it.
`python -m app check` shows the configuration.

Once a public URL is set, the classic dashboard gets an **📱 Open Mini App** button and
`/app` opens the Mini App.

### 4. Register it with BotFather

This step is optional but recommended. It adds an **Open** button to the bot's profile and
enables `t.me/<your_bot>?startapp` links.

1. Open [@BotFather](https://t.me/BotFather) → `/mybots` → your bot → **Bot Settings** →
   **Configure Mini App** → **Enable Mini App**.
2. Send your `MINI_APP_PUBLIC_URL`.

You don't need to configure the menu button in BotFather. In Mini App mode RepostKit sets
your chat's menu button to **RepostKit** itself, and switching back to Classic mode
restores the normal command menu. A link such as `https://t.me/<your_bot>?startapp=media-12`
opens video #12 directly. `queue`, `library`, `activity` and `settings` work too.

### 5. Choose your interface

In the bot: **⚙️ Settings → 🖥️ Interface**. In the app: **Settings → Interface**. See
below.

## Docker

`docker-compose.yml` already sets `MINI_APP_HOST=0.0.0.0` inside the container and maps
the port to the host's loopback only (`127.0.0.1:8080:8080`). Set `MINI_APP_ENABLED` and
`MINI_APP_PUBLIC_URL` in `.env`, run the tunnel on the host against
`http://127.0.0.1:8080`, and run `docker compose up -d --build`.

If `cloudflared` runs as another compose service on the same network, point it at
`http://repostkit:8080` instead. You can then remove the `ports:` mapping.

## Interface modes

| | Classic Telegram (default) | Mini App |
| --- | --- | --- |
| `/start`, `/menu` | The full in-chat dashboard (unchanged from V1) | A compact message with **Open RepostKit** and **Classic Dashboard** buttons |
| Chat menu button | Bot commands | Opens the Mini App |
| Notifications | As before | As before, plus an **📱 Open in App** button |
| Mini App | Available from the dashboard button and `/app` | Primary interface |

- Existing installations stay in **Classic** mode after the update.
- Switching never deletes, resets, interrupts or restarts anything: downloads keep running,
  and the library, queue and settings are shared.
- `/classic` (or `/dashboard`) always opens the classic dashboard, whatever the mode.
- Mini App mode can only be selected while a public URL is configured. If the URL is
  removed later, the bot falls back to classic behaviour automatically.

## Security model

The Mini App is reachable from the internet through your tunnel, so it is locked to the
owner IDs in `TELEGRAM_OWNER_ID`:

- **Launch data is verified on the server.** Telegram signs the `initData` it gives the
  app with your bot token. RepostKit recomputes the HMAC-SHA256 with a constant-time
  comparison, rejects launch data older than 24 hours, timestamps in the future, duplicate
  fields and bot accounts, then checks the user against the owner allowlist. The client's
  `initDataUnsafe` is never trusted, and knowing a Telegram user ID is not enough to get in.
- **Sessions** are random 256-bit tokens kept only in memory for 12 hours. A restart signs
  everyone out, and the app silently signs back in with fresh launch data.
- **Every API route requires a session**, except sign-in and the health check. Media files
  (thumbnails, previews, originals) use per-item, per-variant HMAC-signed URLs that expire
  within an hour. Downloads have their own signature. Files of discarded videos are never
  served.
- **No filesystem exposure.** Only the built frontend files are served, from a whitelist.
  The data directory, database, logs, `.env`, cookies and stored paths are never reachable.
  API responses contain no local paths, tokens or Telegram file IDs, and stored paths are
  re-checked against the data directory before any file is sent.
- **Browser protections.** A Content-Security-Policy that allows scripts only from the app
  itself and `telegram.org`, and framing only by Telegram's web clients. Also
  `nosniff`, `no-referrer`, `no-store` on API responses, `private` caching for media, an
  Origin check on every write (with JSON-only bodies, CSRF is not possible), 64 KB request
  limits, rate limits on sign-in, API and file requests, and generic error messages (the
  details stay in your logs, with secrets redacted).
- **Save Video** sends only to the signed-in owner's own chat (the destination isn't a
  parameter), refuses discarded or missing files, and is rate-limited.
- **The bot token never reaches the browser.**
- The local server binds to `127.0.0.1` by default, and RepostKit never exposes itself.

The **development server** (`python -m app devserver`, below) uses a fake token, isolated
test data and binds to `127.0.0.1` only. It does not exist in a normal run, and it has no
authentication bypass: its mock Telegram bridge provides launch data that is genuinely
signed with the fake token and verified the same way.

## Developing the frontend

```bash
# Backend with demo data (no Telegram, fake token, ./data-dev — never your real data):
python -m app devserver --seed            # http://127.0.0.1:8090/
python -m app devserver --seed --simulate-instagram   # + an offline simulated Instagram
                                          # account, to try publishing automation

# Frontend with hot reload, proxying /api to the dev server:
cd frontend
npm ci
npm run dev                               # http://127.0.0.1:5173/

npm run build                             # type-check + build into app/web/static (commit it)
npx playwright install chromium           # once
npm run test:e2e                          # end-to-end tests against a fresh seeded dev server
npm test                                  # unit tests, incl. token completeness and WCAG contrast
E2E_VISUAL=../shots npx playwright test visual   # screenshots of all 6 appearances x 8 sizes
```

The dev server's mock Telegram bridge accepts query parameters for testing:
`?theme=light|dark`, `?tgver=6.0` (an older client), `?tg=none` (opened outside Telegram),
`?tg=bad` (forged launch data), and `?safetop=47&safebottom=34` (notch and home indicator).

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| No Mini App button in the bot | Set `MINI_APP_ENABLED=true` **and** `MINI_APP_PUBLIC_URL`, then restart. `python -m app check` shows the state. |
| "Open RepostKit in Telegram" | You opened the address in a normal browser. Open it from the bot instead. |
| "This RepostKit is private" | The Telegram account isn't in `TELEGRAM_OWNER_ID`. |
| Save Video put the file in the iPhone Files app | You're on **Download file** mode, or an older version. Set **Settings → Telegram → Save Video button** to **Telegram chat**. |
| "Delivery failed — Retry" | Telegram refused the upload. Retry; if it persists, send `/start` to the bot (it can't message you if you stopped it) and check `/health`. |
| "Couldn't sign you in" | Usually a stale launch: close the Mini App and open it again. Check that the bot token in `.env` is the token of the bot you opened the app from. |
| "Can't reach RepostKit" / blank page | The tunnel or proxy is down, or points to the wrong port. Open `MINI_APP_PUBLIC_URL/api/health` in a browser: it should show `{"ok": true}`. |
| "Cross-origin requests are not allowed" | `MINI_APP_PUBLIC_URL` doesn't match the address the app was opened from (for example, an old quick-tunnel address). Update it and restart. |
| A video won't play | Some originals (HEVC, VP9) can't play in every WebView. The app falls back to the preview, or you can download the file or send it to Telegram. |
| Web server failed to start (port in use) | Change `MINI_APP_PORT`, and point the tunnel at the new port. The classic bot keeps running either way. |
| "Mini App frontend is not built" | You're running from a source checkout without `app/web/static`. Run `npm ci && npm run build` in `frontend/`. |
