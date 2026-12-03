# Contributing to RepostKit

Thanks for helping. RepostKit is a small, self-hosted tool, and contributions that keep it
simple, safe and honest are very welcome.

## Ground rules

- **Small and focused.** One change per pull request. Discuss bigger ideas in an issue
  first.
- **No new infrastructure.** No external databases, brokers, paid services, browser
  automation or hosted backends. SQLite, the local disk and long polling are deliberate.
- **Respect platforms and creators.** Don't add anything that bypasses logins, private
  accounts, DRM or download restrictions, or that impersonates another client.
- **No secrets or media in the repository.** Never commit `.env`, cookies, tokens, logs,
  databases or downloaded videos. Use the demo data (`python -m app devserver --seed`)
  for screenshots.
- **Be honest about verification.** Say what you tested, how, and what you couldn't test.
  Mocked tests don't prove that real extraction works.

## Setting up

```bash
git clone https://github.com/ztxv/RepostKit.git
cd RepostKit
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

FFmpeg on your PATH enables the media tests. Without it, they're skipped.

For the Mini App you also need Node.js 22:

```bash
cd frontend
npm ci
npx playwright install chromium   # once
```

## Before you open a pull request

```bash
ruff check . && ruff format --check .
pytest
cd frontend && npm run build && npm run test:e2e
```

- **Tests for new behaviour.** Backend tests run offline: yt-dlp is replaced by
  `tests/fake_ytdlp.py` and Telegram by a recording session. Add a scripted scenario
  there rather than calling real platforms.
- **Commit the built frontend.** `npm run build` writes `app/web/static`. CI fails if the
  committed build is out of date.
- **Database changes** are new, additive migrations at the end of `MIGRATIONS` in
  `app/database/schema.py`. Never edit an existing migration or reset user settings.
- **UI changes** must work from 320 px to desktop, in light and dark themes. The
  end-to-end suite checks for horizontal overflow at several widths.
- **Docs.** Update the README, `docs/` and `CHANGELOG.md` (under *Unreleased*) when
  behaviour changes.

## Adding or fixing a platform

Read [docs/ARCHITECTURE.md → Adding a platform](docs/ARCHITECTURE.md#adding-a-platform)
and [docs/PLATFORMS.md](docs/PLATFORMS.md). In short: one adapter file, a canonical URL
and source ID for every link form, downloads restricted to the platform's yt-dlp
extractor, clear error messages, and URL tests for every form, including look-alike
hosts that must be rejected.

If a platform is broken for everyone, the fix is usually a newer yt-dlp. Check
`pip install -U yt-dlp` before changing an adapter.

## Live tests

`pytest -m live` makes real network requests and is never run in CI. Only use links to
content you own or are allowed to download (see `tests/test_live_smoke.py`). Never commit
those links if they're personal.

## Reporting bugs

Use the issue templates. Attach the **📤 Export Diagnostic Report** from `/health`
(tokens, cookies and local paths are redacted). Please still look it over before posting.
For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).
