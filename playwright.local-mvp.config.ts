import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./web/local-mvp-e2e",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: [["line"]],
  outputDir: "test-results/local-mvp",
  timeout: 300_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: "http://127.0.0.1:8766",
    locale: "en-US",
    timezoneId: "America/Toronto",
    colorScheme: "light",
    serviceWorkers: "block",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  webServer: {
    command: ".venv/bin/python -m tests.local_mvp_synthetic_server",
    url: "http://127.0.0.1:8766",
    reuseExistingServer: false,
    timeout: 30_000,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
