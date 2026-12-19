import { defineConfig } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL(".", import.meta.url));
const backend = fileURLToPath(new URL("../backend", import.meta.url));
const testToken = (process.env.FOLIO_E2E_ACCESS_TOKEN ??= randomUUID());
const portShift = Number(process.env.FOLIO_E2E_PORT_SHIFT ?? "0");
const port = (value: number) => value + (Number.isSafeInteger(portShift) ? portShift : 0);
const environments = [
  { name: "demo", mode: "demo", backendPort: port(8011), frontendPort: port(5179), testMatch: "**/workspace.spec.ts" },
  { name: "workspace", mode: "workspace", backendPort: port(8013), frontendPort: port(5191), testMatch: "**/workspace-entry.spec.ts" },
  { name: "workspace-visual", mode: "workspace", backendPort: port(8015), frontendPort: port(5193), testMatch: "**/workspace-visual-acceptance.spec.ts", runtimeTestModel: true },
  { name: "workspace-v2", mode: "workspace", backendPort: port(8027), frontendPort: port(5203),
    testMatch: "**/folio-v2.spec.ts", runtimeTestModel: true, runtimeScenario: "editing-scope" },
  { name: "workspace-research-visual", mode: "workspace", backendPort: port(8043), frontendPort: port(5223),
    testMatch: "**/research-visual-acceptance.spec.ts", runtimeTestModel: true, runtimeScenario: "research" },
  { name: "kb-05-acceptance", mode: "workspace", backendPort: port(8019), frontendPort: port(5195),
    testMatch: ["**/kb-05-acceptance.spec.ts", "**/mvp-015.spec.ts"] },
  { name: "workspace-session", mode: "workspace", backendPort: port(8021), frontendPort: port(5197),
    testMatch: "**/workspace-session.spec.ts", runtimeTestModel: true },
  { name: "agent-runtime", mode: "workspace", backendPort: port(8023), frontendPort: port(5199),
    testMatch: "**/agent-runtime.spec.ts", runtimeTestModel: true },
  { name: "agent-runtime-cancel", mode: "workspace", backendPort: port(8025), frontendPort: port(5201),
    testMatch: "**/agent-runtime-cancel.spec.ts", runtimeTestModel: true, runtimeScenario: "cancel" },
  { name: "research-agent", mode: "workspace", backendPort: port(8041), frontendPort: port(5221),
    testMatch: "**/research-agent.spec.ts", runtimeTestModel: true, runtimeScenario: "research" },
  { name: "rsa-02-web-toggle", mode: "workspace", backendPort: port(8045), frontendPort: port(5225),
    testMatch: "**/rsa-02-web-toggle.spec.ts", runtimeTestModel: true, runtimeScenario: "research" },
  { name: "rsa-02-web-evidence", mode: "workspace", backendPort: port(8047), frontendPort: port(5227),
    testMatch: "**/rsa-02-web-evidence.spec.ts", runtimeTestModel: true, runtimeScenario: "web-research" },
  { name: "curator-agent", mode: "workspace", backendPort: port(8049), frontendPort: port(5229),
    testMatch: "**/curator-agent.spec.ts", runtimeTestModel: true, runtimeScenario: "curator-inspection" },
  { name: "curator-organization", mode: "workspace", backendPort: port(8051), frontendPort: port(5231),
    testMatch: "**/curator-relationships.spec.ts", runtimeTestModel: true, runtimeScenario: "curator-organization" },
  { name: "curator-plan-review", mode: "workspace", backendPort: port(8053), frontendPort: port(5233),
    testMatch: "**/curator-plan-review.spec.ts", runtimeTestModel: true, runtimeScenario: "curator-plan-review" },
  { name: "curator-live", mode: "workspace", backendPort: port(8055), frontendPort: port(5235),
    testMatch: "**/curator-live.spec.ts", runtimeScenario: "curator-live" },
];
const servers = process.env.FOLIO_E2E_PROJECT
  ? environments.filter((environment) => environment.name === process.env.FOLIO_E2E_PROJECT)
  : environments;

export default defineConfig({
  outputDir: process.env.FOLIO_E2E_OUTPUT_DIR ?? 'test-results',
  testDir: "tests",
  workers: 1,
  use: { screenshot: "only-on-failure" },
  projects: environments.map(({ name, frontendPort, testMatch }) => ({
    name,
    testMatch,
    use: { baseURL: `http://127.0.0.1:${frontendPort}`, ...(name === "research-agent" ? { trace: "on" as const } : {}) },
  })),
  webServer: servers.flatMap(({ name, mode, backendPort, frontendPort, runtimeTestModel, runtimeScenario }) => {
    const backendEnv: Record<string, string> = mode === "workspace" ? {
      FOLIO_APP_MODE: "workspace",
      FOLIO_E2E_PROJECT: name,
      FOLIO_AUTH_MODE: "local-development",
      FOLIO_LOCAL_OWNER_ID: randomUUID(),
      FOLIO_LOCAL_ACCESS_TOKEN: testToken,
      ...(runtimeScenario ? { FOLIO_E2E_RUNTIME_SCENARIO: runtimeScenario } : {}),
      ...(runtimeTestModel ? {
        FOLIO_E2E_RUNTIME_TESTMODEL: "1",
      } : {}),
    } : { FOLIO_APP_MODE: "demo", FOLIO_AGENT_MODE: "mock" };
    const frontendEnv: Record<string, string> = { FOLIO_API_TARGET: `http://127.0.0.1:${backendPort}` };
    return [
      {
        command: `uv run --locked python -m tests.serve_e2e ${mode} ${backendPort}`,
        cwd: backend,
        url: `http://127.0.0.1:${backendPort}/api/health`,
        env: backendEnv,
        timeout: 120_000,
      },
      {
        command: `npm run dev -- --port ${frontendPort}`,
        cwd: frontend,
        url: `http://127.0.0.1:${frontendPort}`,
        env: frontendEnv,
        timeout: 120_000,
      },
    ];
  }),
});
