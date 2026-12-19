import { expect, test } from "@playwright/test";

test("real API Research Run persists an exact external citation and deletion keeps an unavailable anchor", async ({ page }) => {
  test.setTimeout(90_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN ?? "";
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await created).status()).toBe(201);
  await panel.getByLabel("Agent 模式").selectOption("research");
  await expect(panel.getByLabel("联网搜索公开网页")).toBeChecked();

  await panel.getByLabel("发送给 Agent").fill("直接回答：请搜索公开网页并引用逐字证据。");
  const runResponse = page.waitForResponse((response) => response.url().includes("/runs/stream")
    && response.request().method() === "POST");
  await panel.getByRole("button", { name: "发送消息" }).click();
  const response = await runResponse;
  expect(response.status()).toBe(200);
  const ids = new URL(response.url()).pathname.match(
    /\/workspaces\/([^/]+)\/sessions\/([^/]+)\/runs\/stream$/);
  expect(ids, `Unexpected Runtime path: ${response.url()}`).not.toBeNull();
  // Use the API origin that served this test so isolated port-shift runs remain self-contained.
  const apiOrigin = new URL(response.url()).origin;
  const api = `${apiOrigin}/api/workspaces/${ids![1]}/sessions/${ids![2]}`;
  const headers = { Authorization: `Bearer ${token}` };
  let runStatusResponse;
  let runStatus: { status: string; terminal_code: string | null } | undefined;
  await expect.poll(async () => {
    runStatusResponse = await page.request.get(`${api}/runs/current`, { headers });
    if (!runStatusResponse.ok()) return "request-failed";
    runStatus = await runStatusResponse.json() as { status: string; terminal_code: string | null };
    return runStatus.status;
  }, { timeout: 60_000, intervals: [100, 250, 500, 1_000] }).toMatch(/succeeded|failed|cancelled/);
  expect(runStatusResponse).toBeTruthy();
  expect(runStatus!.status, `Run failed with terminal code ${runStatus!.terminal_code}`).toBe("succeeded");
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 10_000 });
  // Research may issue more than one search while iterating; assert that web search
  // happened, then keep the exact read/citation checks below as the evidence contract.
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "搜索公开网页" }).first()).toBeVisible();
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取公开网页" })).toHaveCount(1);
  await expect(panel).toContainText("公开页面支持该研究结论。");
  await expect(panel).not.toContainText("仅为未验证搜索线索");

  const historyResponse = await page.request.get(`${api}/history`, { headers });
  expect(historyResponse.ok()).toBeTruthy();
  const history = await historyResponse.json() as { messages: Array<{ citations: Array<{
    citation_id: string; external_source_ids: string[];
  }> }> };
  const citation = history.messages.flatMap((message) => message.citations).find((item) => item.external_source_ids.length);
  expect(citation).toBeDefined();
  const citationUrl = `${api}/citations/${citation!.citation_id}`;
  const resolvedResponse = await page.request.get(citationUrl, { headers });
  expect(resolvedResponse.ok()).toBeTruthy();
  const resolved = await resolvedResponse.json() as { status: string; external_sources: Array<{
    id: string; url: string; excerpts: Array<{ quote: string }>;
  }> };
  expect(resolved.status).toBe("available");
  expect(resolved.external_sources[0].url).toBe("https://public.example.test/research");
  expect(resolved.external_sources[0].excerpts[0].quote).toBe("RSA02_EXTERNAL_READ_QUOTE");

  // The report is previewed and created as a new Page in an explicit Folder;
  // cancelling the preview must not issue a write request.
  await page.getByRole("button", { name: "新建文件夹", exact: true }).click();
  await page.getByLabel("名称", { exact: true }).fill("Research reports");
  const [folderResponse] = await Promise.all([
    page.waitForResponse((item) => new URL(item.url()).pathname.endsWith("/nodes")
      && item.request().method() === "POST"),
    page.getByRole("button", { name: "创建", exact: true }).click(),
  ]);
  expect(folderResponse.status()).toBe(201);
  const folder = await folderResponse.json() as { id: string };
  await panel.locator(".agent-history-message.assistant").last()
    .getByRole("button", { name: "查看完整研究报告" }).click();
  const reportHost = page.getByRole("region", { name: "工作区产物" });
  const reportSave = reportHost.locator(".research-save");
  await reportSave.getByRole("button", { name: "保存为笔记" }).click();
  const preview = reportHost.getByRole("dialog", { name: "预览并保存研究报告" });
  await expect(preview.getByRole("link", { name: "隔离网页证据" })).toHaveAttribute(
    "href", "https://public.example.test/research");
  let saveWrites = 0;
  const countSaveWrites = (request: import("@playwright/test").Request) => {
    if (request.method() === "POST" && request.url().endsWith("/research-reports")) saveWrites++;
  };
  page.on("request", countSaveWrites);
  await preview.getByRole("button", { name: "取消", exact: true }).click();
  expect(saveWrites).toBe(0);
  page.off("request", countSaveWrites);

  await reportSave.getByRole("button", { name: "保存为笔记" }).click();
  const saveDialog = reportHost.getByRole("dialog", { name: "预览并保存研究报告" });
  await saveDialog.getByLabel("研究报告标题").fill("公开网页研究简报");
  await saveDialog.getByLabel("研究报告保存位置").selectOption(folder.id);
  const saveResponse = page.waitForResponse((item) => item.request().method() === "POST"
    && item.url().endsWith("/research-reports"));
  await saveDialog.getByRole("button", { name: "确认创建页面" }).click();
  const createdReportResponse = await saveResponse;
  expect(createdReportResponse.status()).toBe(201);
  const saveRequest = createdReportResponse.request().postDataJSON() as {
    request_id: string; turn_id: string; title: string; destination_folder_id: string;
  };
  const savedReport = await createdReportResponse.json() as {
    page_id: string; title: string; parent_id: string; idempotent_replay: boolean;
  };
  expect(savedReport).toMatchObject({ title: "公开网页研究简报", parent_id: folder.id, idempotent_replay: false });
  const savedPageResponse = await page.request.get(
    `${apiOrigin}/api/workspaces/${ids![1]}/pages/${savedReport.page_id}`, { headers });
  expect(savedPageResponse.ok()).toBeTruthy();
  const savedPage = await savedPageResponse.json() as { blocks: Array<{ content: Array<Record<string, unknown>> }> };
  expect(JSON.stringify(savedPage.blocks)).toContain("公开页面支持该研究结论。");
  expect(JSON.stringify(savedPage.blocks)).toContain("https://public.example.test/research");
  expect(JSON.stringify(savedPage.blocks)).toContain("隔离网页证据");
  const replayResponse = await page.request.post(`${api}/research-reports`, { headers, data: saveRequest });
  expect(replayResponse.status()).toBe(201);
  expect(await replayResponse.json()).toMatchObject({ page_id: savedReport.page_id, idempotent_replay: true });
  await page.reload();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  await page.getByRole("button", { name: "展开 Research reports" }).click();
  await expect(page.locator(`[data-node-id="${savedReport.page_id}"]`)).toContainText("公开网页研究简报");

  await panel.getByRole("button", { name: "查看引用 1" }).click();
  const details = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(details).toContainText("隔离网页证据");
  await expect(details).toContainText("RSA02_EXTERNAL_READ_QUOTE");
  await details.getByRole("button", { name: "删除此来源" }).click();
  const confirmation = details.getByRole("group", { name: "确认删除来源" });
  await expect(confirmation).toContainText("历史引用仍保留为不可用标记");
  await confirmation.getByRole("button", { name: "取消" }).click();
  await expect(details.getByRole("link", { name: "打开原始网页" })).toBeVisible();
  await details.getByRole("button", { name: "删除此来源" }).click();
  const deleted = page.waitForResponse((item) => item.request().method() === "DELETE"
    && item.url().includes(`/external-sources/${resolved.external_sources[0].id}`));
  await details.getByRole("button", { name: "确认删除" }).click();
  expect((await deleted).status()).toBe(204);
  await expect(details).toContainText("来源已回收、删除或撤权，无法读取。");
  await expect(details).not.toContainText("RSA02_EXTERNAL_READ_QUOTE");
  const unavailableResponse = await page.request.get(citationUrl, { headers });
  expect(unavailableResponse.ok()).toBeTruthy();
  const unavailable = await unavailableResponse.json() as { status: string; external_sources: unknown[]; citation: unknown };
  expect(unavailable).toMatchObject({ status: "unavailable", external_sources: [], citation: null });
  const retainedReport = await page.request.get(
    `${apiOrigin}/api/workspaces/${ids![1]}/pages/${savedReport.page_id}`, { headers });
  expect(retainedReport.ok()).toBeTruthy();
  expect(JSON.stringify(await retainedReport.json())).toContain("https://public.example.test/research");

  await page.reload();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  const restoredPanel = page.getByRole("region", { name: "Agent 面板" });
  await expect(restoredPanel.getByRole("button", { name: "查看引用 1" })).toBeVisible();
  await restoredPanel.getByRole("button", { name: "查看引用 1" }).click();
  await expect(page.getByRole("dialog", { name: "引用来源详情" }))
    .toContainText("来源已回收、删除或撤权，无法读取。");
  expect(errors).toEqual([]);
});
