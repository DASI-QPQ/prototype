import { defineConfig, devices } from "@playwright/test";

// Chạy trên stack đã dựng (mặc định docker compose ở cổng 8081).
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  globalSetup: "./e2e/global-setup.js",
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://localhost:8081",
    viewport: { width: 1440, height: 900 },
    locale: "vi-VN",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
