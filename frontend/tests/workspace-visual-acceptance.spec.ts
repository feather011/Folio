import { expect, test } from "@playwright/test";

test("captures the redesigned workspace states against an isolated real API", async ({ page }, info) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1920, height: 1080 });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");

  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "从一页开始，慢慢建成你的知识库" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();
  await page.screenshot({ path: info.outputPath("workspace-empty.png"), fullPage: false });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: info.outputPath("workspace-empty-1440x900.png"), fullPage: false });

  const panel = page.getByRole("region", { name: "Agent 面板" });
  await expect(panel.getByText(/开始一个新会话|围绕你的资料提问/)).toBeVisible();
  await page.screenshot({ path: info.outputPath("agent-empty.png"), fullPage: false });
  const sessionCreated = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/sessions"));
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await sessionCreated).status()).toBe(201);
  const composerShell = panel.locator(".agent-composer-shell");
  await expect(composerShell).toBeVisible();
  await expect(composerShell.getByLabel("添加本次运行资料")).toBeVisible();
  await expect(composerShell.getByLabel("Agent 模式")).toBeVisible();
  await expect(composerShell.getByLabel("发送给 Agent")).toBeVisible();
  const composerBounds = await composerShell.boundingBox();
  const panelBounds = await panel.boundingBox();
  expect(composerBounds && panelBounds && composerBounds.width <= panelBounds.width - 16,
    "the scope, mode and input controls should read as one inset composer surface").toBeTruthy();
  expect(await composerShell.evaluate((element) => element.scrollWidth <= element.clientWidth),
    "composer controls should not overflow their shared surface").toBe(true);
  await page.screenshot({ path: info.outputPath("final-02.1-agent-composer-1440x900.png"), fullPage: false });
  await panel.getByLabel("发送给 Agent").fill("你好，请简单介绍你能如何帮助我整理文档。");
  const runStarted = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await runStarted).status()).toBe(200);
  const history = panel.getByRole("region", { name: "会话历史" });
  await expect(history).toContainText("隔离的 Folio Runtime 已完成这次运行。");
  await page.screenshot({ path: info.outputPath("agent-conversation.png"), fullPage: false });
  for (let turn = 1; turn <= 4; turn++) {
    await panel.getByLabel("发送给 Agent").fill(`补充一条短记录 ${turn}：${"用于验证历史滚动保持。".repeat(18)}`);
    const nextRun = page.waitForResponse((response) => response.request().method() === "POST"
      && new URL(response.url()).pathname.endsWith("/runs/stream"));
    await panel.getByRole("button", { name: "发送消息" }).click();
    expect((await nextRun).status()).toBe(200);
    await expect(history.locator(".agent-history-message")).toHaveCount((turn + 1) * 2);
  }
  const transcript = panel.locator(".agent-history-transcript");
  const oldPosition = await transcript.evaluate((element) => {
    element.scrollTop = 0;
    return element.scrollHeight - element.clientHeight;
  });
  expect(oldPosition, "conversation must have a real scrollable history before testing anchor preservation").toBeGreaterThan(0);
  await panel.getByLabel("发送给 Agent").fill("追加一轮内容，但保持我正在查看的历史位置。");
  const finalRun = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await finalRun).status()).toBe(200);
  await expect(history.locator(".agent-history-message")).toHaveCount(12);
  await expect.poll(() => transcript.evaluate((element) => element.scrollTop)).toBeLessThan(8);
  await panel.getByLabel("Agent 模式").selectOption("editing");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("agent-editing-mode.png"), fullPage: false });

  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.getByLabel("知识库导航").getByRole("button", { name: "新建页面", exact: true }).click();
  await page.getByLabel("名称", { exact: true }).fill("视觉验收页面");
  await page.getByRole("button", { name: "创建", exact: true }).click();
  const pageNode = page.locator('[data-node-id] .tree-node', { hasText: "视觉验收页面" }).first();
  await expect(pageNode).toBeVisible();
  await pageNode.click();
  const editor = page.getByRole("textbox", { name: "页面正文" });
  await expect(editor).toBeVisible();
  await expect(editor).toHaveAttribute("contenteditable", "false");
  await page.screenshot({ path: info.outputPath("document-reading.png"), fullPage: false });

  await page.getByRole("button", { name: "编辑页面" }).click();
  await expect(editor).toBeEditable();
  await editor.fill("未保存的本地草稿，用于验证打开产物时文档不会被卸载。");
  await expect(page.getByText("草稿已保存在本机", { exact: true })).toBeVisible();
  const mountedEditor = page.locator(".page-editor [contenteditable='true']");
  await page.screenshot({ path: info.outputPath("document-editing.png"), fullPage: false });

  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  const artifactRail = panel.locator(".agent-artifact-rail");
  await artifactRail.locator("summary").click();
  await panel.getByRole("button", { name: "打开知识关系地图" }).click();
  const mapHost = page.getByRole("region", { name: "工作区产物" });
  await expect(mapHost).toHaveAttribute("data-artifact-kind", "relationship-map");
  await expect(mapHost.locator(".curator-relationship-map").getByRole("region", { name: "页面列表" }))
    .toContainText("视觉验收页面");
  await page.screenshot({ path: info.outputPath("artifact-curator-relationship-map.png"), fullPage: false });
  await expect(mountedEditor).toContainText("未保存的本地草稿，用于验证打开产物时文档不会被卸载。");
  await page.setViewportSize({ width: 900, height: 700 });
  await expect(mapHost).toBeVisible();
  await expect(mountedEditor).toContainText("未保存的本地草稿，用于验证打开产物时文档不会被卸载。");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expect(mapHost).toBeVisible();
  await mapHost.getByRole("button", { name: "关闭产物" }).click();
  await expect(editor).toBeVisible();
  await expect(editor).toContainText("未保存的本地草稿，用于验证打开产物时文档不会被卸载。");

  const divider = page.getByRole("separator", { name: "调整 Agent 面板宽度" });
  const startingWidth = Number(await divider.getAttribute("aria-valuenow"));
  await divider.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(divider).toHaveAttribute("aria-valuenow", String(startingWidth + 24));
  await page.getByRole("button", { name: "收起 Agent 面板" }).click();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeHidden();
  await page.getByRole("button", { name: "打开 Agent" }).click();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();

  for (const viewport of [
    { width: 900, height: 700, name: "900x700" },
    { width: 640, height: 800, name: "640x800" },
    { width: 390, height: 844, name: "390x844" },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await expect(page.getByRole("button", { name: "打开导航" })).toBeVisible();
    const narrowOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(narrowOverflow, `${viewport.name} workbench should not overflow horizontally`).toBe(false);
    await page.screenshot({ path: info.outputPath(`narrow-workspace-${viewport.name}.png`), fullPage: false });
    await page.getByRole("button", { name: "打开导航" }).click();
    await expect(page.getByLabel("知识库导航")).toBeVisible();
    await page.screenshot({ path: info.outputPath(`narrow-navigation-${viewport.name}.png`), fullPage: false });
    await page.locator(".workspace-navigation-scrim").click({ position: { x: viewport.width - 4, y: viewport.height / 2 } });
    await expect(page.getByLabel("知识库导航")).toBeHidden();
    await page.getByRole("button", { name: "Agent", exact: true }).click();
    await expect(panel.getByLabel("发送给 Agent")).toBeVisible();
    await expect(panel.locator(".agent-composer-shell")).toBeVisible();
    expect(await panel.locator(".agent-composer-shell").evaluate((element) =>
      element.scrollWidth <= element.clientWidth), `${viewport.name} composer must not overflow horizontally`).toBe(true);
    await page.screenshot({ path: info.outputPath(`narrow-agent-${viewport.name}.png`), fullPage: false });
    await panel.getByRole("button", { name: "返回知识库" }).click();
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(panel.locator(".agent-composer-shell")).toBeVisible();
  await page.screenshot({ path: info.outputPath("final-02.1-agent-composer-1280x720.png"), fullPage: false });
  await page.screenshot({ path: info.outputPath("document-editing-1280x720.png"), fullPage: false });

  expect(errors).toEqual([]);
});
