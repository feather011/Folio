import { expect, test, type Page } from "@playwright/test";

async function openSession(page: Page, name: string) {
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await created).status()).toBe(201);
  const renamed = page.waitForResponse((response) => response.request().method() === "PATCH"
    && /\/api\/workspaces\/[^/]+\/sessions\/[^/]+$/.test(new URL(response.url()).pathname));
  await panel.locator(".agent-more-menu > summary").click();
  await panel.getByLabel("会话名称").fill(name);
  await panel.getByRole("button", { name: "保存名称" }).click();
  expect((await renamed).ok()).toBeTruthy();
  await panel.locator(".agent-more-menu > summary").click();
  await expect(panel.getByRole("region", { name: "Agent 运行面板" })).toBeVisible();
  return panel;
}

async function expectResearchProgress(panel: import("@playwright/test").Locator, text: string) {
  const progress = panel.locator("details.research-activity");
  await expect(progress).toBeVisible();
  if (!(await progress.evaluate((element) => (element as HTMLDetailsElement).open))) {
    await progress.locator("summary").click();
  }
  await expect(progress).toContainText(text);
}

test("ordinary research uses real API and displays a validated inline citation", async ({ page }) => {
  const panel = await openSession(page, "Ordinary Research");
  await expect(panel.getByLabel("深度研究")).not.toBeChecked();
  await panel.getByLabel("发送给 Agent").fill("索引如何保持一致？");
  await panel.getByRole("button", { name: "发送消息" }).click();
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toHaveCount(0);
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("原子激活");
  await panel.getByRole('button', { name: '查看引用 1', exact: true }).first().click();
  const source = page.getByRole('dialog', { name: '引用来源详情' });
  await expect(source).toContainText('Revision');
  const [sourceBox, panelBox] = await Promise.all([source.boundingBox(), panel.boundingBox()]);
  expect(sourceBox!.x + sourceBox!.width).toBeLessThan(panelBox!.x);
  await page.keyboard.press('Escape');
  await expect(source).toBeHidden();
});

test("shows a collapsed failure reason and restores the diagnostics after refresh", async ({ page }) => {
  const panel = await openSession(page, "Citation failure details");
  const runId = "81174710-40bc-4c86-b6d0-4e55dcffeaf7";
  const message = "回答缺少可验证的引用，未能保存。";
  let submitted = false;
  await page.route("**/runs/current", (route) => route.fulfill({ json: submitted ? {
    run_id: runId, status: "failed", terminal_code: "execution_failed",
    failure: { code: "citation_missing", stage: "output", message },
  } : null }));
  await page.route("**/runs/stream", (route) => {
    submitted = true;
    return route.fulfill({ headers: { "X-Folio-Run-Id": runId }, contentType: "application/x-ndjson",
      body: JSON.stringify({ schema_version: 1, run_id: runId, sequence: 1, type: "run-failed",
        payload: { message, failure_code: "citation_missing", failure_stage: "output" } }) + "\n" });
  });
  await panel.getByLabel("发送给 Agent").fill("请整理资料");
  await panel.getByRole("button", { name: "发送消息" }).click();
  const failure = panel.locator(".agent-run-error");
  await expect(failure.locator("summary")).toHaveText(message);
  await expect(failure.getByText(runId, { exact: true })).toBeHidden();
  await failure.locator("summary").click();
  await expect(failure.getByText("校验模型输出", { exact: true })).toBeVisible();
  await expect(failure.getByText(runId, { exact: true })).toBeVisible();
  await page.reload();
  await expect(failure.locator("summary")).toHaveText(message);
  await expect(failure.getByText(runId, { exact: true })).toBeHidden();
});

test("an upgrade suggestion does not appear as an approved plan or start another Run", async ({ page }) => {
  const panel = await openSession(page, "Research suggestion");
  let runs = 0;
  page.on("request", request => { if (request.url().endsWith("/runs/stream")) runs++; });
  await panel.getByLabel("发送给 Agent").fill("索引如何保持一致？请推荐深入方向");
  await panel.getByRole("button", { name: "发送消息" }).click();
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("可选择深度研究");
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toHaveCount(0);
  await expect(panel.getByLabel("深度研究")).not.toBeChecked();
  expect(runs).toBe(1);
});

