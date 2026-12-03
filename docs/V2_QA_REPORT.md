# V2.0 visual and functional QA report

**Environment:** headless Chromium (Playwright 1.63) against `python -m app devserver --seed`
(demo data: 10 videos in every status, one failed and one active download). Telegram was
simulated by the dev server's mock bridge, which sends **genuinely signed** launch data, so
the real server-side verification ran. Real Telegram clients were **not** tested.

Sample screenshots are in [`docs/assets/screenshots/v2.0/`](assets/screenshots/v2.0/).

## Coverage

| Screen | 320 dark | 390 dark | 390 light | 1280 light |
|---|---|---|---|---|
| Home | ✅ | ✅ | ✅ | ✅ |
| Library (grid) | ✅ | ✅ | ✅ | ✅ |
| Library (list) | ✅ | ✅ | ✅ | ✅ |
| Video detail (top + scrolled) | ✅ | ✅ | ✅ | ✅ |
| Queue (order) | ✅ | ✅ | ✅ | ✅ |
| Queue (schedule sheet) | ✅ | ✅ | ✅ | ✅ |
| Activity | ✅ | ✅ | ✅ | ✅ |
| Settings | ✅ | ✅ | ✅ | ✅ |
| Storage | ✅ | ✅ | ✅ | ✅ |
| Diagnostics | ✅ | ✅ | ✅ | ✅ |
| Captions manager | ✅ | ✅ | ✅ | ✅ |
| Add video (empty + detected) | ✅ | ✅ | ✅ | ✅ |

No console errors or page errors occurred during the screenshot runs or the end-to-end suite.
Horizontal overflow is checked automatically on every tab at 320, 375, 390, 430, 768 and
1280 px (`frontend/e2e/app.spec.ts`).

## Issues found and fixed

| # | Issue | Fix |
|---|---|---|
| 1 | The segmented control's indicator used `.thumb`, which collided with the media thumbnail style and broke its layout | Renamed to `.seg-thumb` |
| 2 | Captions didn't clamp to 2–3 lines: an inline `display:block` overrode `-webkit-box` | Removed the inline display |
| 3 | The video player was left-aligned on wide screens | Wrapped in a centred `.media-col` |
| 4 | Dates in the detail "Details" list were truncated at 320 px | Shorter date-time format |
| 5 | Queue rows were cramped at 320 px (position, thumbnail, text, up/down, menu) | Position badge moved onto the thumbnail. Up/down buttons hidden below 480 px; "Move up/down/top/end" are in the row menu instead |
| 6 | "Undo" after removing from the queue couldn't restore the exact position | Removed. The menu item explains that the video stays approved in the library, and it's one tap to queue it again |
| 7 | Hidden screens (kept mounted to preserve scroll) still received clicks in tests | Inactive screens use `visibility:hidden`; tests scope to the visible screen |
| 8 | A mixed-case or `:443` public URL would make every write fail the Origin check | The URL is normalised to the exact form browsers send as `Origin` (tested) |
| 9 | The Vite dev proxy forwarded the dev origin and was refused | The proxy rewrites `Origin` to the dev server |

## Functional checks (automated, end-to-end)

- Home shows real counts, and Telegram `ready()` is called exactly once.
- Outside Telegram → "Open RepostKit in Telegram". Forged launch data → sign-in refused, no app shell.
- Library filter → detail → Telegram BackButton → Library → Home; BackButton hides at the root.
- Approve updates the detail, library and Home counts.
- Queue reorder persists across a reload.
- Add video detects the platform and flags a duplicate.
- Theme follows Telegram live; an explicit theme survives a reload.
- Interface mode switches both ways and persists.
- Failed download shows a human explanation, Retry, and technical details.
- Search with no results shows an empty state.

## Accessibility notes

- All icon buttons have accessible names (the tests select them by name).
- Segmented controls and pickers use `radio` roles; menus use `menuitem`.
- Visible focus rings; Escape closes sheets; primary touch targets are at least 44 px tall.
- `prefers-reduced-motion` and an in-app "Reduce motion" setting disable animations.
- Text and accent colours were chosen for contrast on both themes. No automated contrast audit
  (such as axe) was run.

## Not verified

- Real Telegram clients (iOS, Android, Desktop, Web K/A): safe areas, haptics, header colours
  and the closing confirmation could only be checked through the mock.
- Real video playback of long or large originals over a tunnel.
- Screen readers (VoiceOver/TalkBack).
