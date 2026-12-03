## What and why

<!-- What does this change, and what problem does it solve? Link the issue if there is one. -->

## How it was verified

<!-- Be specific. Separate what ran for real from what was mocked. -->

- [ ] `ruff check . && ruff format --check .`
- [ ] `pytest`
- [ ] Frontend: `npm run build` (committed) and `npm run test:e2e`, if the Mini App changed
- [ ] Checked by hand in Telegram (say which client)
- [ ] Live download tested (say which platform). Mocked tests alone don't count.

## Checklist

- [ ] No secrets, cookies, logs, databases or media files are included
- [ ] Database changes are new, additive migrations
- [ ] UI works from 320 px to desktop, in light and dark themes
- [ ] README / `docs/` / `CHANGELOG.md` updated where behaviour changed
