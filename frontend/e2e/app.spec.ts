import { expect, test, type Page } from "@playwright/test";

// The dev server seeds 10 demo videos: 3 pending, 1 approved, 3 queued, 2 published,
// 1 rejected, one failed download and one in-progress download.

type MockCall = { name: string; arg: unknown };

async function open(page: Page, query = "") {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  await page.goto(`./${query}`);
  return errors;
}

const visible = (page: Page) => page.locator(".screen-slot:not([hidden])");
const calls = (page: Page) => page.evaluate(() => (window as unknown as { __tgMock: { calls: MockCall[] } }).__tgMock.calls);
const tgBack = (page: Page) => page.evaluate(() => (window as unknown as { __tgMock: { back(): void } }).__tgMock.back());
const tab = (page: Page, name: string) => page.locator(".tab", { hasText: name }).click();

test("home shows real data and Telegram is initialised once", async ({ page }) => {
  const errors = await open(page);
  await expect(visible(page).locator(".stat", { hasText: "To review" })).toContainText("3");
  await expect(visible(page).locator(".stat", { hasText: "In queue" })).toContainText("3");
  await expect(visible(page).getByText("1 download failed")).toBeVisible();
  const names = (await calls(page)).map((c) => c.name);
  expect(names.filter((n) => n === "ready")).toHaveLength(1);
  expect(names).toContain("expand");
  expect(names).toContain("setHeaderColor");
  expect(errors).toEqual([]);
});

test("refuses to work outside Telegram or with forged launch data", async ({ page }) => {
  await open(page, "?tg=none");
  await expect(page.getByRole("heading", { name: "Open RepostKit in Telegram" })).toBeVisible();
  await open(page, "?tg=bad");
  await expect(page.getByRole("heading", { name: "Couldn't sign you in" })).toBeVisible();
  await expect(page.locator(".tabbar")).toHaveCount(0);
});

test("navigation, detail screen and the Telegram back button", async ({ page }) => {
  await open(page);
  await tab(page, "Library");
  await expect(visible(page).locator(".mcard")).toHaveCount(9);
  await visible(page).locator(".chip", { hasText: "To review" }).click();
  await expect(visible(page).locator(".mcard")).toHaveCount(3);
  await visible(page).locator(".mcard").first().click();
  await expect(visible(page).getByRole("heading", { name: /^@/ })).toBeVisible();
  await expect(visible(page).getByText("Pending review")).toBeVisible();
  expect((await calls(page)).some((c) => c.name === "BackButton.show")).toBeTruthy();
  await tgBack(page);
  await expect(visible(page).getByRole("heading", { name: "Library" })).toBeVisible();
  // Back from a root tab goes Home, then the native back button hides.
  await tgBack(page);
  await expect(visible(page).locator(".add-cta")).toBeVisible();
  const last = (await calls(page)).filter((c) => c.name.startsWith("BackButton")).pop();
  expect(last?.name).toBe("BackButton.hide");
});

test("approving a video updates every view", async ({ page }) => {
  await open(page);
  await tab(page, "Library");
  await visible(page).locator(".chip", { hasText: "To review" }).click();
  const first = visible(page).locator(".mcard").first();
  const label = await first.getAttribute("aria-label");
  await first.click();
  await visible(page).getByRole("button", { name: "Approve" }).click();
  await expect(page.locator(".toast", { hasText: "Approved" })).toBeVisible();
  await expect(visible(page).locator(".pill", { hasText: "Approved" }).first()).toBeVisible();
  await tgBack(page);
  await expect(visible(page).locator(".mcard")).toHaveCount(2);
  expect(label).toBeTruthy();
  await tab(page, "Home");
  await expect(visible(page).locator(".stat", { hasText: "Approved" })).toContainText("2");
});