test("reviews, edits and skips a real server-bound plan; cancellation does not admit a Run", async ({ page }, info) => {
  test.setTimeout(90_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const panel = await openSession(page, "RSA Plan");
  await panel.getByLabel("深度研究").check();
  const send = async (prompt: string) => {
    await panel.getByLabel("发送给 Agent").fill(prompt);
    await panel.getByRole("button", { name: "发送消息" }).click();
    await expect(panel.getByRole("region", { name: "研究计划审核" })).toBeVisible();
  };
  await send("请先展示计划，研究索引资料");
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toContainText("最多 12 次模型请求");
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toContainText("范围遵循本次 @ 资料设置");
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("围绕你的资料提问");
  await expect(panel.getByRole("button", { name: "确认并研究" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "跳过展示并执行" })).toBeVisible();
  await panel.getByRole("button", { name: "调整计划" }).click();
  await panel.getByLabel("研究目标", { exact: true }).fill("索引一致性比较");
  const request = page.waitForRequest((r) => r.url().endsWith("/runs/stream"));
  await page.screenshot({ path: info.outputPath("research-plan.png"), fullPage: true });
  await panel.getByRole("button", { name: "确认并研究" }).click();
  expect((await request).postDataJSON()).toMatchObject({
    prompt: "请先展示计划，研究索引资料", plan_action: "confirm", plan: { goal: "索引一致性比较" },
  });
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("原子激活");
  await expectResearchProgress(panel, "已覆盖");
  await panel.getByRole('button', { name: '查看引用 1', exact: true }).first().click();
  const source = page.getByRole('dialog', { name: '引用来源详情' });
  await expect(source).toContainText('Revision 2');
  await source.getByRole('button', { name: '关闭', exact: true }).click();
  await page.screenshot({ path: info.outputPath("research-cited-report.png"), fullPage: true });
  await page.reload();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();
  await panel.getByLabel("深度研究").check();
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("原子激活");
  await panel.locator(".agent-history-message.assistant").first()
    .getByRole("button", { name: "查看完整研究报告" }).click();
  const reopenedReport = page.getByRole("region", { name: "工作区产物" });
  await expect(reopenedReport).toHaveAttribute("data-artifact-kind", "research-report");
  await expect(reopenedReport).toContainText("原子激活");
  await page.screenshot({ path: info.outputPath("artifact-research-report.png"), fullPage: false });
  await reopenedReport.getByRole("button", { name: "关闭产物" }).click();
  await send("请先展示计划，继续研究索引");
  await panel.getByRole("button", { name: "跳过展示并执行" }).click();
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toHaveCount(0);
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  await expect(panel.getByRole('region', { name: '会话历史' })).toContainText('继续研究索引');
  const persistedMessages = panel.locator(".agent-history-message");
  await expect(persistedMessages).toHaveCount(4);
  const savedReportLauncher = panel.locator(".agent-history-message.assistant").last()
    .getByRole("button", { name: "查看完整研究报告" });
  await savedReportLauncher.click();
  const reportHost = page.getByRole("region", { name: "工作区产物" });
  await expect(reportHost).toHaveAttribute("data-artifact-kind", "research-report");
  await expect(reportHost).toContainText("索引通过事务意图和完整代次原子激活保持一致性");
  await reportHost.getByRole("button", { name: "关闭产物" }).click();
  const before = await persistedMessages.allTextContents();
  let runs = 0; const count = (r: import("@playwright/test").Request) => { if (r.url().endsWith("/runs/stream")) runs++; };
  page.on("request", count);
  await send("请先展示计划，取消这次准备");
  await panel.getByRole("button", { name: "取消计划" }).click();
  await expect(panel.getByRole("region", { name: "研究计划审核" })).toHaveCount(0);
  expect(runs).toBe(0);
  expect(await persistedMessages.allTextContents()).toEqual(before);
  page.off("request", count); expect(errors).toEqual([]);
});

test("real evidence gaps and conflicts change research outcomes and citations", async ({ page }, info) => {
  test.setTimeout(90_000);
  const panel = await openSession(page, "RSA Evidence");
  await panel.getByLabel("深度研究").check();
  await panel.getByLabel("发送给 Agent").fill("直接回答：查找缺失的量化证据");
  await panel.getByRole("button", { name: "发送消息" }).click();
  await panel.getByRole("button", { name: "确认并研究" }).click();
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("证据缺口");
  await expectResearchProgress(panel, "资料仍有缺口");
  await panel.getByLabel("发送给 Agent").fill("直接回答：分析索引资料冲突");
  await panel.getByRole("button", { name: "发送消息" }).click();
  await panel.getByRole("button", { name: "确认并研究" }).click();
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("资料冲突", { timeout: 20_000 });
  await expectResearchProgress(panel, "存在冲突");
  await page.screenshot({ path: info.outputPath("research-gaps-and-conflicts.png"), fullPage: true });
  await page.getByRole("button", { name: "新建文件夹", exact: true }).click();
  await page.getByLabel("名称", { exact: true }).fill("Research reports");
  const folderResponse = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith("/nodes")
    && r.request().method() === "POST");
  await page.getByRole("button", { name: "创建", exact: true }).click();
  const folder = await folderResponse.then((response) => response.json()) as { id: string };
  await panel.locator(".agent-history-message.assistant").last().getByRole("button", { name: "查看完整研究报告" }).click();
  const reportHost = page.getByRole("region", { name: "工作区产物" });
  const reportSave = reportHost.locator(".research-save");
  await reportSave.getByRole("button", { name: "保存为笔记" }).click();
  const preview = reportHost.getByRole("dialog", { name: "预览并保存研究报告" });
  let writes = 0;
  const countWrites = (request: import("@playwright/test").Request) => {
    if (request.url().endsWith("/runs/stream") || request.url().endsWith("/research-reports")) writes++;
  };
  page.on("request", countWrites);
  await preview.getByRole("button", { name: "取消", exact: true }).click();
  expect(writes).toBe(0);
  await reportSave.getByRole("button", { name: "保存为笔记" }).click();
  const saveDialog = reportHost.getByRole("dialog", { name: "预览并保存研究报告" });
  await saveDialog.getByLabel("研究报告标题").fill("索引研究报告");
  await saveDialog.getByLabel("研究报告保存位置").selectOption(folder.id);
  const saved = page.waitForResponse((r) => r.url().endsWith("/research-reports")
    && r.request().method() === "POST");
  await saveDialog.getByRole("button", { name: "确认创建页面" }).click();
  const response = await saved;
  expect(response.status()).toBe(201);
  const created = await response.json() as { page_id: string; parent_id: string; idempotent_replay: boolean };
  expect(created.parent_id).toBe(folder.id);
  expect(created.idempotent_replay).toBe(false);
  expect(response.request().postDataJSON()).toMatchObject({ title: "索引研究报告", destination_folder_id: folder.id });
  expect(writes).toBe(1);
  page.off("request", countWrites);
  await page.getByRole("button", { name: "展开 Research reports" }).click();
  await expect(page.locator(`[data-node-id="${created.page_id}"]`)).toContainText("索引研究报告");
  await page.screenshot({ path: info.outputPath("research-report-saved-page.png"), fullPage: true });
});

