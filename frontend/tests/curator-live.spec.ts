import { expect, test } from "@playwright/test";

test.setTimeout(240_000);

test("real Curator completes a natural knowledge inspection", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.getByRole("button", { name: "新建会话" }).click();
  await expect(panel.getByLabel("Agent 模式")).toBeEnabled();
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");
  await panel.getByLabel("发送给 Agent").fill("帮我检查一下当前知识库，看看有哪些值得整理的问题。");
  await panel.getByRole("button", { name: "发送消息" }).click();
  await expect(panel.getByRole("button", { name: "取消运行" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "取消运行" })).toBeHidden({ timeout: 180_000 });
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成");
  await expect(panel.getByText("Agent 运行中断，请重试。")).toHaveCount(0);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "巡检知识库" })).toBeVisible();
});

for (const scenario of [
  { name: "knowledge relationships", prompt: "分析这些笔记之间的知识关系，找出相关主题和重复内容。" },
  { name: "knowledge map", prompt: "根据现有笔记帮我整理一份知识地图，并关联原始文档。" },
]) {
  test(`real Curator completes ${scenario.name}`, async ({ page }, testInfo) => {
    const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
    if (!token) throw new Error("The isolated Workspace token is missing");
    await page.goto("/");
    await page.getByLabel("本机开发令牌").fill(token);
    await page.getByRole("button", { name: "进入 Workspace" }).click();
    if (scenario.name === "knowledge relationships") {
      const api = `${new URL(page.url()).origin}/api`;
      const headers = { Authorization: `Bearer ${token}` };
      const workspace = await (await page.request.post(`${api}/workspaces/default`, { headers })).json() as { id: string };
      const response = await page.request.post(`${api}/workspaces/${workspace.id}/nodes`, {
        headers, data: { kind: "page", title: "检索版本重复副本" },
      });
      expect(response.status()).toBe(201);
      const duplicate = await response.json() as { id: string };
      expect((await page.request.put(`${api}/workspaces/${workspace.id}/pages/${duplicate.id}`, {
        headers, data: { version: 1, blocks: [{ id: "duplicate-body", type: "paragraph", props: {}, children: [],
          content: [{ type: "text", text: "检索索引需要绑定不可变正文版本。页面发生编辑时，旧版本的候选不应继续返回。", styles: {} }] }] },
      })).status()).toBe(200);
      await page.reload();
    }
    const panel = page.getByRole("region", { name: "Agent 面板" });
    await panel.getByRole("button", { name: "新建会话" }).click();
    await expect(panel.getByLabel("Agent 模式")).toBeEnabled();
    await panel.getByLabel("Agent 模式").selectOption("curator");
    await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
    await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");
    await panel.getByLabel("发送给 Agent").fill(scenario.prompt);
    const preparation = page.waitForResponse((response) => response.request().method() === "POST"
      && response.url().includes("/runs/research/prepare"));
    await panel.getByRole("button", { name: "发送消息" }).click();
    await preparation;
    const plan = panel.getByRole("button", { name: "确认并研究" });
    const direct = panel.getByRole("button", { name: "直接执行" });
    const running = panel.getByRole("button", { name: "取消运行" });
    await expect(plan.or(direct).or(running).first()).toBeVisible({ timeout: 60_000 });
    if (await plan.isVisible()) await plan.click();
    else if (await direct.isVisible()) await direct.click();
    await expect(panel.getByRole("button", { name: "取消运行" })).toBeVisible();
    await expect(panel.getByRole("button", { name: "取消运行" })).toBeHidden({ timeout: 180_000 });
    await expect(panel.locator(".agent-run-state")).toHaveText("已完成");
    if (scenario.name === "knowledge relationships") {
      const answer = panel.locator(".agent-history-transcript article.assistant").last();
      await expect(answer).toContainText(/重复|相同/);
      await expect(answer).toContainText("检索版本重复副本");
      await expect(answer).toContainText("检索索引与版本");
    }
    const citation = panel.getByRole("button", { name: /查看引用/ }).first();
    await expect(citation).toBeVisible();
    await citation.click();
    const detail = page.getByRole("dialog", { name: "引用来源详情" });
    await expect(detail).toBeVisible();
    await expect(detail).toContainText(/检索索引与版本|引用来源的定位|咖啡手冲记录/);
    await expect(detail.locator("pre.citation-page-source")).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath(`${scenario.name.replaceAll(" ", "-")}.png`), fullPage: true });
    if (scenario.name === "knowledge map") {
      const map = panel.locator(".curator-relationship-map");
      await map.locator("summary").click({ timeout: 10_000 });
      await expect(map.getByRole("region", { name: "页面列表" })).toContainText("检索索引与版本");
      await expect(panel.getByLabel("发送给 Agent")).toBeInViewport();
      await page.screenshot({ path: testInfo.outputPath("knowledge-map-expanded.png"), fullPage: true });
      await map.getByRole("button", { name: /打开 .*检索索引与版本/ }).click({ timeout: 10_000 });
      await expect(panel.getByRole("complementary", { name: "目标页面预览" })).toContainText("检索索引与版本");
    }
  });
}

