import { defineConfig, devices } from "@playwright/test";

/**
 * Real integration suite: the production web build talks to the actual FastAPI
 * application, which uses a disposable PostgreSQL database seeded with
 * synthetic fixture data through the real ingestion pipeline.
 *
 * Nothing here is mocked except the Telegram Bot API (a local stand-in, so no
 * message ever leaves the machine). No live job sources, real accounts or
 * real email. INTEGRATION_DATABASE_URL must name a database that may be
 * written to and discarded; the suite fails (it does not skip) without it.
 */
const WEB_PORT = 3200;
export const API_PORT = 8010;
export const TELEGRAM_PORT = 4021;
const PYTHON = process.env.SCREED_PYTHON ?? "python";
const DATABASE_URL = process.env.INTEGRATION_DATABASE_URL;
if (!DATABASE_URL) {
  throw new Error("INTEGRATION_DATABASE_URL is required for the integration suite");
}

const apiEnv = {
  ENVIRONMENT: "test",
  DATABASE_URL,
  DATABASE_DIRECT_URL: DATABASE_URL,
  INGESTION_ALLOW_FIXTURE_SOURCES: "true",
  APP_BASE_URL: `http://localhost:${WEB_PORT}`,
  RATE_LIMIT_BACKEND: "postgres",
  RATE_LIMIT_HASH_SECRET: "integration-only-rate-limit-hash-secret-0001",
  AUTH_RATE_LIMIT_PER_MINUTE: "1000",
  // The suite registers many accounts from one address; the 5/hour limit has its own API tests.
  AUTH_REGISTER_LIMIT_PER_HOUR: "1000",
  API_RATE_LIMIT_PER_MINUTE: "5000",
  EMAIL_BACKEND: "none",
  TELEGRAM_BOT_TOKEN: "123456:integration-token-not-real",
  TELEGRAM_WEBHOOK_SECRET: "integration-webhook-secret-not-real-0001",
  TELEGRAM_BOT_USERNAME: "screed_integration_bot",
  // Bot buttons are made only for https; the suite opens their path on the local site.
  PUBLIC_WEB_URL: "https://screed.integration.example",
  TELEGRAM_API_BASE_URL: `http://127.0.0.1:${TELEGRAM_PORT}`,
  TELEGRAM_PER_CHAT_INTERVAL_SECONDS: "0",
  NOTIFY_MAX_JOB_AGE_DAYS: "60",
  LOG_FORMAT: "json",
  LOG_LEVEL: "WARNING",
  ADMIN_API_TOKEN: "integration-admin-token-not-real-0001",
};
export const INTEGRATION_API_ENV = apiEnv;

export default defineConfig({
  testDir: "tests/integration",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: "off", ...devices["Desktop Chrome"] },
  webServer: [
    {
      command: "node tests/integration/fake-telegram.mjs",
      url: `http://127.0.0.1:${TELEGRAM_PORT}/__health`,
      env: { FAKE_TELEGRAM_PORT: String(TELEGRAM_PORT) },
      reuseExistingServer: false,
    },
    {
      command:
        `${PYTHON} scripts/integration_seed.py && ` +
        // Same flags as a production start.
        `exec ${PYTHON} -m uvicorn screed_api.main:app --host 127.0.0.1 --port ${API_PORT} --no-server-header`,
      cwd: "../api",
      url: `http://127.0.0.1:${API_PORT}/health/ready`,
      env: apiEnv,
      reuseExistingServer: false,
      timeout: 180_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `npx next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/`,
      env: {
        SCREED_API_URL: `http://127.0.0.1:${API_PORT}`,
        NEXT_PUBLIC_SITE_URL: `http://localhost:${WEB_PORT}`,
        SCREED_COOKIE_SECURE: "false",
        SCREED_LOCAL_TEST_MODE: "true",
        SCREED_ADMIN_UI_ENABLED: "true",
      },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
