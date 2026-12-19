import { expect, test } from "@playwright/test";

test("Curator stages an API-backed plan, applies an owner-confirmed action, and restores its receipt after refresh", async ({ page }, testInfo) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const errors: string[] = [];
  const failedRequests: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("requestfailed", (request) => failedRequests.push(
    `${request.failure()?.errorText ?? "unknown"} ${request.method()} ${request.url()}`,
  ));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();

  const api = `${new URL(page.url()).origin}/api`;
  const headers = { Authorization: `Bearer ${token}` };
  const workspaceResponse = await page.request.post(`${api}/workspaces/default`, { headers });
  expect(workspaceResponse.status()).toBe(200);
  const workspace = await workspaceResponse.json() as { id: string };
  const targetResponse = await page.request.get(`${api}/workspaces/${workspace.id}/nodes`, { headers });
  expect(targetResponse.status()).toBe(200);
  const target = (await targetResponse.json() as Array<{ id: string; title: string }>).
    find((item) => item.title === "Curator review target");
  expect(target).toBeTruthy();
  const beforeTags = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${target!.id}/tags`, { headers });
  expect(beforeTags.status()).toBe(200);
  expect(await beforeTags.json()).toEqual([]);

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  const sessionResponse = await created;
  expect(sessionResponse.status()).toBe(201);
  const session = await sessionResponse.json() as { id: string };
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await panel.getByLabel("发送给 Agent").fill("请依据已读笔记建议一个合适的整理标签。 ");
  const runResponse = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await runResponse).status()).toBe(200);

  const reviewLauncher = panel.locator(".agent-artifact-rail");
  await expect(reviewLauncher).toBeVisible({ timeout: 20_000 });
  await expect(panel.locator(".agent-history-transcript article.user")).toHaveCount(1);
  await expect(panel.locator(".agent-history-transcript article.assistant")).toContainText("整理方案已生成，1 项操作待审核。");
  await expect(panel.getByRole("region", { name: "本轮资料覆盖" })).toContainText("生成的候选操作：1 项，涉及 1 个目标");
  await expect(panel.getByText("没有方案可审核。", { exact: true })).toHaveCount(0);
  await expect(panel.locator(".session-runtime-user")).toHaveCount(0);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取页面" })).toBeVisible();
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "整理建议" })).toHaveCount(0);
  const planActivity = panel.getByTestId("runtime-tool-activity").filter({ hasText: "准备整理方案" });
  await planActivity.locator("summary").click();
  await expect(planActivity.getByText("整理方案候选已准备", { exact: false })).toBeVisible();
  await expect(planActivity.getByRole("button", { name: "打开整理方案" })).toHaveCount(0);
  await reviewLauncher.locator("summary").click();
  await reviewLauncher.getByRole("button", { name: /为整理目标添加主题标签/ }).click();
  const host = page.getByRole("region", { name: "工作区产物" });
  const review = host.getByRole("region", { name: "整理方案" });
  await expect(review).toContainText("为整理目标添加主题标签");
  await expect(review).toContainText("Curator review target · 添加标签「curator-reviewed」");
  await expect(review).toContainText("待审核");
  await expect(review).toContainText("已确认执行 0/1 项");
  await expect(panel.getByLabel("发送给 Agent")).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath("curator-plan-artifact.png"), fullPage: false });
  await page.setViewportSize({ width: 700, height: 700 });
  await expect(panel.getByLabel("发送给 Agent")).toBeHidden();
  await page.getByRole("button", { name: "Agent", exact: true }).click();
  await expect(panel.getByLabel("发送给 Agent")).toBeInViewport();
  await panel.getByRole("button", { name: "返回知识库" }).click();
  await expect(host).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 720 });
  await host.getByRole("button", { name: "关闭产物" }).click();
  await panel.getByRole("button", { name: "打开知识关系地图" }).click();
  const mapHost = page.getByRole("region", { name: "工作区产物" });
  const map = mapHost.locator(".curator-relationship-map");
  await expect(map.getByRole("region", { name: "页面列表" })).toContainText("Curator review target");
  await expect(page.getByRole("main")).toContainText("知识关系地图");
  await mapHost.getByRole("button", { name: "关闭产物" }).click();
  await reviewLauncher.getByRole("button", { name: /为整理目标添加主题标签/ }).click();
  const reopenedPlanHost = page.getByRole("region", { name: "工作区产物" });
  const reopenedReview = reopenedPlanHost.getByRole("region", { name: "整理方案" });
  await expect(reopenedReview).toContainText("Curator review target · 添加标签「curator-reviewed」");
  await reopenedReview.getByRole("button", { name: "查看目标 Curator review target" }).click();
  await expect(page.getByRole("region", { name: "工作区产物" })).toHaveCount(0);
  await expect(page.getByRole("main")).toContainText("Curator review target");
  await expect(page.getByRole("main")).toContainText("这篇笔记记录了可追溯的知识整理过程。");
  await reviewLauncher.getByRole("button", { name: /为整理目标添加主题标签/ }).click();
  const currentReview = page.getByRole("region", { name: "工作区产物" }).getByRole("region", { name: "整理方案" });
  const noEarlyWrite = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${target!.id}/tags`, { headers });
  expect(await noEarlyWrite.json()).toEqual([]);

  await currentReview.getByRole("button", { name: "确认 Curator review target" }).click();
  await expect(currentReview).toContainText("已执行");
  await expect(currentReview).toContainText("已确认执行 1/1 项");
  const afterTags = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${target!.id}/tags`, { headers });
  expect(afterTags.status()).toBe(200);
  expect(await afterTags.json()).toEqual([expect.objectContaining({ name: "curator-reviewed" })]);

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("navigation", { name: "知识库" })).toContainText("Curator review target");
  const restoredPanel = page.getByRole("region", { name: "Agent 面板" });
  const restoredLauncher = restoredPanel.locator(".agent-artifact-rail");
  await expect(restoredLauncher).toBeVisible({ timeout: 20_000 });
  await restoredLauncher.locator("summary").click();
  await restoredLauncher.getByRole("button", { name: /为整理目标添加主题标签/ }).click();
  const restoredReview = page.getByRole("region", { name: "工作区产物" }).getByRole("region", { name: "整理方案" });
  await expect(restoredReview)
    .toContainText("已执行", { timeout: 20_000 });
  await expect(restoredReview).toContainText("已确认执行 1/1 项");
  const plansResponse = await page.request.get(`${api}/workspaces/${workspace.id}/sessions/${session.id}/curation-plans`, { headers });
  expect(plansResponse.status()).toBe(200);
  expect(await plansResponse.json()).toEqual([expect.objectContaining({
    status: "completed", actions: [expect.objectContaining({ status: "applied", operation: null })],
  })]);
  expect(errors).toEqual([]);
  expect(failedRequests.filter((failure) => !failure.startsWith("net::ERR_ABORTED "))).toEqual([]);
});

test("completed turns appear once while live tool details remain available across turns", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const api = `${new URL(page.url()).origin}/api`;
  const headers = { Authorization: `Bearer ${token}` };
  const workspaceResponse = await page.request.post(`${api}/workspaces/default`, { headers });
  expect(workspaceResponse.status()).toBe(200);
  const workspace = await workspaceResponse.json() as { id: string };
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const createResponsePromise = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  const createResponse = await createResponsePromise;
  expect(createResponse.status()).toBe(201);
  const createdSession = await createResponse.json() as { id: string };
  await expect(panel.getByLabel("Agent 模式")).toBeEnabled();
  const modeResponsePromise = page.waitForResponse((response) => response.request().method() === "PUT"
    && /\/sessions\/[^/]+\/mode$/.test(new URL(response.url()).pathname));
  await panel.getByLabel("Agent 模式").selectOption("curator");
  const modeResponse = await modeResponsePromise;
  expect(modeResponse.status()).toBe(200);
  expect(new URL(modeResponse.url()).pathname).toBe(`/api/workspaces/${workspace.id}/sessions/${createdSession.id}/mode`);
  expect(await modeResponse.json()).toMatchObject({ mode_id: "curator" });
  // 模式保存是异步的；等待服务器确认后再发消息，避免本轮快照仍使用旧模式。
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");
  for (let index = 1; index <= 2; index++) {
    await panel.getByLabel("发送给 Agent").fill("请依据已读笔记建议一个合适的整理标签。");
    await panel.getByRole("button", { name: "发送消息" }).click();
    await expect(panel.locator(".agent-history-transcript article.user")).toHaveCount(index, { timeout: 20_000 });
    await expect(panel.locator(".session-runtime-user")).toHaveCount(0);
    await expect(panel.getByRole("button", { name: "取消运行" })).toBeHidden({ timeout: 30_000 });
    await expect(panel.locator(".agent-run-state")).toHaveText("已完成");
  }
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取页面" })).toHaveCount(2);
});
