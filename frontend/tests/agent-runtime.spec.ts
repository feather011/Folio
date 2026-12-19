import { expect, test } from "@playwright/test";

test("sends through the authenticated Run API and restores the committed Turn after reload", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await created).status()).toBe(201);
  await expect(panel.getByRole("region", { name: "Agent 运行面板" })).toBeVisible();
  const composer = panel.getByLabel("发送给 Agent");
  const prompt = "请确认 Runtime API 已连接。";
  await composer.fill(prompt);
  const runResponse = page.waitForResponse((response) => response.url().includes("/runs/stream")
    && response.request().method() === "POST");
  const runRequest = page.waitForRequest((request) => request.url().includes("/runs/stream")
    && request.method() === "POST");
  await panel.getByRole("button", { name: "发送消息" }).click();
  const response = await runResponse;
  const request = await runRequest;
  expect(request.postDataJSON()).toMatchObject({ prompt, mentions: [] });
  expect(response.status()).toBe(200);
  // Committed answers render from durable Session history; the live stream
  // suppresses the duplicate once the server confirms the Turn commit.
  await expect(panel.getByRole("region", { name: "会话历史" }))
    .toContainText("隔离的 Folio Runtime 已完成这次运行。", { timeout: 15_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText(prompt);
  const runState = panel.locator(".agent-run-state");
  await expect(runState).toHaveClass(/run-status-succeeded/);
  await expect(runState).toHaveText("已完成");

  await page.reload();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await expect(restored.getByRole("region", { name: "会话历史" })).toContainText(prompt);
  await expect(restored.getByRole("region", { name: "Agent 运行面板" })).toBeVisible();
  expect(errors).toEqual([]);
});
