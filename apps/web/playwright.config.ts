import { defineConfig, devices } from "@playwright/test";

const WEB_PORT = 3100;
const API_PORT = 4010;

/**
 * End-to-end tests run the production build against an in-memory mock of the
 * SCREED API (tests/mock-api). Nothing here talks to a real API, database or
 * Telegram; results prove UI behaviour against the API contract only.
 */
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "off",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] }, grep: /@mobile/ },
  ],
  webServer: [
    {
      command: "node tests/mock-api/server.mjs",
      url: `http://127.0.0.1:${API_PORT}/v1/jobs`,
      env: { MOCK_API_PORT: String(API_PORT) },
      reuseExistingServer: false,
    },
    {
      command: `npx next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/`,
      env: {
        SCREED_API_URL: `http://127.0.0.1:${API_PORT}`,
        NEXT_PUBLIC_SITE_URL: `http://localhost:${WEB_PORT}`,
        SCREED_COOKIE_SECURE: "false",
        SCREED_TRUST_PROXY_HEADERS: "true",
        // Plain-http test server: explicit opt-out of the production config check.
        SCREED_LOCAL_TEST_MODE: "true",
        // The operator console is off by default; the e2e suite exercises it.
        SCREED_ADMIN_UI_ENABLED: "true",
      },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
