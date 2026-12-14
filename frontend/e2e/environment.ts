import { join } from "node:path";

// Not the ports of the normal app (3001 and 8000), so both can run at once.
export const WEB_URL = "http://localhost:3101";
export const API_URL = "http://localhost:8100";
export const GEMINI_URL = "http://localhost:8190";

export const STATE = join(__dirname, ".state");
export const BACKEND = join(__dirname, "..", "..", "backend");

/** Settings for everything that runs from backend/. They win over the repo's .env. */
export const backendEnv = {
  PYTHONPATH: ".",
  DATA_DIR: join(STATE, "data"),
  FRONTEND_ORIGINS: WEB_URL,
  GEMINI_API_KEY: "fake",
  GEMINI_BASE_URL: `${GEMINI_URL}/v1beta`,
};
export const inBackend = { cwd: BACKEND, env: backendEnv, timeout: 120_000 };