test("real DeepSeek reviews synthetic knowledge and waits for owner confirmation before applying a plan", async ({ page }, testInfo) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();

  const api = `${new URL(page.url()).origin}/api`;
  const headers = { Authorization: `Bearer ${token}` };
  const workspaceResponse = await page.request.post(`${api}/workspaces/default`, { headers });
  expect(workspaceResponse.status()).toBe(200);
  const workspace = await workspaceResponse.json() as { id: string };
  const nodesResponse = await page.request.get(`${api}/workspaces/${workspace.id}/nodes`, { headers });
  expect(nodesResponse.status()).toBe(200);
  const nodes = await nodesResponse.json() as Array<{ id: string; title: string; kind: string }>;
  const retrievalPages = nodes.filter((item) => item.kind === "page" && /检索|引用/.test(item.title));
  expect(retrievalPages.length).toBeGreaterThanOrEqual(2);

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const createSession = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  const sessionResponse = await createSession;
  expect(sessionResponse.status()).toBe(201);
  const session = await sessionResponse.json() as { id: string };
  await expect(panel.getByLabel("Agent 模式")).toBeEnabled();
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");

  const naturalRequest = "请简要判断关于检索和引用的笔记是否相关，推荐一个统一标签，引用原文说明依据，并等待我审核后再应用。";
  await panel.getByLabel("发送给 Agent").fill(naturalRequest);
  const runResponse = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await runResponse).status()).toBe(200);

  const review = panel.getByRole("region", { name: "整理方案" });
  await expect(review).toBeVisible({ timeout: 180_000 });
  await expect(review).toContainText("仅在你确认后更改知识库");
  await review.locator("summary").click();
  const citation = panel.getByRole("button", { name: "查看引用 1" });
  await expect(citation).toBeVisible();
  await citation.click();
  const citationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(citationDetails).toBeVisible();
  await expect(citationDetails).toContainText(/检索索引与版本|引用来源的定位/);
  await expect(citationDetails).toContainText(/不可变正文版本|原始区块/);
  await citationDetails.getByRole("button", { name: "关闭" }).click();
  const actionRows = review.locator(".curation-action");
  const actionCount = await actionRows.count();
  expect(actionCount).toBeGreaterThan(0);
  const proposedTargets: Array<{ id: string; title: string; tag: string }> = [];
  for (let index = 0; index < actionCount; index += 1) {
    const actionRow = actionRows.nth(index);
    await expect(actionRow).toHaveClass(/is-pending/);
    const actionText = await actionRow.innerText();
    const targetTitle = actionText.split(" · ")[0];
    const tagMatch = actionText.match(/添加标签「([^」]+)」/);
    expect(tagMatch).not.toBeNull();
    expect(targetTitle).toMatch(/检索|引用/);
    const target = retrievalPages.find((item) => item.title === targetTitle);
    expect(target).toBeDefined();
    const selectedBefore = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${target!.id}/tags`, { headers });
    expect(selectedBefore.status()).toBe(200);
    expect(await selectedBefore.json()).toEqual([]);
    proposedTargets.push({ id: target!.id, title: targetTitle, tag: tagMatch![1] });
  }
  await page.screenshot({ path: testInfo.outputPath("curator-live-plan-pending.png"), fullPage: true });

  for (let index = 0; index < actionCount; index += 1) {
    await review.getByRole("checkbox").nth(index).check();
  }
  const confirmSelected = review.getByRole("button", { name: `确认所选（${actionCount}）` });
  await expect(confirmSelected).toBeEnabled();
  await confirmSelected.click();
  for (let index = 0; index < actionCount; index += 1) {
    await expect(actionRows.nth(index)).toContainText("已执行", { timeout: 30_000 });
  }
  for (const target of proposedTargets) {
    const savedTags = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${target.id}/tags`, { headers });
    expect(savedTags.status()).toBe(200);
    expect(await savedTags.json()).toContainEqual(expect.objectContaining({ name: target.tag }));
  }

  await page.reload({ waitUntil: "domcontentloaded" });
  const restoredReview = page.getByRole("region", { name: "Agent 面板" }).getByRole("region", { name: "整理方案" });
  await expect(restoredReview).toBeVisible({ timeout: 30_000 });
  await restoredReview.locator("summary").click();
  await expect(restoredReview).toContainText("已执行");
  const stored = await page.request.get(`${api}/workspaces/${workspace.id}/sessions/${session.id}/curation-plans`, { headers });
  expect(stored.status()).toBe(200);
  expect(await stored.json()).toEqual([expect.objectContaining({
    status: "completed", actions: Array.from({ length: actionCount }, () =>
      expect.objectContaining({ status: "applied", operation: null })),
  })]);
  await page.screenshot({ path: testInfo.outputPath("curator-live-plan-after-refresh.png"), fullPage: true });
  expect(pageErrors).toEqual([]);
});

