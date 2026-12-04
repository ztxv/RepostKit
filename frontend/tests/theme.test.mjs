// Appearance helpers and the weekly timeline (V2.5). Run with: npm test
import assert from "node:assert/strict";
import { afterEach, describe, test } from "node:test";
import { addDays, countdown, setTimezone, todayKey, weekKeys } from "../src/lib/format.ts";
import { CACHE_KEY, hexColor, isFamily, readCache, resolveScheme, writeCache } from "../src/lib/theme.ts";
import { buildTimeline, dayCounts } from "../src/lib/timeline.ts";

afterEach(() => setTimezone(undefined));

const memory = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
};

describe("appearance", () => {
  test("system mode follows Telegram first, then the device", () => {
    assert.equal(resolveScheme("system", "light", "dark"), "light");
    assert.equal(resolveScheme("system", null, "dark"), "dark");
    assert.equal(resolveScheme("dark", "light", "light"), "dark");
    assert.equal(resolveScheme("light", "dark", "dark"), "light");
  });

  test("the cache round-trips and rejects junk", () => {
    const s = memory();
    assert.deepEqual(readCache(s), { family: "obsidian", mode: "system" });
    writeCache({ family: "studio", mode: "dark" }, s);
    assert.deepEqual(readCache(s), { family: "studio", mode: "dark" });
    s.setItem(CACHE_KEY, "{not json");
    assert.deepEqual(readCache(s), { family: "obsidian", mode: "system" });
    s.setItem(CACHE_KEY, JSON.stringify({ family: "neon", mode: "sepia" }));
    assert.deepEqual(readCache(s), { family: "obsidian", mode: "system" });
    assert.deepEqual(readCache(null), { family: "obsidian", mode: "system" });
    const throwing = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
    assert.deepEqual(readCache(throwing), { family: "obsidian", mode: "system" });
    assert.doesNotThrow(() => writeCache({ family: "glacier", mode: "light" }, throwing));
  });

  test("family guard and chrome colour normalisation", () => {
    assert.ok(isFamily("glacier"));
    assert.ok(!isFamily("Glacier"));
    assert.equal(hexColor(" #ABCDEF "), "#abcdef");
    assert.equal(hexColor("#abc"), null);
    assert.equal(hexColor("rgb(0,0,0)"), null);
    assert.equal(hexColor(undefined), null);
  });
});

describe("dates for the dashboard", () => {
  const now = Date.parse("2026-03-10T12:00:00Z");
  test("countdown", () => {
    assert.equal(countdown("2026-03-10T12:00:30Z", now), "now");
    assert.equal(countdown("2026-03-10T12:12:00Z", now), "12m");
    assert.equal(countdown("2026-03-10T14:14:00Z", now), "2h 14m");
    assert.equal(countdown("2026-03-10T15:00:00Z", now), "3h");
    assert.equal(countdown("2026-03-14T16:00:00Z", now), "4d 4h");
    assert.equal(countdown("2026-03-10T10:00:00Z", now), "");
    assert.equal(countdown(null, now), "");
  });

  test("weeks start on Monday and cross months/years", () => {
    assert.deepEqual(weekKeys("2026-12-04"), ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]);
    assert.equal(weekKeys("2026-12-06")[0], "2026-11-30"); // Sunday belongs to the week before
    assert.equal(weekKeys("2026-12-30", 1)[0], "2027-01-04");
    assert.equal(addDays("2028-02-28", 1), "2028-02-29");
    assert.equal(addDays("2026-03-01", -1), "2026-02-28");
  });

  test("today follows the owner's timezone, not UTC", () => {
    setTimezone("America/New_York");
    // 02:30 UTC on the 5th is still the evening of the 4th in New York.
    assert.equal(todayKey(Date.parse("2026-12-05T02:30:00Z")), "2026-12-04");
  });
});

describe("weekly timeline", () => {
  const item = (id, extra = {}) => ({ id, scheduled_at: null, auto: null, ...extra });
  test("groups by local day and keeps automatic and reminder entries distinct", () => {
    setTimezone("America/New_York");
    const queue = [
      item(1, { scheduled_at: "2026-03-09T03:30:00Z" }), // Sunday 8 March, 23:30 in New York
      item(2, { auto: { id: 7, is_open: true, scheduled_at: "2026-03-09T15:00:00Z", display: "scheduled", display_label: "Scheduled" } }),
      item(3, { auto: { id: 8, is_open: false, scheduled_at: "2026-03-09T16:00:00Z", display: "published", display_label: "Published" } }),
    ];
    const published = [
      { id: 9, published_at: "2026-03-09T12:00:00Z" },
      { id: 9, published_at: "2026-03-09T12:00:00Z" },
    ];
    const days = buildTimeline(queue, published);
    assert.deepEqual([...days.keys()], ["2026-03-08", "2026-03-09"]);
    assert.deepEqual(days.get("2026-03-08").map((e) => e.kind), ["reminder"]);
    assert.deepEqual(days.get("2026-03-09").map((e) => e.kind), ["published", "auto"]);
    assert.deepEqual(dayCounts(days.get("2026-03-09")), { auto: 1, reminder: 0, published: 1 });
    assert.deepEqual(dayCounts(undefined), { auto: 0, reminder: 0, published: 0 });
  });
});