test('a plan becomes unusable after Session basis changes', async ({ page }, info) => {
  const panel = await openSession(page, 'RSA Stale');
  await panel.getByLabel('深度研究').check();
  const prepared = page.waitForResponse((response) => response.url().endsWith('/runs/research/prepare'));
  await panel.getByLabel('发送给 Agent').fill('请先展示计划，比较索引方案');
  await panel.getByRole('button', { name: '发送消息' }).click();
  await expect(panel.getByRole('region', { name: '研究计划审核' })).toBeVisible();
  const planResponse = await prepared;
  expect(planResponse.ok()).toBeTruthy();
  const plan = await planResponse.json() as { handle: string; version: number };
  const changed = page.waitForResponse((r) => r.url().endsWith('/mode') && r.request().method() === 'PUT');
  await panel.getByLabel('Agent 模式').selectOption('editing');
  expect((await changed).ok()).toBeTruthy();
  await expect(panel.getByRole('region', { name: '研究计划审核' })).toHaveCount(0);
  const denied = await page.request.post(planResponse.url().replace('/runs/research/prepare', '/runs/stream'), {
    headers: { Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN}` },
    data: { submission_id: crypto.randomUUID(), prompt: '请先展示计划，比较索引方案',
      plan_handle: plan.handle, plan_version: plan.version, plan_action: 'confirm' },
  });
  expect(denied.status()).toBe(409);
  await expect(denied.json()).resolves.toMatchObject({ detail: { code: 'plan_unavailable' } });
  await expect(panel.getByRole('region', { name: '会话历史' })).toContainText('围绕你的资料提问');
  await page.screenshot({ path: info.outputPath('research-stale-plan.png'), fullPage: true });
});
