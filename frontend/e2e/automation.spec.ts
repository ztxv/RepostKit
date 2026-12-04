import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

// Publishing automation (V2.4). The dev server runs with --simulate-instagram: an offline
// stand-in account, so nothing is ever sent to Meta. Each test leaves the server as it
// found it (Manual Review, nothing scheduled) because the E2E data is shared.

const shots = process.env.E2E_SCREENSHOTS;
const visible = (page: Page) => page.locator(".screen-slot:not([hidden])");
const tab = (page: Page, name: string) => page.locator(".tab", { hasText: name }).click();

async function open(page: Page, query = "") {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  await page.goto(`./${query}`);
  return errors;
}

async function snap(page: Page, name: string) {
  if (!shots) return;
  mkdirSync(shots, { recursive: true });
  await page.waitForTimeout(350); // let sheet / screen transitions settle
  await page.screenshot({ path: join(shots, `${name}.png`) });
}

async function openAutomation(page: Page) {
  await tab(page, "Settings");
  await visible(page).getByText("Publishing automation").click();
  await expect(visible(page).getByTestId("automation-status")).toBeVisible();
}

test("automation is off by default and enabling it needs explicit confirmation", async ({ page }) => {
  const errors = await open(page, "?theme=light");
  await openAutomation(page);
  await expect(visible(page).getByTestId("mode-manual")).toHaveAttribute("aria-checked", "true");
  await snap(page, "automation-manual-light");

  await visible(page).getByTestId("mode-instant").click();
  const sheet = page.getByTestId("activate-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet).toContainText("simulated_account");
  await expect(sheet).toContainText("after");
  await expect(page.getByTestId("activate-confirm")).toBeDisabled();
  await snap(page, "automation-activate-light");
  await page.getByTestId("activate-ack").check();
  await page.getByTestId("activate-confirm").click();
  await expect(visible(page).getByTestId("mode-instant")).toHaveAttribute("aria-checked", "true");
  await expect(visible(page).getByText("Space out automatic posts")).toBeVisible();
  await snap(page, "automation-instant-light");

  // Global pause / resume, reachable from the Queue too.
  await visible(page).getByTestId("automation-pause-toggle").click();
  await expect(visible(page).getByTestId("automation-status")).toContainText("paused");
  await tab(page, "Queue");
  await expect(visible(page).getByTestId("auto-paused-banner")).toBeVisible();
  await snap(page, "queue-paused-light");
  await visible(page).getByTestId("auto-paused-banner").getByRole("button", { name: "Resume" }).click();
  await expect(visible(page).getByTestId("auto-paused-banner")).toHaveCount(0);

  // Back to Manual Review (nothing pending → no cancel/keep question).
  await openAutomation(page);
  await visible(page).getByTestId("mode-manual").click();
  await expect(visible(page).getByTestId("mode-manual")).toHaveAttribute("aria-checked", "true");
  expect(errors).toEqual([]);
});

test("a queued video can be scheduled for automatic publication and canceled", async ({ page }) => {
  const errors = await open(page, "?theme=dark");
  await tab(page, "Queue");
  const row = visible(page).locator(".qrow").first();
  await row.getByRole("button", { name: /^More for/ }).click();
  await page.getByRole("menuitem", { name: /^Schedule/ }).click();
  // Reminder and automatic publication are clearly different choices.
  await expect(page.getByRole("menuitem", { name: /^(Remind me|Change reminder)/ })).toContainText("nothing is published");
  await snap(page, "schedule-chooser-dark");
  await page.getByRole("menuitem", { name: /Automatically publish/ }).click();
  await page.getByRole("button", { name: "In 3 hours" }).click();
  const confirm = page.getByTestId("auto-confirm");
  await expect(confirm).toBeVisible();
  await expect(confirm).toContainText("Destination");
  await expect(confirm).toContainText("Caption");
  await snap(page, "auto-confirm-dark");
  await page.getByRole("button", { name: "Schedule publication" }).click();
  await expect(row.locator('[data-auto="scheduled"]')).toBeVisible();
  await expect(row.getByTestId("auto-when")).toContainText("in 3 hours");
  await snap(page, "queue-scheduled-dark");

  // Home shows the next automatic publication.
  await tab(page, "Home");
  await expect(visible(page).getByTestId("home-next-auto")).toBeVisible();
  await snap(page, "home-next-auto-dark");

  // The video page shows the schedule; cancel keeps the video in the queue.
  await tab(page, "Queue");
  await row.getByRole("button", { name: /^More for/ }).click();
  await page.getByRole("menuitem", { name: "Cancel automatic publication" }).click();
  await page.getByRole("button", { name: "Cancel publication" }).click();
  await expect(row.locator('[data-auto="scheduled"]')).toHaveCount(0);
  await expect(visible(page).locator(".qrow")).toHaveCount(3);
  expect(errors).toEqual([]);
});

test("automation screens fit a small phone without horizontal scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await open(page, "?theme=dark");
  await openAutomation(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await snap(page, "automation-320-dark");
});