test("real Curator proposes and applies classification and tags only after confirmation", async ({ page }, testInfo) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const headers = { Authorization: `Bearer ${token}` };
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const api = `${new URL(page.url()).origin}/api`;
  const workspace = await (await page.request.post(`${api}/workspaces/default`, { headers })).json() as { id: string };
  for (const title of ["技术知识", "生活记录"]) {
    expect((await page.request.post(`${api}/workspaces/${workspace.id}/nodes`, {
      headers, data: { kind: "folder", title },
    })).status()).toBe(201);
  }
  await page.reload();
  const before = await (await page.request.get(`${api}/workspaces/${workspace.id}/nodes`, { headers })).json();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  const session = await (await created).json() as { id: string };
  await expect(panel.getByLabel("Agent 模式")).toBeEnabled();
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");
  await panel.getByLabel("发送给 Agent").fill("帮我重新分类这些笔记，并补充合适的标签。");
  const preparation = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/runs/research/prepare"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  await preparation;
  const planChoice = panel.getByRole("button", { name: "确认并研究" });
  const direct = panel.getByRole("button", { name: "直接执行" });
  const running = panel.getByRole("button", { name: "取消运行" });
  await expect(planChoice.or(direct).or(running).first()).toBeVisible({ timeout: 60_000 });
  if (await planChoice.isVisible()) await planChoice.click();
  else if (await direct.isVisible()) await direct.click();
  await expect(running).toBeHidden({ timeout: 180_000 });
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成");
  const review = panel.getByRole("region", { name: "整理方案" });
  await expect(review).toBeVisible();
  await review.locator("summary").click();
  const endpoint = `${api}/workspaces/${workspace.id}/sessions/${session.id}/curation-plans`;
  const plans = await (await page.request.get(endpoint, { headers })).json() as Array<{
    actions: Array<{ id: string; action_type: string; target_id: string; operation: Record<string, unknown>; status: string }>;
  }>;
  const actions = plans.flatMap((plan) => plan.actions).filter((action) => action.status === "pending");
  expect(actions.some((action) => action.action_type === "set_tag")).toBeTruthy();
  expect(actions.some((action) => action.action_type === "move_node")).toBeTruthy();
  expect(await (await page.request.get(`${api}/workspaces/${workspace.id}/nodes`, { headers })).json()).toEqual(before);
  for (const checkbox of await review.getByRole("checkbox").all()) await checkbox.check();
  await page.screenshot({ path: testInfo.outputPath("classification-before-confirm.png"), fullPage: true });
  await review.getByRole("button", { name: /确认所选/ }).click();
  await expect.poll(async () => (await (await page.request.get(endpoint, { headers })).json())
    .flatMap((plan: { actions: Array<{ status: string }> }) => plan.actions)
    .filter((action: { status: string }) => action.status === "pending").length, { timeout: 30_000 }).toBe(0);
  const after = await (await page.request.get(`${api}/workspaces/${workspace.id}/nodes`, { headers })).json();
  expect(after).not.toEqual(before);
  const results = (await (await page.request.get(endpoint, { headers })).json())
    .flatMap((plan: { actions: Array<{ status: string }> }) => plan.actions);
  expect(results.every((action: { status: string }) => action.status === "applied")).toBeTruthy();
  for (const action of actions.filter((item) => item.action_type === "move_node")) {
    expect(after).toContainEqual(expect.objectContaining({ id: action.target_id, parent_id: action.operation.parent_id }));
  }
  for (const action of actions.filter((item) => item.action_type === "set_tag" && item.operation.present)) {
    const tags = await (await page.request.get(`${api}/workspaces/${workspace.id}/pages/${action.target_id}/tags`, { headers })).json();
    expect(tags).toContainEqual(expect.objectContaining({ name: action.operation.tag_name }));
  }
  await page.reload();
  await expect(panel.getByRole("region", { name: "整理方案" })).toBeVisible();
  await expect.poll(async () => (await (await page.request.get(endpoint, { headers })).json())
    .flatMap((plan: { actions: Array<{ status: string }> }) => plan.actions)
    .every((action: { status: string }) => action.status === "applied")).toBeTruthy();
});
