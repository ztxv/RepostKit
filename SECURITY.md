# Security policy

RepostKit is self-hosted: each owner runs their own copy, with their own bot token and
data. A vulnerability in RepostKit can expose that owner's token, media or chat, so
reports are taken seriously.

## Supported versions

| Version | Supported |
|---|---|
| 2.2.x | ✅ |
| 2.0.x | Security fixes until 2.2 has been out for a while; please upgrade |
| < 2.0 | ❌ |

## Reporting a vulnerability

**Please don't open a public issue.**

- Use GitHub's **private vulnerability reporting** (the repository's **Security** tab →
  **Report a vulnerability**) if it's available to you.
- Otherwise, contact the maintainer privately through their GitHub profile and ask for
  a private channel. Don't include exploit details in the first message.

Include the version (`python -m app check` prints it), how RepostKit is deployed (local,
Docker, Mini App on or off), the steps to reproduce, and the impact you expect. **Never
send real tokens, cookies or `.env` files.** Use placeholders. If a secret has leaked,
revoke it first: `/revoke` in BotFather for the bot token, and regenerate Meta tokens.

You can expect an acknowledgement within a week. Fixes are released as patch versions and
credited in the changelog, unless you'd rather not be named.

## Scope

In scope:

- Bypassing the owner check, in the chat or in the Mini App (`initData` verification,
  sessions, Origin checks)
- Leaking the bot token, Meta tokens, cookies or local paths to Telegram, the browser,
  logs or diagnostic exports
- Server-side request forgery through link parsing, short-link resolution or yt-dlp
- Path traversal or serving files outside the built frontend and `DATA_DIR` media
- Unsigned or long-lived media URLs; sending media to anyone other than the owner
- Command injection through yt-dlp or FFmpeg arguments

Out of scope:

- Problems that need an attacker who already controls the host, the `.env` file or the
  owner's Telegram account
- Exposing the Mini App or its port without a TLS tunnel or proxy, against the
  documentation
- Platforms changing their sites, rate limits or login requirements
- Vulnerabilities in yt-dlp, FFmpeg, Telegram or Meta themselves. Report those upstream.

## Hardening checklist for owners

- Keep `.env` and any cookies file private (`chmod 600`), and never commit them.
- Leave `MINI_APP_HOST=127.0.0.1` unless your proxy runs elsewhere, and expose the Mini App
  only through HTTPS.
- Update regularly: `pip install -U yt-dlp`, and pull new RepostKit releases.
- Share diagnostic reports only after reading them. They're redacted, but you know your
  setup best.
