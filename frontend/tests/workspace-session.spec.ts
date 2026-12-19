import { expect, test, type Page } from "@playwright/test";

function workspaceRequest(page: Page) {
  return page.waitForResponse((response) => new URL(response.url()).pathname === "/api/workspaces/default"
    && response.request().method() === "POST");
}

async function createSession(page: Page, base: string) {
  const responsePromise = page.waitForResponse((response) => new URL(response.url()).pathname === `${base}/sessions`
    && response.request().method() === "POST");
  await page.getByRole("region", { name: "Agent 面板" }).getByRole("button", { name: "新建会话" }).click();
  const response = await responsePromise;
  expect(response.status()).toBe(201);
  return response.json() as Promise<{ id: string; mode_id: string }>;
}

async function renameSession(page: Page, title: string, base: string) {
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.locator(".agent-more-menu > summary").click();
  await panel.getByLabel("会话名称").fill(title);
  const renamed = page.waitForResponse((response) => response.request().method() === "PATCH"
    && new URL(response.url()).pathname.startsWith(`${base}/sessions/`));
  await panel.getByRole("button", { name: "保存名称" }).click();
  expect((await renamed).ok()).toBeTruthy();
  await expect(panel.locator(".agent-current-title")).toHaveText(title);
  await panel.locator(".agent-more-menu > summary").click();
}

async function chooseSession(page: Page, title: string) {
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.locator(".agent-history-switcher > summary").click();
  // New history rows include the mode in their accessible name ("title Editing").
  await panel.locator(".agent-history-menu").getByRole("button", { name: new RegExp(`^${title}(?:\\s|$)`) }).click();
  await expect(panel.locator(".agent-current-title")).toHaveText(title);
}

test("Workspace Sessions persist independently while switching preserves the Page draft", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN ?? "";
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const workspaceResponse = workspaceRequest(page);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const workspace = await (await workspaceResponse).json() as { id: string };
  const base = `/api/workspaces/${workspace.id}`;
  const headers = { Authorization: `Bearer ${token}` };
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const first = await createSession(page, base);
  await renameSession(page, "V2 编辑会话", base);

  await panel.locator(".agent-more-menu > summary").click();
  await panel.locator(".agent-settings-details > summary").click();
  await panel.getByLabel("会话目标").fill("只处理明确选择的资料");
  await panel.getByLabel("会话指令").fill("保留原始笔记，不直接修改知识库。");
  const settings = page.waitForResponse((response) => response.request().method() === "PATCH"
    && new URL(response.url()).pathname === `${base}/sessions/${first.id}`);
  await panel.getByRole("button", { name: "保存设置" }).click();
  expect((await settings).status()).toBe(200);
  const editing = page.waitForResponse((response) => response.request().method() === "PUT"
    && new URL(response.url()).pathname === `${base}/sessions/${first.id}/mode`);
  await panel.getByLabel("Agent 模式").selectOption("editing");
  expect((await editing).status()).toBe(200);

  const note = await page.request.post(`${base}/nodes`, { headers, data: { kind: "page", title: "Session 草稿隔离页" } });
  expect(note.status()).toBe(201);
  const pageId = (await note.json()).id as string;
  await page.reload();
  await page.locator(`[data-node-id="${pageId}"] > .knowledge-row .tree-node`).click();
  await page.getByRole("button", { name: "编辑页面" }).click();
  const body = page.getByRole("textbox", { name: "页面正文" });
  await body.click();
  await page.keyboard.insertText("切换 Session 后仍保留的本机草稿");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();

  const second = await createSession(page, base);
  expect(second.mode_id).toBe("research");
  await expect(panel.locator(".agent-current-title")).toHaveText("新会话");
  await expect(body).toContainText("切换 Session 后仍保留的本机草稿");
  await chooseSession(page, "V2 编辑会话");
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("editing");
  await expect(body).toContainText("切换 Session 后仍保留的本机草稿");
  await expect(panel.getByRole("alert")).toContainText("请先在文档中保存");
  await expect(panel.getByRole("button", { name: "发送消息" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "放弃草稿并加载最新版本" })).toBeVisible();
  let discardMessage = "";
  const discardPrompt = new Promise<void>((resolve) => {
    page.once("dialog", async (dialog) => {
      discardMessage = dialog.message();
      await dialog.dismiss();
      resolve();
    });
  });
  await page.getByRole("button", { name: "放弃草稿并加载最新版本" }).click();
  await discardPrompt;
  expect(discardMessage).toContain("会丢弃编辑器中的未保存草稿");
  await expect(body).toContainText("切换 Session 后仍保留的本机草稿");

  await page.reload();
  await chooseSession(page, "V2 编辑会话");
  await panel.locator(".agent-more-menu > summary").click();
  await panel.locator(".agent-settings-details > summary").click();
  await expect(panel.getByLabel("会话目标")).toHaveValue("只处理明确选择的资料");
  await expect(panel.getByLabel("会话指令")).toHaveValue("保留原始笔记，不直接修改知识库。");
  await page.locator(`[data-node-id="${pageId}"] > .knowledge-row .tree-node`).click();
  const recovery = page.getByRole("region", { name: "本机草稿" });
  await expect(recovery).toContainText("基于版本 1");
  await recovery.getByRole("button", { name: "恢复草稿" }).click();
  await expect(body).toContainText("切换 Session 后仍保留的本机草稿");
  await expect(panel.getByRole("alert")).toContainText("请先在文档中保存");
  await expect(panel.getByRole("button", { name: "发送消息" })).toBeDisabled();
});

