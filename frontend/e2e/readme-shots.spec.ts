import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// README / docs screenshots. Opt-in:
//   E2E_README_SHOTS=1 npx playwright test readme-shots
// Everything is captured from the dev server's seeded demo data and simulated Instagram
// account (generated test-pattern videos, made-up creators). It never uses real media
// or credentials. The output goes to docs/assets/screenshots and docs/assets/branding.

test.skip(!process.env.E2E_README_SHOTS, "set E2E_README_SHOTS=1 to regenerate the README screenshots");

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SHOTS = join(root, "docs", "assets", "screenshots");
const BRANDING = join(root, "docs", "assets", "branding");
const RAW = join(tmpdir(), "repostkit-readme-raw");

type Family = "obsidian" | "glacier" | "studio";
type Scheme = "dark" | "light";

const visible = (page: Page) => page.locator(".screen-slot:not([hidden])");
const tab = (page: Page, name: string) => page.locator(".tab", { hasText: name }).click();

async function api(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const token = sessionStorage.getItem("rk.session");
      const res = await fetch(path, {
        method,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      return { status: res.status, json: await res.json().catch(() => null) };
    },
    { method, path, body },
  );
}

async function settle(page: Page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    const imgs = Array.from(document.querySelectorAll<HTMLImageElement>(".screen-slot:not([hidden]) img"));
    await Promise.all(imgs.map((i) => (i.complete ? null : new Promise((r) => i.addEventListener("load", r, { once: true })))));
  });
  await page.waitForTimeout(450);
}

async function look(page: Page, family: Family, theme: Scheme) {
  expect((await api(page, "PATCH", "api/settings", { theme_family: family, theme })).status).toBe(200);
  await page.goto(`./?theme=${theme}`);
  await expect(page.locator("html")).toHaveAttribute("data-family", family);
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  await expect(visible(page).locator(".add-cta")).toBeVisible();
}

async function phone(browser: Browser) {
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    baseURL: test.info().project.use.baseURL,
  });
  const page = await ctx.newPage();
  await page.goto("./");
  await expect(visible(page).locator(".add-cta")).toBeVisible();
  return page;
}

const dataUrl = (file: string) => `data:image/png;base64,${readFileSync(file).toString("base64")}`;
const raw = (name: string) => join(RAW, `${name}.png`);

// Composite pages (hero, theme overview, social preview) are plain HTML rendered by Chromium.
const FRAME_CSS = `
  * { box-sizing: border-box; margin: 0; }
  body { font-family: Inter, "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; }
  html, body { overflow: hidden; }
  body { position: relative; }
  .phone { position: absolute; flex: none; border-radius: 38px; padding: 7px; background: #1d1b24; box-shadow: 0 0 0 1px rgba(255,255,255,.09), 0 24px 60px rgba(0,0,0,.55); }
  .phone img { display: block; width: 100%; border-radius: 31px; }
`;

async function composite(browser: Browser, html: string, size: { width: number; height: number }, out: string, dpr = 2) {
  const ctx = await browser.newContext({ viewport: size, deviceScaleFactor: dpr, isMobile: false, hasTouch: false });
  const page = await ctx.newPage();
  await page.setContent(`<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body>${html}</body></html>`);
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(Array.from(document.images).map((i) => (i.complete ? null : new Promise((r) => (i.onload = r)))));
  });
  await page.screenshot({ path: out });
  await ctx.close();
}

