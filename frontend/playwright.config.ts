import { defineConfig } from "@playwright/test";

const PAGE = "http://localhost:3100";
const API = "http://localhost:8100";
const AUTH = "http://127.0.0.1:54421";

/**
 * The whole way in a real browser, against the real API, worker and database.
 *
 * It starts everything itself, on its own ports:  npm run e2e
 * It needs the database:  docker compose up -d db
 */
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/results",
  // The tests tell one story after the other, with the same people.
  workers: 1,
  fullyParallel: false,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL: PAGE,
    // The browser that every Windows computer has. Nothing has to be downloaded.
    channel: process.env.E2E_BROWSER ?? "msedge",
    locale: "en-GB",
    timezoneId: "Asia/Kolkata",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "uv run python -m e2e.stack",
      cwd: "../backend",
      url: `${API}/health`,
      env: { DEMO_API_PORT: "8100", DEMO_AUTH_PORT: "54421", DEMO_PAGE: PAGE },
      timeout: 120_000,
    },
    {
      command: "node scripts/demo.mjs build",
      url: PAGE,
      env: { DEMO_PORT: "3100", DEMO_API: API, DEMO_AUTH: AUTH },
      timeout: 240_000,
    },
  ],
});
