import { expect, test } from "@playwright/test";

test("a failed domain tool is reported and never becomes a successful Turn", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  const createdResponse = await created;
  expect(createdResponse.status()).toBe(201);
  const session = await createdResponse.json() as { id: string };
  const historyUrl = `${new URL(createdResponse.url()).pathname}/${session.id}/history`;
  await panel.getByLabel("发送给 Agent").fill("执行隔离的失败工具请求。");
  const runResponse = page.waitForResponse((response) => response.url().includes("/runs/stream")
    && response.request().method() === "POST");
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await runResponse).status()).toBe(200);
  // 状态类验证运行终态，中文文案验证当前用户界面显示。
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-failed/);
  await expect(panel.locator(".agent-run-state")).toHaveText("未完成", { timeout: 15_000 });
  const history = panel.getByRole("region", { name: "会话历史" });
  await expect(history).toContainText("围绕你的资料提问，Folio 会在这里展示引用和研究进展。");
  // 失败轮次可以暂时显示在当前会话以解释错误，正式历史必须始终为空。
  await expect(history).toContainText("Agent 运行中断");
  const persisted = await page.request.get(historyUrl, { headers: {
    Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN ?? ""}`,
  } });
  expect(persisted.ok()).toBeTruthy();
  expect((await persisted.json() as { messages: unknown[] }).messages).toHaveLength(0);
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("navigation", { name: "知识库" }).waitFor();
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await expect(restored.locator(".agent-run-state")).toHaveClass(/run-status-failed/);
  await expect(restored.locator(".agent-run-state")).toHaveText("未完成");
  const restoredHistory = restored.getByRole("region", { name: "会话历史" });
  await expect(restoredHistory).toContainText("围绕你的资料提问，Folio 会在这里展示引用和研究进展。");
  await expect(restoredHistory).not.toContainText("执行隔离的失败工具请求。");
  const screenshot = test.info().outputPath("rtm-runtime-failure-state.png");
  await page.screenshot({ path: screenshot });
  await test.info().attach("rtm-runtime-failure-state.png", { path: screenshot, contentType: "image/png" });
  expect(errors).toEqual([]);
});