test("queue can be reordered", async ({ page }) => {
  await open(page);
  await tab(page, "Queue");
  const rows = visible(page).locator(".qrow");
  await expect(rows).toHaveCount(3);
  const before = await rows.locator(".strong").allTextContents();
  await rows.nth(0).getByRole("button", { name: /^More for/ }).click();
  await page.getByRole("menuitem", { name: "Move down" }).click();
  await expect.poll(async () => rows.locator(".strong").allTextContents()).toEqual([before[1], before[0], before[2]]);
  // Persisted on the server: still in the new order after a reload.
  await page.reload();
  await tab(page, "Queue");
  await expect.poll(async () => visible(page).locator(".qrow .strong").allTextContents()).toEqual([before[1], before[0], before[2]]);
});

test("adding a link detects the platform and duplicates", async ({ page }) => {
  await open(page);
  await visible(page).locator(".add-cta").click();
  const field = page.locator("#add-text");
  await field.fill("not a link");
  await expect(page.getByText("No supported link found yet.")).toBeVisible();
  await field.fill("https://www.tiktok.com/@studio.nova/video/7400000000000000000");
  await expect(page.locator(".detect", { hasText: "TikTok" })).toBeVisible();
  await expect(page.getByText(/Already in your library/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".sheet")).toHaveCount(0);
});

test("theme follows Telegram and the setting persists", async ({ page }) => {
  await open(page, "?theme=light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.evaluate(() => (window as unknown as { __tgMock: { setTheme(s: string): void } }).__tgMock.setTheme("dark"));
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  // An explicit choice overrides Telegram's scheme and survives a reload
  // (the mock Telegram client starts light again after reloading).
  await tab(page, "Settings");
  await visible(page).getByRole("radio", { name: "Dark" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await tab(page, "Settings");
  await visible(page).getByRole("radio", { name: "Follow Telegram" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("interface mode can be switched from the app", async ({ page }) => {
  await open(page);
  await tab(page, "Settings");
  const cell = visible(page).locator(".cell", { hasText: "Interface" });
  await expect(cell).toContainText("Classic Telegram");
  await cell.click();
  await page.getByRole("radio", { name: /^Mini App/ }).click();
  await expect(cell).toContainText("Mini App");
  await page.reload();
  await tab(page, "Settings");
  await expect(visible(page).locator(".cell", { hasText: "Interface" })).toContainText("Mini App");
  await visible(page).locator(".cell", { hasText: "Interface" }).click();
  await page.getByRole("radio", { name: /^Classic Telegram/ }).click();
  await expect(visible(page).locator(".cell", { hasText: "Interface" })).toContainText("Classic Telegram");
});

test("failed downloads can be inspected", async ({ page }) => {
  await open(page);
  await tab(page, "Activity");
  await expect(visible(page).getByText("Needs attention")).toBeVisible();
  await visible(page).locator(".job", { hasText: "Instagram" }).click();
  await expect(page.locator(".sheet").getByText("The platform requires a login")).toBeVisible();
  await expect(page.locator(".sheet").getByRole("button", { name: "Retry" })).toBeVisible();
  await page.locator(".sheet summary").click();
  await expect(page.locator(".sheet .code")).toContainText("login required");
});

test("search shows an empty state", async ({ page }) => {
  await open(page);
  await tab(page, "Library");
  await visible(page).getByRole("button", { name: "Search" }).click();
  await visible(page).getByRole("searchbox").fill("zzzz-nothing");
  await expect(visible(page).getByText("No matches")).toBeVisible();
});

for (const width of [320, 375, 390, 430, 768, 1280]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await open(page);
    for (const name of ["Home", "Library", "Queue", "Activity", "Settings"]) {
      await tab(page, name);
      await page.waitForTimeout(250);
      const overflow = await page.evaluate(() => {
        const el = document.querySelector(".screen-slot:not([hidden]) .screen") as HTMLElement;
        return el.scrollWidth - el.clientWidth;
      });
      expect(overflow, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    }
  });
}
