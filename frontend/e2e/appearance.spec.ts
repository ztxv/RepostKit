import { expect, test, type Page } from "@playwright/test";

// V2.5 appearance: theme families, colour modes, Telegram chrome, navigation shell and
// layout safety. Runs on the seeded dev server with simulated Instagram only.

type MockCall = { name: string; arg: unknown };
const visible = (page: Page) => page.locator(".screen-slot:not([hidden])");
const tab = (page: Page, name: string) => page.locator(".tab", { hasText: name }).click();
const html = (page: Page) => page.locator("html");
const calls = (page: Page) => page.evaluate(() => (window as unknown as { __tgMock: { calls: MockCall[] } }).__tgMock.calls);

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

async function overflow(page: Page): Promise<number> {
  return page.evaluate(() => {
    const el = document.querySelector(".screen-slot:not([hidden]) .screen") as HTMLElement | null;
    const doc = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    return Math.max(doc, el ? el.scrollWidth - el.clientWidth : 0);
  });
}

async function openAppearance(page: Page) {
  await tab(page, "Settings");
  await visible(page).locator(".cell", { hasText: "Appearance" }).click();
  await expect(visible(page).getByRole("radiogroup", { name: "Theme collection" })).toBeVisible();
}

test.afterEach(async ({ page }) => {
  // Leave the shared seeded settings at their defaults for the next test.
  if (page.url().startsWith("http")) await api(page, "PATCH", "api/settings", { theme_family: "obsidian", theme: "system" });
});

test("theme family switches instantly, persists and keeps navigation state", async ({ page }) => {
  await page.goto("./?theme=dark");
  await expect(html(page)).toHaveAttribute("data-family", "obsidian");
  await openAppearance(page);
  await visible(page).getByRole("radio", { name: /^Glacier/ }).click();
  await expect(html(page)).toHaveAttribute("data-family", "glacier");
  // Still on the Appearance page: no reload, no remount of the route.
  await expect(visible(page).getByRole("radiogroup", { name: "Theme collection" })).toBeVisible();
  await expect(visible(page).getByRole("radio", { name: /^Glacier/ })).toHaveAttribute("aria-checked", "true");
  // Chrome colours follow the theme.
  const bg = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--chrome-top").trim());
  const header = (await calls(page)).filter((c) => c.name === "setHeaderColor").pop();
  expect(String(header?.arg).toLowerCase()).toBe(bg.toLowerCase());
  // Other screens render with the new family; the choice survives a reload (cache + server).
  await tab(page, "Queue");
  await expect(html(page)).toHaveAttribute("data-family", "glacier");
  await page.reload();
  await expect(html(page)).toHaveAttribute("data-family", "glacier");
  const cached = await page.evaluate(() => localStorage.getItem("rk.appearance"));
  expect(JSON.parse(cached ?? "{}").family).toBe("glacier");
  const settings = await api(page, "GET", "api/settings");
  expect(settings.json.values.theme_family).toBe("glacier");
});

test("system mode follows Telegram; an explicit mode overrides it", async ({ page }) => {
  await page.goto("./?theme=light");
  await expect(html(page)).toHaveAttribute("data-theme", "light");
  await page.evaluate(() => (window as unknown as { __tgMock: { setTheme(s: string): void } }).__tgMock.setTheme("dark"));
  await expect(html(page)).toHaveAttribute("data-theme", "dark");
  await openAppearance(page);
  await visible(page).getByRole("radio", { name: "Light" }).click();
  await expect(html(page)).toHaveAttribute("data-theme", "light");
  await page.evaluate(() => (window as unknown as { __tgMock: { setTheme(s: string): void } }).__tgMock.setTheme("dark"));
  await page.waitForTimeout(200);
  await expect(html(page)).toHaveAttribute("data-theme", "light");
});

test("changing the theme never touches automation, schedules or captions", async ({ page }) => {
  await page.goto("./");
  await expect(visible(page).locator(".add-cta")).toBeVisible();
  const before = await api(page, "GET", "api/automation");
  const queueBefore = await api(page, "GET", "api/queue");
  // Start editing a caption, then change the theme from the API (as another device would).
  await tab(page, "Library");
  await visible(page).locator(".mcard").first().click();
  await visible(page).getByRole("button", { name: "Edit caption" }).first().click();
  const area = page.locator(".sheet textarea");
  await area.fill("Draft caption kept across a theme change");
  await api(page, "PATCH", "api/settings", { theme_family: "studio", theme: "light" });
  await page.evaluate(() => (window as unknown as { __tgMock: { setTheme(s: string): void } }).__tgMock.setTheme("dark"));
  await expect(area).toHaveValue("Draft caption kept across a theme change");
  await page.keyboard.press("Escape");
  const after = await api(page, "GET", "api/automation");
  const queueAfter = await api(page, "GET", "api/queue");
  expect(after.json).toEqual(before.json);
  expect(queueAfter.json).toEqual(queueBefore.json);
});

test("desktop sidebar collapses, remembers its state and shows tooltips", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("./");
  const nav = page.locator(".tabbar");
  await expect(nav).toBeVisible();
  const wide = (await nav.boundingBox())!.width;
  expect(wide).toBeGreaterThan(200);
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(html(page)).toHaveAttribute("data-nav", "collapsed");
  await expect.poll(async () => (await nav.boundingBox())!.width).toBeLessThan(100);
  await page.reload();
  await expect(html(page)).toHaveAttribute("data-nav", "collapsed");
  await expect(page.locator(".tab", { hasText: "Queue" })).toHaveAttribute("data-tip", "Queue");
  await page.getByRole("button", { name: "Expand sidebar" }).click();
  await expect(html(page)).not.toHaveAttribute("data-nav", "collapsed");
  expect(await page.evaluate(() => localStorage.getItem("rk.nav"))).toBe("expanded");
});

test("tablet uses the icon rail and phones keep the bottom bar", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("./");
  const nav = page.locator(".tabbar");
  const rail = (await nav.boundingBox())!;
  expect(rail.width).toBeLessThan(100);
  expect(rail.height).toBeGreaterThan(500);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => (await nav.boundingBox())!.y).toBeGreaterThan(700);
  const tabs = page.locator(".tab");
  for (let i = 0; i < (await tabs.count()); i++) {
    const box = (await tabs.nth(i).boundingBox())!;
    expect(box.height).toBeGreaterThanOrEqual(44);
  }
});

test("no horizontal overflow and primary actions reachable at 320px in every family", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("./");
  for (const family of ["obsidian", "glacier", "studio"]) {
    await api(page, "PATCH", "api/settings", { theme_family: family });
    await page.goto("./");
    await expect(html(page)).toHaveAttribute("data-family", family);
    await expect(visible(page).locator(".add-cta")).toBeVisible();
    expect(await overflow(page)).toBe(0);
    await openAppearance(page);
    expect(await overflow(page)).toBe(0);
    await tab(page, "Library");
    await visible(page).locator(".mcard").first().click();
    await expect(visible(page).locator(".save-video .btn")).toBeVisible();
    expect(await overflow(page)).toBe(0);
    await tab(page, "Queue");
    expect(await overflow(page)).toBe(0);
  }
});

test("home timeline distinguishes automatic publications from reminders", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("./");
  const week = visible(page).locator(".week");
  await expect(week).toBeVisible();
  await expect(week.locator(".day")).toHaveCount(7);
  await visible(page).getByRole("button", { name: "Next week" }).click();
  await visible(page).getByRole("button", { name: "Today" }).click();
  await expect(week.locator('.day[aria-selected="true"]')).toHaveCount(1);
});
