# Appearance and design system (V2.5)

The Mini App ships three theme **collections** (families). Each comes in **Light**, **Dark**
and **System**. Choose them in **Settings → Appearance**, which has a live preview.

| Collection | Character | Type |
| --- | --- | --- |
| **Obsidian** *(default)* | Industrial minimalism. Near-black, hairline borders, flat surfaces, compact radii, a violet accent and monospace labels. | Geist, Geist Mono |
| **Glacier** | Soft futurism. Cool blue-grey surfaces, frosted bars, generous radii, pill chips and soft depth. | Inter |
| **Studio** | Editorial minimalism. Warm paper tones, ruled metrics and a serif for titles and numbers. | Inter, Newsreader |

The default is **Obsidian · System**. Obsidian Dark is what you see in a dark Telegram.

## What the choice affects (and what it never affects)

- The choice only changes presentation. Two attributes on `<html>` are switched
  (`data-family`, `data-theme`), and CSS custom properties do the rest.
- Switching is instant. There is no reload and no remount, so scroll positions, an open
  caption editor and a playing video are all kept. A 180 ms cross-fade is used unless
  reduced motion is on.
- **It never touches publishing modes, schedules, the queue or the automation pause.**
  The setting goes through the same `PATCH /api/settings` as every other preference. It
  validates only `theme_family` / `theme` and changes nothing else. A Playwright test
  checks that `GET /api/automation` and `GET /api/queue` are identical before and after a
  theme change.
- Opening, closing or resizing the Mini App does not trigger any request that can publish.

## Persistence

| Where | What | Why |
| --- | --- | --- |
| Server settings (`theme_family`, `theme`) | collection + mode | Follows you across devices. |
| `localStorage["rk.appearance"]` | a cached copy | Lets `theme-boot.js` paint the right theme before React starts (no flash). |
| `localStorage["rk.nav"]` | `collapsed` / `expanded` | Desktop sidebar state, per device. |

**System** resolves on each device: first Telegram's `colorScheme` (and live
`themeChanged` events), then the OS `prefers-color-scheme`. An explicit Light or Dark
always wins over both.

`frontend/public/theme-boot.js` is a tiny same-origin script loaded from `<head>`. Inline
scripts are blocked by the Content-Security-Policy, so it is a file. The server serves it
with `Cache-Control: no-cache`. It mirrors `resolveScheme()` in `src/lib/theme.ts` and
never blocks startup.

## Telegram integration

After every change, the app reads `--chrome-top` and `--chrome-bottom` from the active
palette. It then calls `setHeaderColor`, `setBackgroundColor` (Bot API 6.1+) and
`setBottomBarColor` (7.10+), and updates the browser's `theme-color` meta. Older clients
skip the calls they don't support. Safe-area insets (`--safe-*`) use the larger of
Telegram's inset and the browser's `env(safe-area-inset-*)`.

## Tokens

All tokens live in [`frontend/src/styles/tokens.css`](../frontend/src/styles/tokens.css),
in three layers:

1. **`:root`**: scales shared by everything:
   - spacing `--space-1…8`, `--gutter`, `--touch: 44px`;
   - layout: `--nav-w`, `--nav-w-rail`, `--content-max`;
   - motion: `--ease*`, `--dur-1…3`;
   - safe areas;
   - font fallbacks (system UI, CJK, emoji).
2. **`[data-family]`**: materials and typography:
   - fonts and the type scale: `--fs-*`, `--fw-*`, `--ls-*`, `--tt-label`;
   - radii `--r-*`;
   - panel shadow and highlight, bar blur, navigation indicator, metric style.
3. **`[data-family][data-theme]`**: the palette. Every value is semantic:
   - surfaces: `--bg`, `--surface`, `--surface-2/3`, `--surface-raised`;
   - lines and text: `--line*`, `--text`, `--text-2`, `--text-3`;
   - accent: `--accent*`, `--on-accent`, `--focus`;
   - status, each with a `-soft` variant: `--success`, `--warn`, `--error`, `--info`;
   - materials: `--bar-bg`, `--toast-*`, `--skeleton-*`;
   - Telegram chrome: `--chrome-top`, `--chrome-bottom`.

Components never use raw colours. Any element can carry `data-family` and `data-theme` to
render a scoped preview, as the Appearance page does with `.theme-scope`.

### Accessibility rules enforced by tests

`frontend/tests/tokens.test.mjs` parses the token file and fails when:

- a palette or family is missing a token the others define;
- `--text`, `--text-2`, `--text-3`, `--accent-text` or any status colour falls below
  **4.5:1** on `--bg`, `--surface` or `--surface-raised`;
- `--on-accent` falls below 4.5:1 on `--accent`;
- a Telegram chrome colour is not a 6-digit hex.

Status is never shown by colour alone. Pills, timeline marks, queue rows and activity
events all carry an icon and a word, for example *Automatic*, *Reminder* or *Failed*.

## Fonts

Fonts are bundled locally from `frontend/src/assets/fonts`. Nothing is fetched from a
font CDN. All of them are variable woff2, latin and latin-ext subsets, with
`font-display: swap`. Each family's OFL-1.1 licence file sits next to its fonts.

| Font | Used by |
| --- | --- |
| Geist, Geist Mono | Obsidian |
| Inter | Glacier, Studio |
| Newsreader | Studio titles and metrics |

Numbers use tabular figures. CJK text and emoji fall back to system fonts.

## Navigation shell

| Width | Navigation |
| --- | --- |
| < 768 px | Bottom tab bar (Telegram-native feel), safe-area aware. |
| 768–1023 px | 72 px icon rail with tooltips. |
| ≥ 1024 px | 248 px sidebar with labels, counts and a Collect button. It collapses to the rail and remembers that per device. |

## Adding a collection

1. Add a family block and two palette blocks to `tokens.css`, copying an existing family
   so no token is missing. Then run `npm test`: the token tests list any gaps and any
   contrast failures.
2. Add the id to `FAMILIES` and `FAMILY_META` in `src/lib/theme.ts`, and to the list in
   `public/theme-boot.js`.
3. Add it to `THEME_FAMILIES` / `THEME_FAMILY_LABELS` in `app/services/settings.py`.
4. Add it to the visual QA matrix (`frontend/e2e/visual.spec.ts`), run it, and look at the
   screenshots:

   ```bash
   E2E_VISUAL=/tmp/shots npx playwright test visual
   ```