test("@ Folder scope reaches the real Run API and deleting a Session leaves Workspace data intact", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN ?? "";
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const workspaceResponse = workspaceRequest(page);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const workspace = await (await workspaceResponse).json() as { id: string };
  const base = `/api/workspaces/${workspace.id}`;
  const headers = { Authorization: `Bearer ${token}` };
  const folderResponse = await page.request.post(`${base}/nodes`, { headers,
    data: { kind: "folder", title: "Session 范围资料夹" } });
  expect(folderResponse.status()).toBe(201);
  const folder = await folderResponse.json() as { id: string };
  const childResponse = await page.request.post(`${base}/nodes`, { headers,
    data: { kind: "page", title: "Session 范围笔记", parent_id: folder.id } });
  expect(childResponse.status()).toBe(201);
  const child = await childResponse.json() as { id: string };
  await page.reload();

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const session = await createSession(page, base);
  await renameSession(page, "删除测试会话", base);
  await panel.getByLabel("添加本次运行资料").selectOption(folder.id);
  await expect(panel.getByText(/本次运行只读取已选择范围/)).toBeVisible();
  const prompt = "只总结这个文件夹中的资料。";
  await panel.getByLabel("发送给 Agent").fill(prompt);
  const runPromise = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname === `${base}/sessions/${session.id}/runs/stream`);
  await panel.getByRole("button", { name: "发送消息" }).click();
  const run = await runPromise;
  expect(run.status()).toBe(200);
  expect(run.request().postDataJSON()).toMatchObject({ mentions: [{ node_id: folder.id, kind: "folder" }] });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText(prompt);
  // The V2 panel exposes the persisted current Run state as a compact status badge.
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });

  const survivor = await createSession(page, base);
  await renameSession(page, "保留的会话", base);
  await chooseSession(page, "删除测试会话");

  await panel.locator(".agent-more-menu > summary").click();
  page.once("dialog", (dialog) => dialog.dismiss());
  await panel.getByRole("button", { name: "删除会话" }).click();
  expect((await page.request.get(`${base}/sessions/${session.id}`, { headers })).status()).toBe(200);
  page.once("dialog", (dialog) => dialog.accept());
  const deleted = page.waitForResponse((response) => response.request().method() === "DELETE"
    && new URL(response.url()).pathname === `${base}/sessions/${session.id}`);
  await panel.getByRole("button", { name: "删除会话" }).click();
  const deleteResponse = await deleted;
  expect(deleteResponse.status()).toBe(200);
  await expect(deleteResponse.json()).resolves.toMatchObject({ deleted: true });
  expect((await page.request.get(`${base}/pages/${child.id}`, { headers })).status()).toBe(200);
  const nodes = await (await page.request.get(`${base}/nodes`, { headers })).json() as { id: string; parent_id: string | null }[];
  expect(nodes).toContainEqual(expect.objectContaining({ id: folder.id, parent_id: null }));
  expect(nodes).toContainEqual(expect.objectContaining({ id: child.id, parent_id: folder.id }));
  const sessions = await (await page.request.get(`${base}/sessions`, { headers })).json() as { id: string }[];
  expect(sessions.some(({ id }) => id === session.id)).toBe(false);
  expect(sessions.some(({ id }) => id === survivor.id)).toBe(true);
});
