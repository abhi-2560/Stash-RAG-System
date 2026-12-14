import { existsSync } from "node:fs";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";
import { API_URL, GEMINI_URL, WEB_URL, inBackend } from "./e2e/environment";

// Clerk keys come from the repo's .env, or from the environment in CI.
const envFile = join(__dirname, "..", ".env");
if (existsSync(envFile)) process.loadEnvFile(envFile);

/** Runs the whole app on its own ports with a throwaway database. See e2e/README.md. */
export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/.state/results",
  // The tests share one database and tell one story, so order matters.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  maxFailures: 5,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    baseURL: WEB_URL,
    // Locally, the Chrome that is already installed. CI downloads Chromium.
    channel: process.env.CI ? undefined : "chrome",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "setup", testMatch: "users.setup.ts", teardown: "cleanup" },
    { name: "cleanup", testMatch: "users.teardown.ts" },
    { name: "browser", testMatch: "*.spec.ts", dependencies: ["setup"] },
  ],
  webServer: [
    {
      name: "gemini",
      command: "uv run uvicorn --app-dir tests fake_gemini:app --port 8190 --log-level warning",
      url: `${GEMINI_URL}/stats`,
      ...inBackend,
    },
    {
      name: "api",
      command: "sh ../frontend/e2e/backend.sh",
      url: `${API_URL}/health`,
      ...inBackend,
    },
    {
      name: "web",
      command: "sh e2e/web.sh",
      url: `${WEB_URL}/sign-in`,
      timeout: 240_000,
      env: { NEXT_PUBLIC_API_URL: API_URL },
    },
  ],
});
