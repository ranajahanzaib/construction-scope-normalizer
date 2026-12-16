import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";
import { tmpdir } from "node:os";

const root = resolve(process.cwd(), "../..");
const reviewDb = resolve(tmpdir(), "scopeatlas-playwright-reviews.sqlite3");

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://127.0.0.1:3000",
    ...devices["Desktop Chrome"],
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `cd ${root} && rm -f ${reviewDb} ${reviewDb}-shm ${reviewDb}-wal && uv run --extra dev uvicorn scopeatlas.api:app --app-dir pipelines --host 127.0.0.1 --port 8001`,
      url: "http://127.0.0.1:8001/health",
      reuseExistingServer: !process.env.CI,
      env: {
        SCOPEATLAS_DATA: resolve(root, "tests/fixtures/e2e-permits.jsonl"),
        SCOPEATLAS_REVIEWS_DB: reviewDb,
        CORS_ORIGINS: "http://127.0.0.1:3000",
      },
      timeout: 120_000,
    },
    {
      command: "pnpm exec next start --hostname 127.0.0.1 --port 3000",
      url: "http://127.0.0.1:3000",
      reuseExistingServer: !process.env.CI,
      env: {
        SCOPEATLAS_API_ORIGIN: "http://127.0.0.1:8001",
        XDG_CACHE_HOME: resolve(tmpdir(), "scopeatlas-xdg-cache"),
        NEXT_SWC_PATH: resolve(tmpdir(), "scopeatlas-next-swc"),
      },
      timeout: 120_000,
    },
  ],
});