test("README screenshots", async ({ browser }) => {
  test.setTimeout(5 * 60_000);
  mkdirSync(RAW, { recursive: true });
  const page = await phone(browser);

  // One automatic publication on the simulated account, so Queue/Home show both kinds.
  const items = (await api(page, "GET", "api/queue")).json.items as { id: number }[];
  expect((await api(page, "POST", `api/media/${items[2].id}/auto-schedule`, { delay_minutes: 300 })).status).toBe(201);

  // Home in all six appearances (theme overview + hero).
  for (const family of ["obsidian", "glacier", "studio"] as Family[]) {
    for (const theme of ["dark", "light"] as Scheme[]) {
      await look(page, family, theme);
      await settle(page);
      await page.screenshot({ path: raw(`home-${family}-${theme}`) });
    }
  }

  // Library (Glacier Light).
  await look(page, "glacier", "light");
  await tab(page, "Library");
  await expect(visible(page).locator(".mcard").first()).toBeVisible();
  await settle(page);
  await page.screenshot({ path: raw("library-glacier-light") });

  // Video screen and Save Video (Studio Dark for the hero, Obsidian Dark for the docs).
  for (const [family, theme, tag] of [
    ["studio", "dark", "studio-dark"],
    ["obsidian", "dark", "docs"],
  ] as const) {
    await look(page, family, theme);
    await tab(page, "Library");
    await visible(page).locator(".mcard").first().click();
    const save = visible(page).locator(".save-video .btn");
    await expect(save).toHaveText(/Save Video|Sent to Telegram/);
    await settle(page);
    if (tag === "docs") {
      await page.screenshot({ path: join(SHOTS, "save-video.png") });
      await save.click();
      await expect(save).toHaveText("Sending video…");
      await page.waitForTimeout(150);
      await page.screenshot({ path: join(SHOTS, "save-video-sending.png") });
      await expect(save).toHaveText("Sent to Telegram", { timeout: 10_000 });
      await settle(page);
      await page.screenshot({ path: join(SHOTS, "save-video-sent.png") });
    } else {
      await save.click();
      await expect(save).toHaveText("Sent to Telegram", { timeout: 10_000 });
      await settle(page);
      await page.screenshot({ path: raw("sent-studio-dark") });
    }
  }

  // The four-phone row in "The Mini App".
  await look(page, "obsidian", "light");
  await visible(page).locator(".add-cta").click();
  await page
    .locator("#add-text")
    .fill(
      "Look at these 👇\nhttps://www.tiktok.com/@city.lights/video/7411111111111111111\nhttps://x.com/someone/status/1811111111111111111\nhttps://www.threads.net/@someone/post/C9abcdefghi",
    );
  await expect(page.locator(".detect", { hasText: "TikTok" })).toBeVisible();
  await settle(page);
  await page.screenshot({ path: join(SHOTS, "add-video.png") });
  await page.keyboard.press("Escape");

  await look(page, "glacier", "dark");
  await tab(page, "Queue");
  await visible(page).getByRole("radio", { name: /^Schedule/ }).click();
  await settle(page);
  await page.screenshot({ path: join(SHOTS, "queue.png") });

  await look(page, "studio", "light");
  await tab(page, "Settings");
  await visible(page).locator(".cell", { hasText: "Appearance" }).click();
  await expect(visible(page).getByRole("radiogroup", { name: "Theme collection" })).toBeVisible();
  await settle(page);
  await page.screenshot({ path: join(SHOTS, "appearance.png") });

  await look(page, "obsidian", "dark");
  await tab(page, "Activity");
  await settle(page);
  await page.screenshot({ path: join(SHOTS, "activity.png") });

  // Desktop dashboard with the sidebar (Glacier Light).
  const desk = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    isMobile: false,
    hasTouch: false,
    baseURL: test.info().project.use.baseURL,
  });
  const dp = await desk.newPage();
  await dp.goto("./?theme=light");
  await expect(visible(dp).locator(".add-cta")).toBeVisible();
  await look(dp, "glacier", "light");
  await settle(dp);
  await dp.screenshot({ path: join(SHOTS, "desktop-home.png") });
  await desk.close();

  // Leave the dev data as found.
  await api(page, "PATCH", "api/settings", { theme_family: "obsidian", theme: "system" });

  // ---- composites -------------------------------------------------------------------
  const bg = `radial-gradient(1200px 600px at 50% -10%, rgba(117,82,224,.35), transparent 60%),
    radial-gradient(900px 500px at 100% 110%, rgba(93,95,201,.22), transparent 60%), #0c0b12`;

  await composite(
    browser,
    `<style>${FRAME_CSS}
      body { width: 820px; height: 460px; background: ${bg}; }
      .a { left: 106px; top: 52px; width: 172px; }
      .b { left: 312px; top: 26px; width: 196px; }
      .c { left: 542px; top: 52px; width: 172px; }
    </style>
    <div class="phone a"><img src="${dataUrl(raw("home-obsidian-dark"))}"></div>
    <div class="phone b"><img src="${dataUrl(raw("library-glacier-light"))}"></div>
    <div class="phone c"><img src="${dataUrl(raw("sent-studio-dark"))}"></div>`,
    { width: 820, height: 460 },
    join(SHOTS, "hero.png"),
  );

  const pair = (family: Family, name: string, tagline: string) => `
    <figure class="${family}">
      <div class="pair">
        <div class="phone back"><img src="${dataUrl(raw(`home-${family}-light`))}"></div>
        <div class="phone front"><img src="${dataUrl(raw(`home-${family}-dark`))}"></div>
      </div>
      <figcaption><b>${name}</b><span>${tagline}</span></figcaption>
    </figure>`;
  await composite(
    browser,
    `<style>${FRAME_CSS}
      body { width: 820px; height: 440px; background: ${bg}; }
      figure { position: absolute; top: 24px; width: 250px; }
      figure.obsidian { left: 15px; } figure.glacier { left: 285px; } figure.studio { left: 555px; }
      .pair { position: relative; height: 326px; }
      .pair .phone { width: 148px; top: 0; }
      .pair .back { left: 8px; } .pair .front { left: 94px; top: 22px; }
      figcaption { margin-top: 26px; text-align: center; color: #f4f4f5; }
      figcaption b { display: block; font-size: 17px; font-weight: 600; letter-spacing: -.01em; }
      figcaption span { display: block; margin-top: 3px; font-size: 12px; color: #a1a1aa; }
    </style>
    ${pair("obsidian", "Obsidian", "Industrial minimalism · default")}
    ${pair("glacier", "Glacier", "Soft futurism")}
    ${pair("studio", "Studio", "Editorial minimalism")}`,
    { width: 820, height: 440 },
    join(SHOTS, "themes.png"),
  );

  const logo = readFileSync(join(BRANDING, "logo.svg"), "utf8");
  await composite(
    browser,
    `<style>${FRAME_CSS}
      body { width: 1280px; height: 640px; overflow: hidden; background: ${bg}; position: relative; color: #f4f4f5; }
      .text { position: absolute; left: 72px; top: 132px; width: 560px; }
      .logo svg { width: 88px; height: 88px; display: block; }
      h1 { margin-top: 30px; font-size: 76px; font-weight: 700; letter-spacing: -.035em; line-height: 1; }
      .tag { margin-top: 22px; font-size: 30px; font-weight: 600; color: #c4b5fd; letter-spacing: -.01em; }
      p { margin-top: 18px; font-size: 22px; line-height: 1.45; color: #a1a1aa; }
      .phone { width: 250px; }
      .p1 { left: 690px; top: 140px; } .p2 { left: 960px; top: 96px; }
    </style>
    <div class="text">
      <div class="logo">${logo}</div>
      <h1>RepostKit</h1>
      <div class="tag">Discover. Collect. Approve. Publish.</div>
      <p>A self-hosted Telegram bot and Mini App for collecting short videos from TikTok, Instagram and X.</p>
    </div>
    <div class="phone p1"><img src="${dataUrl(raw("home-obsidian-dark"))}"></div>
    <div class="phone p2"><img src="${dataUrl(raw("home-glacier-light"))}"></div>`,
    { width: 1280, height: 640 },
    join(BRANDING, "social-preview.png"),
    1,
  );
});
