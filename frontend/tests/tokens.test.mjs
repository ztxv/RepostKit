// Design-token integrity (V2.5). Run with: npm test
// Every appearance must define the same semantic tokens, and text/status colours must
// meet WCAG AA (4.5:1) against the backgrounds they are used on.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

function block(selector) {
  const start = css.indexOf(`${selector} {`);
  assert.ok(start >= 0, `missing block ${selector}`);
  const end = css.indexOf("\n}", start);
  const vars = {};
  for (const m of css.slice(start, end).matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) vars[m[1]] = m[2].trim();
  return vars;
}

const FAMILIES = ["obsidian", "glacier", "studio"];
const SCHEMES = ["light", "dark"];
const palettes = Object.fromEntries(
  FAMILIES.flatMap((f) => SCHEMES.map((s) => [`${f}-${s}`, block(`[data-family="${f}"][data-theme="${s}"]`)])),
);
const families = Object.fromEntries(FAMILIES.map((f) => [f, block(`[data-family="${f}"]`)]));

function lum(hex) {
  const n = hex.replace("#", "");
  const c = [0, 2, 4]
    .map((i) => parseInt(n.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contrast(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
// Material tokens a palette may refine for its scheme (e.g. softer shadows in light mode).
const OVERRIDABLE = new Set(["--panel-shadow", "--panel-highlight"]);
const own = (vars) => Object.keys(vars).filter((k) => !OVERRIDABLE.has(k)).sort();
const isHex = (v) => /^#[0-9a-f]{6}$/i.test(v ?? "");

describe("design tokens", () => {
  test("all six palettes define the same tokens", () => {
    const reference = own(palettes["obsidian-dark"]);
    assert.ok(reference.length > 40);
    for (const [name, vars] of Object.entries(palettes)) assert.deepEqual(own(vars), reference, name);
  });

  test("all three families define the same material and type tokens", () => {
    const reference = own(families.obsidian);
    for (const [name, vars] of Object.entries(families)) {
      assert.deepEqual(own(vars), reference, name);
      for (const t of OVERRIDABLE) assert.ok(t in vars, `${name} must default ${t}`);
    }
  });

  test("each palette declares its colour-scheme and 6-digit Telegram chrome colours", () => {
    for (const [name, vars] of Object.entries(palettes)) {
      assert.ok(isHex(vars["--chrome-top"]), `${name} --chrome-top`);
      assert.ok(isHex(vars["--chrome-bottom"]), `${name} --chrome-bottom`);
      const scheme = name.split("-")[1];
      const start = css.indexOf(`[data-family="${name.split("-")[0]}"][data-theme="${scheme}"] {`);
      assert.match(css.slice(start, css.indexOf("\n}", start)), new RegExp(`color-scheme:\\s*${scheme}`), name);
    }
  });

  test("text and status colours meet WCAG AA on bg, surface and raised surfaces", () => {
    const fg = ["--text", "--text-2", "--text-3", "--accent-text", "--success", "--warn", "--error", "--info"];
    const bgs = ["--bg", "--surface", "--surface-raised"];
    for (const [name, vars] of Object.entries(palettes)) {
      for (const f of fg) {
        for (const b of bgs) {
          if (!isHex(vars[f]) || !isHex(vars[b])) continue;
          const r = contrast(vars[f], vars[b]);
          assert.ok(r >= 4.5, `${name}: ${f} on ${b} is ${r.toFixed(2)}:1`);
        }
      }
      assert.ok(contrast(vars["--on-accent"], vars["--accent"]) >= 4.5, `${name}: on-accent`);
    }
  });

  test("the hex tokens checked for contrast are actually hex colours", () => {
    for (const [name, vars] of Object.entries(palettes))
      for (const t of ["--bg", "--surface", "--text", "--text-2", "--text-3", "--accent", "--on-accent"])
        assert.ok(isHex(vars[t]), `${name} ${t} = ${vars[t]}`);
  });
});
