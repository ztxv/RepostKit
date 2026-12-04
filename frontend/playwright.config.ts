import { defineConfig, devices } from "@playwright/test";
import { existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// End-to-end tests run the real Python backend (`python -m app devserver`) on isolated,
// freshly seeded test data with the mock Telegram bridge. Nothing touches Telegram.
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const venv = join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const python = process.env.PYTHON ?? (existsSync(venv) ? venv : "python");
const port = Number(process.env.E2E_PORT ?? 8091);
const dataDir = join(tmpdir(), `repostkit-e2e-${process.pid}-${Date.now()}`);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 30_000,
  expect: { timeout: 8_000 },
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}/`,
    trace: "off",
    ...devices["iPhone 13"],
    browserName: "chromium",
  },
  webServer: {
    command: `"${python}" -m app devserver --port ${port} --data-dir "${dataDir}" --seed --simulate-instagram`,
    cwd: root,
    url: `http://127.0.0.1:${port}/api/health`,
    timeout: 180_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
