import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

// Visual QA matrix (V2.5). Opt-in: E2E_VISUAL=<output dir> npx playwright test visual
// Captures every appearance at representative phone/tablet/desktop sizes on the seeded,
// simulated data (no real media, no real Instagram) and fails on horizontal overflow.

const out = process.env.E2E_VISUAL;
test.skip(!out, "set E2E_VISUAL=<dir> to capture the visual QA matrix");

const FAMILIES = ["obsidian", "glacier", "studio"] as const;
const SCHEMES = ["dark", "light"] as const;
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

async function overflow(page: Page): Promise<number> {
  return page.evaluate(() => {
    const el = document.querySelector(".screen-slot:not([hidden]) .screen") as HTMLElement | null;
    const doc = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    return Math.max(doc, el ? el.scrollWidth - el.clientWidth : 0);
  });
}

test("visual QA matrix", async ({ page }) => {
  test.setTimeout(15 * 60_000);
  const problems: string[] = [];
  const shot = async (name: string) => {
    await page.waitForTimeout(260);
    const o = await overflow(page);
    if (o > 0) problems.push(`${name}: ${o}px horizontal overflow`);
    await page.screenshot({ path: join(out!, `${name}.png`) });
  };
  mkdirSync(out!, { recursive: true });
  await page.goto("./");
  await expect(visible(page).locator(".add-cta")).toBeVisible();

  // One automatic publication (simulated account) so the timeline/queue show both kinds.
  const queue = await api(page, "GET", "api/queue");
  const items = (queue.json as { items: { id: number }[] }).items;
  const auto = await api(page, "POST", `api/media/${items[2].id}/auto-schedule`, { delay_minutes: 300 });
  expect(auto.status).toBe(201);

  for (const family of FAMILIES) {
    for (const theme of SCHEMES) {
      const tag = `${family}-${theme}`;
      expect((await api(page, "PATCH", "api/settings", { theme_family: family, theme })).status).toBe(200);
      // Full screen set: phone and desktop.
      for (const [w, h] of [
        [390, 844],
        [1440, 900],
      ] as const) {
        await page.setViewportSize({ width: w, height: h });
        await page.goto("./");
        await expect(page.locator("html")).toHaveAttribute("data-family", family);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        const p = `${tag}-${w}`;
        await shot(`${p}-1-home`);
        await tab(page, "Library");
        await expect(visible(page).locator(".mcard").first()).toBeVisible();
        await shot(`${p}-2-library`);
        await visible(page).locator(".mcard").first().click();
        await expect(visible(page).locator(".save-video .btn")).toBeVisible();
        await shot(`${p}-3-detail`);
        await tab(page, "Queue");
        await shot(`${p}-4-queue`);
        await visible(page).getByRole("radio", { name: /^Schedule/ }).click();
        await shot(`${p}-5-schedule`);
        await tab(page, "Activity");
        await shot(`${p}-6-activity`);
        await visible(page).getByRole("radio", { name: "History" }).click();
        await shot(`${p}-7-history`);
        await tab(page, "Settings");
        await shot(`${p}-8-settings`);
        await visible(page).locator(".cell", { hasText: "Appearance" }).click();
        await expect(visible(page).getByRole("radiogroup", { name: "Theme collection" })).toBeVisible();
        await shot(`${p}-9-appearance`);
        await tab(page, "Settings");
        await tab(page, "Settings");
        await visible(page).getByText("Publishing automation").click();
        await expect(visible(page).getByTestId("automation-status")).toBeVisible();
        await shot(`${p}-10-automation`);
        if (w === 1440) {
          await tab(page, "Home");
          await page.getByRole("button", { name: "Collapse sidebar" }).click();
          await shot(`${p}-11-home-collapsed`);
          await page.getByRole("button", { name: "Expand sidebar" }).click();
        }
      }
      // Home + Queue at the remaining sizes of the matrix.
      for (const [w, h] of [
        [320, 568],
        [375, 667],
        [430, 932],
        [768, 1024],
        [1024, 768],
        [1920, 1080],
      ] as const) {
        await page.setViewportSize({ width: w, height: h });
        await page.goto("./");
        await expect(visible(page).locator(".add-cta")).toBeVisible();
        await shot(`${tag}-${w}-1-home`);
        await tab(page, "Queue");
        await shot(`${tag}-${w}-4-queue`);
      }
    }
  }

  // States: caption editor and an error sheet (failed download) at phone size.
  await api(page, "PATCH", "api/settings", { theme_family: "obsidian", theme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("./");
  await tab(page, "Activity");
  await visible(page).locator(".job", { hasText: "Instagram" }).first().click();
  await expect(page.locator(".sheet")).toBeVisible();
  await shot("state-failed-job-sheet");
  await page.keyboard.press("Escape");
  await tab(page, "Library");
  await visible(page).locator(".mcard").first().click();
  await visible(page).getByRole("button", { name: "Edit caption" }).first().click();
  await expect(page.locator(".sheet textarea")).toBeVisible();
  await shot("state-caption-editor");

  // Leave the shared data as found.
  await api(page, "PATCH", "api/settings", { theme_family: "obsidian", theme: "system" });
  expect(problems).toEqual([]);
});
