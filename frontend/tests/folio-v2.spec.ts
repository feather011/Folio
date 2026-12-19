import { expect, test } from "@playwright/test";

async function workspaceAction(page: import("@playwright/test").Page, label: string) {
  await page.locator(".workspace-more-menu > summary").click();
  await page.getByRole("menuitem", { name: label, exact: true }).click();
}

test("Workspace Session runs against the real API with default and @-restricted scope", async ({ page }) => {
  test.setTimeout(90_000);
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();
  await expect(page.getByText("Context Workspace", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "会话历史" })).toContainText("迁移前的回答");

  await page.getByRole("button", { name: "新建文件夹", exact: true }).click();
  await page.getByLabel("名称", { exact: true }).fill("V2 Scope Folder");
  const [folderResponse] = await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname.endsWith("/nodes")
      && response.request().method() === "POST"),
    page.getByRole("button", { name: "创建", exact: true }).click(),
  ]);
  expect(folderResponse.status()).toBe(201);
  const folder = await folderResponse.json() as { id: string };
  const folderRow = page.locator(`[data-node-id="${folder.id}"] > .knowledge-row`);
  await folderRow.locator(".tree-node").click();
  await workspaceAction(page, "新建子页面");
  await page.getByLabel("名称", { exact: true }).fill("V2 Scope Page");
  const [pageResponse] = await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname.endsWith("/nodes")
      && response.request().method() === "POST"),
    page.getByRole("button", { name: "创建", exact: true }).click(),
  ]);
  expect(pageResponse.status()).toBe(201);
  const childPage = await pageResponse.json() as { id: string };
  await page.locator(`[data-node-id="${childPage.id}"] > .knowledge-row .tree-node`).click();
  await page.getByRole("button", { name: "编辑页面" }).click();
  await page.getByRole("textbox", { name: "页面正文" }).click();
  await page.keyboard.insertText("V2 session changes preserve this draft");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await page.getByRole("button", { name: "完成阅读" }).click();
  await expect(page.getByRole("button", { name: "编辑页面" })).toBeVisible();
  await page.getByRole("button", { name: "编辑页面" }).click();
  await expect(page.getByRole("textbox", { name: "页面正文" })).toContainText("V2 session changes preserve this draft");

  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.getByRole("button", { name: "新建会话" }).click();
  const sessionResponse = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  const session = await sessionResponse;
  expect(session.status()).toBe(201);
  const firstSession = await session.json() as { id: string };
  await expect(panel.locator(".agent-current-title")).toHaveText("新会话");
  await panel.locator(".agent-more-menu > summary").click();
  await panel.getByLabel("会话名称").fill("第一条会话");
  await panel.getByRole("button", { name: "保存名称" }).click();
  await panel.getByRole("button", { name: "新建会话" }).click();
  await panel.locator(".agent-history-switcher > summary").click();
  await panel.locator(".agent-history-menu").getByRole("button", { name: "第一条会话" }).click();
  await expect(panel.locator(".agent-current-title")).toHaveText("第一条会话");
  await panel.locator(".agent-more-menu > summary").click();
  await panel.locator(".agent-settings-details > summary").click();
  await panel.getByLabel("会话目标").fill("V2 browser acceptance goal");
  await panel.getByLabel("会话指令").fill("Keep this configuration across reloads.");
  const configurationResponse = page.waitForResponse((response) => response.request().method() === "PATCH"
    && new URL(response.url()).pathname.endsWith(`/sessions/${firstSession.id}`));
  await panel.getByRole("button", { name: "保存设置" }).click();
  expect((await configurationResponse).status()).toBe(200);
  await expect(panel.getByText("目标与指令已保存；已创建的 Run 快照不会改变。", { exact: true })).toBeVisible();
  const modeResponse = page.waitForResponse((response) => response.request().method() === "PUT"
    && new URL(response.url()).pathname.endsWith("/mode"));
  await panel.getByLabel("Agent 模式").selectOption("editing");
  expect((await modeResponse).status()).toBe(200);
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "收起 Agent 面板" }).click();
  await expect(page.getByRole("region", { name: "Agent 工作区面板" })).toHaveCount(0);
  await page.getByRole("button", { name: "打开 Agent" }).click();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("V2 Scope Page");
  await expect(page.getByRole("textbox", { name: "页面正文" })).toContainText("V2 session changes preserve this draft");

  // The V2 editor draft is deliberately preserved across Session switching,
  // and a Run cannot start until the user saves or explicitly discards it.
  const composer = panel.getByLabel("发送给 Agent");
  await expect(panel.getByRole("button", { name: "发送消息" })).toBeDisabled();
  const savedPage = page.waitForResponse((response) => response.request().method() === "PUT"
    && new URL(response.url()).pathname.endsWith(`/pages/${childPage.id}`));
  await page.getByRole("button", { name: "保存正文" }).click();
  expect((await savedPage).status()).toBe(200);
  const savedPageUrl = (await savedPage).url();
  await expect(page.getByRole("button", { name: "保存正文" })).toBeDisabled();

  const scope = panel.getByLabel("本次编辑范围");
  await scope.selectOption("create");
  await expect(scope).toHaveValue("create");
  await scope.selectOption("whole");
  const submitRun = async (prompt: string, expectedScope: string, expectedMentions: { node_id: string; kind: string }[]) => {
    await composer.fill(prompt);
    await expect(panel.getByRole("button", { name: "发送消息" })).toBeEnabled();
    const runResponsePromise = page.waitForResponse((response) => response.request().method() === "POST"
      && new URL(response.url()).pathname.endsWith("/runs/stream"));
    const runRequestPromise = page.waitForRequest((request) => request.method() === "POST"
      && new URL(request.url()).pathname.endsWith("/runs/stream"));
    await panel.getByRole("button", { name: "发送消息" }).click();
    const [runResponse, runRequest] = await Promise.all([runResponsePromise, runRequestPromise]);
    expect(runResponse.status()).toBe(200);
    expect(runRequest.postDataJSON()).toMatchObject({ mentions: expectedMentions, edit_scope: expectedScope, editable_target_page_id: childPage.id });
    // A visible streamed answer is provisional until the Run succeeds. Wait for
    // the server's terminal state before the next Run or a page reload can
    // disconnect it and correctly discard its uncommitted Turn.
    const currentUrl = runRequest.url().replace(/\/runs\/stream$/, "/runs/current");
    const auth = { Authorization: `Bearer ${token}` };
    await expect.poll(async () => {
      const response = await page.request.get(currentUrl, { headers: auth });
      expect(response.ok()).toBeTruthy();
      return ((await response.json()) as { status: string }).status;
    }, { timeout: 30_000 }).toBe("succeeded");
    await expect(panel.getByRole("region", { name: "会话历史" })).toContainText(prompt, { timeout: 20_000 });
    await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("已读取当前授权范围", { timeout: 20_000 });
  };

  await submitRun("请基于当前 Workspace 回答。", "whole", []);
  await expect(scope).not.toHaveValue("whole");
  await scope.selectOption("page_local");
  await panel.getByLabel("添加本次运行资料").selectOption(folder.id);
  await expect(panel.getByText(/本次运行只读取已选择范围/)).toBeVisible();
  await submitRun("只根据这个文件夹回答。", "page_local", [{ node_id: folder.id, kind: "folder" }]);

  // 三份候选来自同一 Revision。拒绝不改正文，接受一份后最后一份过期。
  const folderOnly = [{ node_id: folder.id, kind: "folder" }];
  for (const request of ["请润色本页措辞。", "再给我一个局部修改建议。"]) {
    await scope.selectOption("page_local");
    await submitRun(request, "page_local", folderOnly);
  }
  const stored = async () => {
    const result = await page.request.get(savedPageUrl, { headers: { Authorization: `Bearer ${token}` } });
    expect(result.ok()).toBeTruthy();
    return await result.json();
  };
  const before = await stored();
  expect(JSON.stringify(before.blocks)).toContain("preserve this draft");
  const openMenu = panel.locator(".agent-more-menu[open] > summary");
  if (await openMenu.isVisible()) await openMenu.click();
  await panel.locator(".agent-artifact-rail > summary").click();
  const pending = panel.getByRole("button", { name: /查看提案.*待审核/ });
  await expect(pending).toHaveCount(3);
  await pending.first().click();
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "拒绝提案" }).click();
  await expect(pending).toHaveCount(2);
  expect(await stored()).toEqual(before);
  await page.getByLabel("关闭产物").click();
  await pending.first().click();
  await page.getByRole("button", { name: "接受整份提案" }).click();
  await expect(pending).toHaveCount(1);
  const after = await stored();
  expect(after.version).toBe(before.version + 1);
  expect(after.blocks[0].id).toBe(before.blocks[0].id);
  expect(JSON.stringify(after.blocks)).toContain("V2 session changes retain the original");
  if (await page.getByLabel("关闭产物").isVisible()) await page.getByLabel("关闭产物").click();
  await pending.first().click();
  await expect(page.getByText(/目标正文已更新/)).toBeVisible();
  await expect(page.getByRole("button", { name: "接受整份提案" })).toBeDisabled();
  await page.reload();
  expect((await stored()).blocks).toEqual(after.blocks);
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await expect(page.getByLabel("Agent 模式")).toHaveValue("editing");
  await expect(restored.getByLabel("会话目标")).toHaveValue("V2 browser acceptance goal");
  await expect(restored.getByLabel("会话指令")).toHaveValue("Keep this configuration across reloads.");
  await expect(restored.getByRole("region", { name: "会话历史" })).toContainText("请基于当前 Workspace 回答。");
  await expect(restored.getByRole("region", { name: "会话历史" })).toContainText("只根据这个文件夹回答。");
  expect(errors).toEqual([]);
});
