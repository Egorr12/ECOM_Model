import { defineConfig } from "@playwright/test";

// Сквозные тесты интерфейса на настоящем бэкенде и PostgreSQL (база E2E_DATABASE_URL пересоздаётся).
const PORT = 8765;
const DB = process.env.E2E_DATABASE_URL ?? "postgresql+psycopg://ecom:ecom_dev@localhost:5432/ecom_e2e";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  reporter: [["list"]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off", viewport: { width: 1440, height: 900 } },
  webServer: {
    command: `cd ../backend && uv run python scripts/e2e_seed.py && uv run uvicorn app.main:app --host 127.0.0.1 --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    timeout: 240_000,
    reuseExistingServer: false,
    env: {
      DATABASE_URL: DB,
      APP_SECRET: "e2e-secret-".padEnd(48, "x"),
      CONNECTORS_MODE: "fixtures",
      FRONTEND_DIST: `${process.cwd()}/dist`,
      SCHEDULER_ENABLED: "false",
    },
  },
});
