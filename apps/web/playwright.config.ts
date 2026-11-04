import { defineConfig, devices } from "@playwright/test";

// UAT runs against the isolated UAT stack started by scripts/uat.sh (web :3001 → api :8001, db finsight_uat).
export default defineConfig({
  testDir: "./tests/uat",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000, // generous for a busy laptop: the assertions are unchanged, they only wait longer
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { outputFolder: "../../docs/qa/uat-report", open: "never" }], ["json", { outputFile: "../../docs/qa/uat-results.json" }]],
  use: {
    baseURL: process.env.UAT_BASE_URL || "http://localhost:3001",
    screenshot: "on",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1360, height: 900 } } },
  ],
});
