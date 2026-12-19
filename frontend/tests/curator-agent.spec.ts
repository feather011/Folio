import { expect, test } from "@playwright/test";

test.setTimeout(90_000);

test("Curator renders an API-backed read-only inspection report and opens a source Page", async ({ page }, info) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const pageErrors: string[] = [];
  const failedRequests: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("requestfailed", (request) => failedRequests.push(
    `${request.failure()?.errorText ?? "unknown"} ${request.method()} ${request.url()}`,
  ));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();

  // Use the isolated real Workspace API for deterministic source data. The Run,
  // tool call, report event, and source navigation below go through the browser UI.
  const api = `${new URL(page.url()).origin}/api`;
  const headers = { Authorization: `Bearer ${token}` };
  const workspaceResponse = await page.request.post(`${api}/workspaces/default`, { headers });
  expect(workspaceResponse.status()).toBe(200);
  const workspace = await workspaceResponse.json() as { id: string };
  const nodeResponse = () => page.request.post(`${api}/workspaces/${workspace.id}/nodes`, { headers,
    data: { kind: "page", title: "CUR01 Repeated Page" } });
  const [firstResponse, secondResponse] = await Promise.all([nodeResponse(), nodeResponse()]);
  expect(firstResponse.status()).toBe(201);
  expect(secondResponse.status()).toBe(201);
  const first = await firstResponse.json() as { id: string };
  const second = await secondResponse.json() as { id: string };
  const blocks = [{ id: "curator-test-block", type: "paragraph", props: {}, children: [],
    content: [{ type: "text", text: "相同的测试知识正文。", styles: {} }] }];
  for (const id of [first.id, second.id]) {
    const saved = await page.request.put(`${api}/workspaces/${workspace.id}/pages/${id}`, {
      headers, data: { version: 1, blocks },
    });
    expect(saved.status()).toBe(200);
  }
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("navigation", { name: "知识库" })).toContainText("CUR01 Repeated Page");

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const sessionCreated = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await sessionCreated).status()).toBe(201);
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();

  await panel.getByLabel("发送给 Agent").fill("请巡检我的知识库，指出重复资料、缺少标签以及没有关联页面的资料。请说明依据。 ");
  const runResponse = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await runResponse).status()).toBe(200);

  const report = panel.getByRole("region", { name: "知识巡检报告" });
  const inspectionTool = panel.getByTestId("runtime-tool-activity").filter({ hasText: "巡检知识库" });
  await expect(inspectionTool).toBeVisible({ timeout: 20_000 });
  await expect(report).toHaveCount(0);
  await inspectionTool.locator("summary").click();
  await expect(report).toBeVisible({ timeout: 20_000 });
  await expect(report).toContainText("巡检完成");
  await expect(report).toContainText("正文重复候选");
  await expect(report).toContainText("未添加标签");
  await expect(report).toContainText("未建立页面链接");
  await expect(report).toContainText("2/2 篇已检查");
  await expect(report).toContainText("结构检查不代表已阅读全文或完成语义分析");
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取页面" })).toHaveCount(0);
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("结构巡检：2/2 篇", { timeout: 20_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("已交付全文：0 篇");
  const sourceButton = report.getByRole("button", { name: /打开 .*CUR01 Repeated Page，版本 2/ }).first();
  await sourceButton.click();
  const targetPreview = page.getByRole("region", { name: "工作区产物" });
  await expect(targetPreview).toHaveAttribute("data-artifact-kind", "page-preview");
  await expect(targetPreview).toContainText("CUR01 Repeated Page");
  await expect(targetPreview).toContainText("正文版本 2");
  await expect(targetPreview.getByRole("textbox", { name: "资料预览" })).toContainText("相同的测试知识正文。");
  const desktopPreviewBounds = await targetPreview.boundingBox();
  expect(desktopPreviewBounds).not.toBeNull();
  expect(desktopPreviewBounds!.x + desktopPreviewBounds!.width).toBeLessThanOrEqual(1280);
  await page.screenshot({ path: info.outputPath("artifact-curator-source-preview.png"), fullPage: false });
  await targetPreview.getByRole("button", { name: "关闭产物" }).click();

  await page.setViewportSize({ width: 700, height: 900 });
  await page.getByRole("main").getByRole("button", { name: "Agent", exact: true }).click();
  await expect(inspectionTool).toHaveAttribute("open", "");
  await sourceButton.click();
  await expect(targetPreview).toHaveAttribute("data-artifact-kind", "page-preview");
  const narrowPreviewBounds = await targetPreview.boundingBox();
  expect(narrowPreviewBounds).not.toBeNull();
  expect(narrowPreviewBounds!.x).toBeGreaterThanOrEqual(0);
  expect(narrowPreviewBounds!.x + narrowPreviewBounds!.width).toBeLessThanOrEqual(700);
  await targetPreview.getByRole("button", { name: "关闭产物" }).click();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("main").getByRole("button", { name: "Agent", exact: true }).click();
  await expect(inspectionTool).toHaveAttribute("open", "");
  await sourceButton.click();
  await expect(targetPreview).toHaveAttribute("data-artifact-kind", "page-preview");
  const mobilePreviewBounds = await targetPreview.boundingBox();
  expect(mobilePreviewBounds).not.toBeNull();
  expect(mobilePreviewBounds!.x).toBeGreaterThanOrEqual(0);
  expect(mobilePreviewBounds!.width).toBeGreaterThanOrEqual(360);
  await targetPreview.getByRole("button", { name: "关闭产物" }).click();
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(inspectionTool).toHaveAttribute("open", "");
  await sourceButton.click();
  await expect(targetPreview).toHaveAttribute("data-artifact-kind", "page-preview");
  await targetPreview.getByRole("button", { name: "在文档区打开" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "CUR01 Repeated Page" })).toBeVisible();

  // Inspection is read-only: both API-backed source revisions remain unchanged.
  for (const id of [first.id, second.id]) {
    const current = await page.request.get(`${api}/workspaces/${workspace.id}/pages/${id}`, { headers });
    expect(current.status()).toBe(200);
    expect((await current.json()).version).toBe(2);
  }
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("region", { name: "会话历史" })).toContainText("结构巡检：2/2 篇");
  expect(pageErrors).toEqual([]);
  // The streaming client and query layer abort superseded requests during Run
  // completion/source navigation. Those cancellations are expected; real HTTP
  // failures and browser exceptions still fail this assertion.
  expect(failedRequests.filter((failure) => !failure.startsWith("net::ERR_ABORTED "))).toEqual([]);
});
