/**
 * Browser tests for both apps, from the guest's phone to every staff screen.
 *
 * They run against a throwaway local server filled by `manage.py seed_e2e`, and
 * the browser refuses to talk to any other address. Run with `npm run test:app`.
 */
import { defineConfig, devices } from "@playwright/test";
import os from "node:os";
import path from "node:path";
import { API_URL, CUSTOMER_URL, DASHBOARD_URL } from "./tests/app/fixtures";

const root = path.resolve(import.meta.dirname, "../../..");
const scratch = path.join(os.tmpdir(), "cleverbiz-e2e");
const appEnv = { VITE_API_URL: API_URL, VITE_WS_URL: API_URL.replace(/^http/, "ws"), VITE_SENTRY_DSN: "" };
const chromium = process.env.PLAYWRIGHT_CHROMIUM_PATH;

export default defineConfig({
  testDir: "./tests/app",
  outputDir: path.join(scratch, "results"),
  forbidOnly: !!process.env.CI,
  workers: process.env.CI ? 2 : 3,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    timezoneId: "Asia/Dubai",
    launchOptions: chromium ? { executablePath: chromium } : {},
  },
  projects: [
    { name: "customer", testMatch: /customer\/.*\.spec\.ts/, use: { ...devices["Pixel 7"], baseURL: CUSTOMER_URL } },
    { name: "restaurant", testMatch: /restaurant\/.*\.spec\.ts/, use: { ...devices["Desktop Chrome"], baseURL: DASHBOARD_URL } },
  ],
  webServer: [
    {
      command: "python manage.py seed_e2e && daphne -b 127.0.0.1 -p 8000 RESTAURANTS.asgi:application",
      cwd: path.join(root, "backend_source_code/Restaurants"),
      url: `${API_URL}/api/customer/items/?restaurant_id=1`,
      timeout: 180_000,
      env: {
        USE_SQLITE: "1",
        SQLITE_PATH: path.join(scratch, "db.sqlite3"),
        MEDIA_ROOT: path.join(scratch, "media"),
        SECRET_KEY: "browser-tests-only-0123456789abcdef",
        DEBUG: "1",
        REDIS_URL: "",
        REDIS_HOST: "",
        UPSELL_LLM_ENABLED: "0",
      },
    },
    {
      command: "npx vite --host 127.0.0.1 --port 5175 --strictPort",
      url: DASHBOARD_URL,
      env: appEnv,
    },
    {
      command: "npx vite --host 127.0.0.1 --port 5176 --strictPort",
      cwd: path.join(root, "frontend-sorce-code/device_application_source_code/clever-biz-mobile-main"),
      url: CUSTOMER_URL,
      env: appEnv,
    },
  ].map((server) => ({ ...server, reuseExistingServer: !!process.env.E2E_REUSE_SERVERS })),
});
