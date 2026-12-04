// Regression tests for timestamp display (V2.3). Run with: npm test
// Uses Node's built-in test runner and type stripping, so no extra dependencies are needed.
import assert from "node:assert/strict";
import { afterEach, describe, test } from "node:test";
import {
  dateShort,
  dateTime,
  dayKey,
  dayLabel,
  previewNote,
  relative,
  setTimezone,
  timeOnly,
  toLocalInput,
  zoneOffset,
} from "../src/lib/format.ts";

const NY = "America/New_York";

afterEach(() => setTimezone(undefined));

describe("local timezone display", () => {
  test("a 9:38 PM Eastern publication is not shown as 2:38 AM the next day", () => {
    // Stored and sent by the API in UTC: 2026-12-04 02:38 UTC = Thu 3 Dec, 9:38 PM EST.
    const iso = "2026-12-04T02:38:00+00:00";
    setTimezone(NY);
    assert.match(dateTime(iso), /^Thu, Dec 3, 09:38\sPM$/);
    assert.match(timeOnly(iso), /^09:38\sPM$/);
    assert.equal(dateShort(iso), "Dec 3");
    assert.equal(dayKey(iso), "2026-12-03");
  });

  test("UTC display is still available when UTC is the configured zone", () => {
    setTimezone("UTC");
    assert.match(dateTime("2026-12-04T02:38:00Z"), /^Fri, Dec 4, 02:38\sAM$/);
  });

  test("naive and offset ISO strings denote the same instant (no double conversion)", () => {
    setTimezone(NY);
    assert.equal(dateTime("2026-12-04T02:38:00Z"), dateTime("2026-12-04T02:38:00+00:00"));
    assert.equal(dateTime("2026-12-03T21:38:00-05:00"), dateTime("2026-12-04T02:38:00Z"));
  });

  test("an invalid zone falls back safely instead of throwing", () => {
    setTimezone("Not/AZone");
    assert.notEqual(dateTime("2026-12-04T02:38:00Z"), "");
  });
});

describe("daylight saving time", () => {
  test("EST in winter, EDT in summer, from the same zone name", () => {
    setTimezone(NY);
    // 17:00 UTC is 12:00 PM EST (UTC-5) in January and 1:00 PM EDT (UTC-4) in July.
    assert.match(timeOnly("2026-01-15T17:00:00Z"), /^12:00\sPM$/);
    assert.match(timeOnly("2026-07-15T17:00:00Z"), /^01:00\sPM$/);
    assert.equal(zoneOffset(NY, new Date("2026-01-15T17:00:00Z")), "GMT-5");
    assert.equal(zoneOffset(NY, new Date("2026-07-15T17:00:00Z")), "GMT-4");
  });

  test("spring-forward and fall-back transitions", () => {
    setTimezone(NY);
    // 2026-03-08: 2:00 AM EST jumps to 3:00 AM EDT (07:00 UTC).
    assert.match(timeOnly("2026-03-08T06:59:00Z"), /^01:59\sAM$/);
    assert.match(timeOnly("2026-03-08T07:00:00Z"), /^03:00\sAM$/);
    // 2026-11-01: 2:00 AM EDT falls back to 1:00 AM EST (06:00 UTC).
    assert.match(timeOnly("2026-11-01T05:59:00Z"), /^01:59\sAM$/);
    assert.match(timeOnly("2026-11-01T06:00:00Z"), /^01:00\sAM$/);
  });
});

describe("midnight date boundaries", () => {
  test("late evening local time stays on the local calendar day", () => {
    setTimezone(NY);
    // 23:59 EST on Dec 3 is 04:59 UTC on Dec 4.
    assert.equal(dayKey("2026-12-04T04:59:00Z"), "2026-12-03");
    // One minute later it is Dec 4 locally.
    assert.equal(dayKey("2026-12-04T05:00:00Z"), "2026-12-04");
  });

  test("Today / Tomorrow labels use the configured zone's calendar", (t) => {
    setTimezone(NY);
    // Pretend it is 11:30 PM EST on Dec 3 (04:30 UTC on Dec 4).
    t.mock.timers.enable({ apis: ["Date"], now: new Date("2026-12-04T04:30:00Z") });
    assert.equal(dayLabel("2026-12-04T04:45:00Z"), "Today"); // 11:45 PM Dec 3
    assert.equal(dayLabel("2026-12-04T05:15:00Z"), "Tomorrow"); // 12:15 AM Dec 4
  });

  test("the reminder picker is prefilled in the configured zone, not the device's", () => {
    setTimezone(NY);
    assert.equal(toLocalInput(new Date("2026-12-04T04:59:00Z")), "2026-12-03T23:59");
    assert.equal(toLocalInput(new Date("2026-07-01T04:00:00Z")), "2026-07-01T00:00");
    setTimezone("Asia/Kolkata");
    assert.equal(toLocalInput(new Date("2026-12-04T04:59:00Z")), "2026-12-04T10:29");
  });
});

describe("relative countdowns", () => {
  test("are computed from instants, independent of the display zone", () => {
    const now = Date.parse("2026-12-04T02:00:00Z");
    const due = "2026-12-04T02:56:00Z";
    setTimezone("UTC");
    const inUtc = relative(due, now);
    setTimezone(NY);
    assert.equal(relative(due, now), inUtc);
    assert.equal(inUtc, "in 56 minutes");
    assert.equal(relative("2026-12-04T01:00:00Z", now), "1 hour ago");
  });
});

describe("preview labelling", () => {
  test("a preview larger than the original is not called lighter", () => {
    const note = previewNote(1_415_288, 291_509, "hevc");
    assert.doesNotMatch(note, /lighter|smaller/i);
    assert.match(note, /H\.264 copy \(1\.3 MB\) made for compatibility: HEVC doesn't play on every device/);
    assert.match(note, /original \(285 KB\) is kept/);
  });

  test("a preview made because the original is too large is called smaller", () => {
    assert.match(previewNote(40_000_000, 90_000_000, "h264"), /^Playing a smaller preview \(38\.1 MB\)/);
  });

  test("unknown sizes or codecs still read sensibly", () => {
    assert.match(previewNote(null, null, null), /^Playing an H\.264 copy made for compatibility\. /);
  });
});
