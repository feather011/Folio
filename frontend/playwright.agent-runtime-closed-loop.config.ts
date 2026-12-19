import { defineConfig } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL(".", import.meta.url));
const backend = fileURLToPath(new URL("../backend", import.meta.url));
const token = process.env.FOLIO_E2E_ACCESS_TOKEN ??= randomUUID();
const backendPort = 8037;
const frontendPort = 5217;

export default defineConfig({
  outputDir: "test-results/rtm-closed-loop",
  testDir: "tests",
  testMatch: "**/agent-runtime-closed-loop.spec.ts",
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${frontendPort}`, screenshot: "only-on-failure", trace: "on" },
  webServer: [
    {
      command: `uv run --locked python -m tests.serve_e2e workspace ${backendPort}`,
      cwd: backend,
      url: `http://127.0.0.1:${backendPort}/api/health`,
      env: {
        FOLIO_APP_MODE: "workspace",
        FOLIO_AUTH_MODE: "local-development",
        FOLIO_LOCAL_OWNER_ID: randomUUID(),
        FOLIO_LOCAL_ACCESS_TOKEN: token,
        FOLIO_E2E_RUNTIME_TESTMODEL: "1",
        FOLIO_E2E_RUNTIME_SCENARIO: "closed-loop",
      },
      timeout: 120_000,
    },
    {
      command: `npm run dev -- --port ${frontendPort}`,
      cwd: frontend,
      url: `http://127.0.0.1:${frontendPort}`,
      env: { FOLIO_API_TARGET: `http://127.0.0.1:${backendPort}` },
      timeout: 120_000,
    },
  ],
});
