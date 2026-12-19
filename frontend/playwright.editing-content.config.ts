import { defineConfig } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL(".", import.meta.url));
const backend = fileURLToPath(new URL("../backend", import.meta.url));
const token = process.env.FOLIO_E2E_ACCESS_TOKEN ??= randomUUID();

export default defineConfig({
  outputDir: "test-results/editing-rich-content",
  testDir: "tests",
  testMatch: "**/editing-rich-content.spec.ts",
  workers: 1,
  use: { baseURL: "http://127.0.0.1:5231", screenshot: "only-on-failure", trace: "on" },
  webServer: [
    {
      command: "uv run --locked python -m tests.serve_e2e workspace 8051",
      cwd: backend,
      url: "http://127.0.0.1:8051/api/health",
      env: {
        FOLIO_APP_MODE: "workspace",
        FOLIO_E2E_PROJECT: "editing-rich-content",
        FOLIO_AUTH_MODE: "local-development",
        FOLIO_LOCAL_OWNER_ID: randomUUID(),
        FOLIO_LOCAL_ACCESS_TOKEN: token,
      },
      timeout: 120_000,
    },
    {
      command: "npm run dev -- --config vite.e2e-low-memory.config.ts --port 5231",
      cwd: frontend,
      url: "http://127.0.0.1:5231",
      env: { FOLIO_API_TARGET: "http://127.0.0.1:8051" },
      timeout: 120_000,
    },
  ],
});
