import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";

export default defineConfig({
  testDir: "tests",
  testMatch: "**/evd-prp-preview.spec.ts",
  workers: 1,
  reporter: "list",
  outputDir: fileURLToPath(new URL("../.local/evd-prp-preview/playwright-results", import.meta.url)),
  use: {
    baseURL: process.env.FOLIO_PREVIEW_URL ?? "http://127.0.0.1:5197",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
