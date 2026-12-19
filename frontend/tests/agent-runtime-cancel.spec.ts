import { expect, test } from "@playwright/test";

test("cancels a live tool call and restores the terminal Run status after reload", async ({ page }) => {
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
  const composer = panel.getByLabel("发送给 Agent");
  await composer.fill("开始一个可取消的浏览请求。");
  const runRequestPromise = page.waitForRequest((request) =>
    request.url().includes("/runs/stream") && request.method() === "POST");
  await panel.getByRole("button", { name: "发送消息" }).click();
  const runRequest = await runRequestPromise;
  await expect(panel.getByTestId("runtime-tool-activity")).toContainText("处理中");
  await panel.getByRole("button", { name: "取消运行" }).click();
  const currentUrl = runRequest.url().replace("/runs/stream", "/runs/current");
  const auth = { Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN ?? ""}` };
  await expect.poll(async () => {
    const response = await page.request.get(currentUrl, { headers: auth });
    expect(response.ok()).toBeTruthy();
    return (await response.json() as { status: string }).status;
  }, { timeout: 10_000 }).toBe("cancelled");
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-cancelled/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已取消", { timeout: 10_000 });
  // The current transcript can still show a provisional, cancelled attempt.
  // Verify the durable contract through the Session history API instead.
  const historyUrl = runRequest.url().replace(/\/runs\/stream$/, "/history");
  const historyResponse = await page.request.get(historyUrl, { headers: auth });
  expect(historyResponse.status()).toBe(200);
  const history = await historyResponse.json() as { messages: { role: string; content: string | null }[] };
  expect(history.messages.some((message) => message.role === "user"
    && message.content?.includes("开始一个可取消的浏览请求。"))).toBe(false);
  await page.reload();
  await page.getByRole("navigation", { name: "知识库" }).waitFor();
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await expect(restored.locator(".agent-run-state")).toHaveClass(/run-status-cancelled/);
  await expect(restored.locator(".agent-run-state")).toHaveText("已取消");
  const restoredHistory = restored.getByRole("region", { name: "会话历史" });
  await expect(restoredHistory).toContainText("围绕你的资料提问");
  await expect(restoredHistory).not.toContainText("开始一个可取消的浏览请求。");
  const screenshot = test.info().outputPath("rtm-runtime-cancel-state.png");
  await page.screenshot({ path: screenshot });
  await test.info().attach("rtm-runtime-cancel-state.png", { path: screenshot, contentType: "image/png" });
  expect(errors).toEqual([]);
});

test("reload keeps a running task alive and allows explicit cancellation", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.getByRole("button", { name: "新建会话" }).click();
  await panel.getByLabel("发送给 Agent").fill("检查当前知识库。");
  const runRequest = page.waitForRequest((request) => request.url().includes("/runs/stream") && request.method() === "POST");
  await panel.getByRole("button", { name: "发送消息" }).click();
  const currentUrl = (await runRequest).url().replace("/runs/stream", "/runs/current");
  const headers = { Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN ?? ""}` };
  await expect(panel.getByTestId("runtime-tool-activity")).toContainText("处理中");
  await page.reload();
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await expect.poll(async () => (await (await page.request.get(currentUrl, { headers })).json()).status).toBe("running");
  await restored.getByRole("button", { name: "停止当前运行" }).click();
  await expect.poll(async () => (await (await page.request.get(currentUrl, { headers })).json()).status,
    { timeout: 10_000 }).toBe("cancelled");
});
