import { defineConfig } from "@playwright/test";

export const apiUrl ="http://127.0.0.1:8765";
const appUrl = "http://127.0.0.1:3100";

export const testKey = "sis-browser-test-key-0001";

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.e2e.ts",
  forbidOnly: Boolean(process.env.CI),
  // One API process with an in-memory store serves every test: run them one at a time.
  workers: 1,
  use: {
    baseURL: appUrl,
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE },
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "python -m uvicorn sis.api.app:create_app --factory --app-dir backend --port 8765",
      cwd: "..",
      url: `${apiUrl}/health`,
      env: {
        SIS_ENVIRONMENT: "test",
        SIS_API_KEYS: `${testKey}:browser-test:researcher`,
        SIS_DATABASE_URL: "",
        SIS_AUDIT_LOG_PATH: "var/browser-tests/audit.jsonl",
      },
    },
    {
      command: "next dev --hostname 127.0.0.1 --port 3100",
      url: appUrl,
      env: { SIS_API_URL: apiUrl, NEXT_TELEMETRY_DISABLED: "1" },
    },
  ],
});
