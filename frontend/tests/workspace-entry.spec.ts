import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { strFromU8, unzipSync, zipSync, strToU8 } from "fflate";

const sessionKey = "folio.workspace.local-token";

function nextWorkspaceRequest(page: Page) {
  return page.waitForResponse((response) => (
    new URL(response.url()).pathname === "/api/workspaces/default"
    && response.request().method() === "POST"
  ));
}

async function clickWorkspaceNodeAction(page: Page, label: string) {
  const pageOptions = page.locator(".page-options");
  if (await pageOptions.count() && await pageOptions.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await pageOptions.locator(":scope > summary").click();
  }
  await page.locator(".workspace-more-menu > summary").click();
  const menuLabel = label === "删除" ? "移入回收站" : label;
  await page.getByRole("menu").getByRole("menuitem", { name: menuLabel, exact: true }).click();
}

async function clickWorkspaceAction(page: Page, label: string) {
  const menu = page.locator(".workspace-more-menu");
  if (!(await menu.evaluate((element) => (element as HTMLDetailsElement).open))) {
    await menu.locator(":scope > summary").click();
  }
  await expect(menu).toHaveAttribute("open", "");
  await page.locator(".workspace-more-menu-content").getByRole("button", { name: label, exact: true }).click();
}

async function enterPageEditing(page: Page) {
  const body = page.getByRole("textbox", { name: "页面正文" });
  await expect(body).toBeVisible();
  const edit = page.getByRole("button", { name: "编辑页面" });
  if (await edit.isVisible()) await edit.click();
  await expect(body).toBeEditable();
}

async function openWorkspaceSearch(page: Page) {
  const input = page.getByRole("combobox", { name: "搜索知识库" });
  if (!(await input.isVisible())) await page.locator(".global-search-trigger").click();
  await expect(input).toBeVisible();
  return input;
}

async function closeWorkspaceSearch(page: Page) {
  const dialog = page.getByRole("dialog", { name: "快速定位" });
  if (await dialog.isVisible()) await dialog.getByRole("button", { name: "关闭搜索" }).click();
  await expect(dialog).toHaveCount(0);
}

test("validates the token, opens an empty workspace, restores its ID and signs out", async ({ page }) => {
  const testToken = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!testToken) throw new Error("The local workspace test token is missing");

  await page.goto("/");
  const input = page.getByLabel("本机开发令牌");
  const enter = page.getByRole("button", { name: "进入 Workspace" });
  const requests: string[] = [];
  page.on("request", (request) => requests.push(new URL(request.url()).pathname));

  await input.fill("invalid-token");
  const invalid = nextWorkspaceRequest(page);
  await enter.click();
  expect((await invalid).status()).toBe(401);
  await expect(page.getByRole("alert")).toContainText("令牌无效");
  expect(await page.evaluate((key) => sessionStorage.getItem(key), sessionKey)).toBeNull();

  await input.fill(testToken);
  const created = nextWorkspaceRequest(page);
  await enter.click();
  const createdResponse = await created;
  expect(createdResponse.ok()).toBe(true);
  const workspace = await createdResponse.json();
  expect(workspace.id).toBeTruthy();
  await expect(page.getByRole("heading", { name: "个人工作空间" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "从一页开始，慢慢建成你的知识库" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "知识库" }).getByRole("link")).toHaveCount(0);

  const reopened = nextWorkspaceRequest(page);
  await page.reload({ waitUntil: "domcontentloaded" });
  const reopenedResponse = await reopened;
  expect(reopenedResponse.ok()).toBe(true);
  expect(await reopenedResponse.json()).toEqual(workspace);
  await expect(page.getByRole("heading", { name: "个人工作空间" })).toBeVisible();
  expect(requests).not.toContain("/api/notes/sample");

  await clickWorkspaceNodeAction(page, "退出工作空间");
  await expect(input).toBeVisible();
  expect(await page.evaluate((key) => sessionStorage.getItem(key), sessionKey)).toBeNull();
  await page.reload();
  await expect(input).toBeVisible();
  await expect(page.getByRole("heading", { name: "个人工作空间" })).toHaveCount(0);
});

test("clears an invalid token when restoring a tab", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("本机开发令牌")).toBeVisible();
  await page.evaluate((key) => sessionStorage.setItem(key, "expired-test-token"), sessionKey);
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("令牌无效或已失效");
  await expect.poll(() => page.evaluate((key) => sessionStorage.getItem(key), sessionKey)).toBeNull();
});

test("organizes nested and duplicate nodes, and reopens the renamed page by ID", async ({ page }) => {
  const testToken = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!testToken) throw new Error("The local workspace test token is missing");

  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(testToken);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveText("个人工作空间");
  const navigation = page.getByRole("navigation", { name: "知识库" });
  const row = (id: string) => navigation.locator(`[data-node-id="${id}"] > .knowledge-row`);
  const select = (id: string) => row(id).locator(".tree-node").click();

  async function create(button: string, title: string): Promise<{ id: string; parent_id: string | null }> {
    if (button.startsWith("新建子")) await clickWorkspaceNodeAction(page, button);
    else await page.getByRole("button", { name: button, exact: true }).click();
    await page.getByLabel("名称", { exact: true }).fill(title);
    const [response] = await Promise.all([
      page.waitForResponse((r) => /^\/api\/workspaces\/[^/]+\/nodes$/.test(new URL(r.url()).pathname)
        && r.request().method() === "POST"),
      page.getByRole("button", { name: "创建", exact: true }).click(),
    ]);
    expect(response.status()).toBe(201);
    await expect(heading).toHaveText(title);
    await expect(page.getByLabel("名称", { exact: true })).toHaveCount(0);
    return response.json();
  }

  async function rename(id: string, title: string) {
    await select(id);
    await clickWorkspaceNodeAction(page, "重命名");
    await page.getByLabel("名称", { exact: true }).fill(title);
    await page.getByRole("button", { name: "保存名称" }).click();
    await expect(heading).toHaveText(title);
    await expect(row(id).locator(".tree-node")).toContainText(title);
  }

  const folder = await create("新建文件夹", "读书资料");
  const rootPage = await create("新建页面", "速记");
  expect(folder.parent_id).toBeNull();
  expect(rootPage.parent_id).toBeNull();
  await select(folder.id);
  expect((await create("新建子文件夹", "参考资料")).parent_id).toBe(folder.id);
  await select(folder.id);
  const first = await create("新建子页面", "同名笔记");
  await select(folder.id);
  const second = await create("新建子页面", "同名笔记");
  expect(first.id).not.toBe(second.id);
  expect(first.parent_id).toBe(folder.id);
  await expect(navigation.getByRole("button", { name: /同名笔记/ })).toHaveCount(2);

  await select(first.id);
  await expect(row(first.id).locator(".tree-node")).toHaveAttribute("aria-current", "true");
  await page.locator(".workspace-more-menu > summary").click();
  await expect(page.getByRole("menuitem", { name: "新建子文件夹", exact: true })).toHaveCount(0);
  await page.locator(".workspace-more-menu > summary").click();
  const child = await create("新建子页面", "章节摘要");
  expect(child.parent_id).toBe(first.id);
  await row(first.id).getByRole("button", { name: /折叠 同名笔记/ }).click();
  await expect(row(child.id)).toHaveCount(0);
  await row(first.id).getByRole("button", { name: /展开 同名笔记/ }).click();
  await expect(row(child.id)).toBeVisible();
  await row(folder.id).getByRole("button", { name: "折叠 读书资料" }).click();
  await expect(row(first.id)).toHaveCount(0);
  await row(folder.id).getByRole("button", { name: "展开 读书资料" }).click();

  await rename(first.id, "读书笔记");
  await expect(row(second.id).locator(".tree-node")).toHaveText("同名笔记");
  await rename(folder.id, "阅读工作台");
  await page.reload();
  await row(folder.id).getByRole("button", { name: "展开 阅读工作台" }).click();
  const [read] = await Promise.all([
    page.waitForResponse((r) => new URL(r.url()).pathname.endsWith(`/pages/${first.id}`)),
    select(first.id),
  ]);
  expect(read.ok()).toBe(true);
  expect(await read.json()).toMatchObject({ id: first.id, title: "读书笔记", version: 1, blocks: [{ type: "paragraph", content: [] }] });
  await expect(heading).toHaveText("读书笔记");
  const body = page.getByRole("textbox", { name: "页面正文" });
  await expect(body).toBeVisible();
  await expect(body).toBeEditable();
});

test("saves page content, restores it on refresh, and retains a draft after a concurrent save", async ({ page, browser, baseURL }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN ?? "";
  if (!token || !baseURL) throw new Error("The local workspace test environment is missing");

  async function enter(tab: Page) {
    await tab.goto("/");
    await tab.getByLabel("本机开发令牌").fill(token);
    await tab.getByRole("button", { name: "进入 Workspace" }).click();
    await expect(tab.getByRole("heading", { name: "个人工作空间" })).toBeVisible();
  }

  function body(tab: Page) {
    return tab.getByRole("textbox", { name: "页面正文" });
  }

  async function append(tab: Page, text: string) {
    const edit = tab.getByRole("button", { name: "编辑页面" });
    if (await edit.isVisible()) await edit.click();
    await body(tab).click();
    await tab.keyboard.press("End");
    await tab.keyboard.insertText(text);
    await expect(tab.getByRole("status").filter({ hasText: /草稿(正在保存到本机|已保存在本机)/ })).toBeVisible();
  }

  await enter(page);
  await page.getByRole("button", { name: "新建页面", exact: true }).click();
  await page.getByLabel("名称", { exact: true }).fill("并发保存验收页");
  const creation = page.waitForResponse((response) => {
    const path = new URL(response.url()).pathname;
    return path.startsWith("/api/workspaces/") && path.endsWith("/nodes") && response.request().method() === "POST";
  });
  await page.getByRole("button", { name: "创建", exact: true }).click();
  const created = await creation;
  expect(created.status()).toBe(201);
  const { id } = await created.json();

  async function open(tab: Page) {
    await tab.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
    await expect(body(tab)).toBeEditable();
  }

  async function save(tab: Page, baseVersion: number, status: number) {
    const written = tab.waitForResponse((response) => (
      new URL(response.url()).pathname.endsWith(`/pages/${id}`) && response.request().method() === "PUT"
    ));
    await tab.getByRole("button", { name: "保存正文" }).click();
    const response = await written;
    expect(response.request().postDataJSON().version).toBe(baseVersion);
    expect(response.status()).toBe(status);
    return response.json();
  }

  await expect(page.getByText("正文版本 1")).toBeVisible();
  await append(page, "已保存的原始正文");
  expect(await save(page, 1, 200)).toMatchObject({ id, version: 2 });
  await expect(page.getByText("正文版本 2")).toBeVisible();
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await page.reload();
  await open(page);
  await expect(body(page)).toHaveText("已保存的原始正文");
  await expect(page.getByText("正文版本 2")).toBeVisible();

  const otherContext = await browser.newContext({ baseURL });
  try {
    const other = await otherContext.newPage();
    await enter(other);
    await open(other);
    await expect(other.getByText("正文版本 2")).toBeVisible();

    await append(page, "，先成功的改动");
    await append(other, "，稍后保存的草稿");
    expect(await save(page, 2, 200)).toMatchObject({ id, version: 3 });
    await expect(page.getByText("正文版本 3")).toBeVisible();
    await save(other, 2, 409);
    await expect(other.getByRole("alert")).toContainText("其他会话已保存更新");
    await expect(other.getByText("正文版本 2")).toBeVisible();
    await expect(body(other)).toHaveText("已保存的原始正文，稍后保存的草稿");
    await test.info().attach("conflict", { body: await other.screenshot(), contentType: "image/png" });

    const load = other.getByRole("button", { name: "加载最新版本", exact: true });
    other.once("dialog", (dialog) => dialog.dismiss());
    await load.click();
    await expect(body(other)).toHaveText("已保存的原始正文，稍后保存的草稿");
    other.once("dialog", (dialog) => dialog.accept());
    await load.click();
    await expect(other.getByText("正文版本 3")).toBeVisible();
    await expect(body(other)).toHaveText("已保存的原始正文，先成功的改动");
    await expect(other.getByRole("button", { name: "保存正文" })).toBeDisabled();

    await page.reload();
    await open(page);
    await expect(page.getByText("正文版本 3")).toBeVisible();
    await expect(body(page)).toHaveText("已保存的原始正文，先成功的改动");
  } finally {
    await otherContext.close();
  }
});

test("moves saved subtrees by ID, reports a stale cyclic target, and deletes only after confirmation", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The local workspace test token is missing");
  const headers = { Authorization: `Bearer ${token}` };
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const entered = nextWorkspaceRequest(page);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const workspace = await (await entered).json();
  const treePath = `/api/workspaces/${workspace.id}/nodes`;
  const tree = page.getByRole("navigation", { name: "知识库" });
  const item = (id: string) => tree.locator(`[data-node-id="${id}"]`);
  const row = (id: string) => item(id).locator(":scope > .knowledge-row");
  const pick = (id: string) => row(id).locator(".tree-node").click();
  const header = page.getByRole("heading", { level: 1 });
  const body = page.getByRole("textbox", { name: "页面正文" });

  function nextRequest(path: string, method: string) {
    return page.waitForResponse((response) => (
      new URL(response.url()).pathname === path && response.request().method() === method
    ));
  }

  async function create(button: string, title: string): Promise<string> {
    if (button.startsWith("新建子")) await clickWorkspaceNodeAction(page, button);
    else await page.getByRole("button", { name: button, exact: true }).click();
    await page.getByLabel("名称", { exact: true }).fill(title);
    const creation = nextRequest(treePath, "POST");
    await page.getByRole("button", { name: "创建", exact: true }).click();
    const response = await creation;
    expect(response.status()).toBe(201);
    await expect(header).toHaveText(title);
    await expect(page.getByLabel("名称", { exact: true })).toHaveCount(0);
    return (await response.json()).id;
  }

  async function chooseMove(parentId: string) {
    await clickWorkspaceNodeAction(page, "移动");
    const dialog = page.getByRole("dialog", { name: "移动节点" });
    await dialog.getByLabel("目标位置").selectOption(parentId);
    return dialog;
  }

  const first = await create("新建文件夹", "回归归档目标");
  const second = await create("新建文件夹", "回归归档目标");
  const branch = await create("新建文件夹", "待移动资料");
  const nested = await create("新建子文件夹", "内层资料");
  const leaf = await create("新建子页面", "移动保存验收页");
  const documentPath = `/api/workspaces/${workspace.id}/pages/${leaf}`;
  await page.getByRole("button", { name: "编辑页面" }).click();
  await expect(body).toBeEditable();
  await body.click();
  await page.keyboard.insertText("移动后保留的正文");
  const write = nextRequest(documentPath, "PUT");
  await page.getByRole("button", { name: "保存正文" }).click();
  expect((await write).status()).toBe(200);
  await expect(page.getByText("正文版本 2")).toBeVisible();
  const previousHistory = await (await page.request.get(documentPath + "/revisions", { headers })).json();
  expect(previousHistory.map((revision: { version: number }) => revision.version)).toEqual([2, 1]);

  await pick(branch);
  const move = await chooseMove(second);
  const choices = move.getByLabel("目标位置");
  await expect(choices.getByRole("option", { name: `回归归档目标 (${first.slice(0, 8)})` })).toHaveAttribute("value", first);
  await expect(choices.getByRole("option", { name: `回归归档目标 (${second.slice(0, 8)})` })).toHaveAttribute("value", second);
  await expect(choices.locator(`option[value="${branch}"], option[value="${nested}"]`)).toHaveCount(0);
  const moved = nextRequest(`${treePath}/${branch}`, "PATCH");
  await move.getByRole("button", { name: "确认移动" }).click();
  const moveResponse = await moved;
  expect(moveResponse.status()).toBe(200);
  expect(moveResponse.request().postDataJSON()).toEqual({ parent_id: second });
  await expect(move).toHaveCount(0);
  await expect(item(second).locator(`[data-node-id="${branch}"] [data-node-id="${leaf}"]`)).toBeVisible();
  await expect(row(branch).locator(".tree-node")).toHaveAttribute("aria-current", "true");

  await clickWorkspaceNodeAction(page, "删除");
  const folderDialog = page.getByRole("dialog", { name: "移入回收站" });
  await expect(folderDialog.getByRole("radio", { name: "保留子项并提升一级" })).toBeChecked();
  await expect(folderDialog.getByText(/直接子项将移到/)).toBeVisible();
  await folderDialog.getByRole("button", { name: "取消" }).click();
  await expect(row(branch).locator(".tree-node")).toHaveAttribute("aria-current", "true");

  const staleMove = await chooseMove(first);
  const changedElsewhere = await page.request.patch(`${treePath}/${first}`, { headers, data: { parent_id: branch } });
  expect(changedElsewhere.status()).toBe(200);
  const rejectedMove = nextRequest(`${treePath}/${branch}`, "PATCH");
  await staleMove.getByRole("button", { name: "确认移动" }).click();
  expect((await rejectedMove).status()).toBe(409);
  await expect(staleMove.getByRole("alert")).toHaveText("不能将节点移动到自身或其子项下。");
  await page.screenshot({ path: test.info().outputPath("cycle-rejected.png") });
  await staleMove.getByRole("button", { name: "取消" }).click();
  await expect(row(branch).locator(".tree-node")).toHaveAttribute("aria-current", "true");

  await page.reload();
  await row(second).getByRole("button", { name: /展开 回归归档目标/ }).click();
  await row(branch).getByRole("button", { name: "展开 待移动资料" }).click();
  await row(nested).getByRole("button", { name: "展开 内层资料" }).click();
  await expect(item(second).locator(`[data-node-id="${branch}"] [data-node-id="${leaf}"]`)).toBeVisible();
  await expect(item(branch).locator(`[data-node-id="${first}"]`)).toBeVisible();
  await pick(leaf);
  await expect(body).toHaveText("移动后保留的正文");
  await expect(page.getByText("正文版本 2")).toBeVisible();
  expect(await (await page.request.get(documentPath + "/revisions", { headers })).json()).toEqual(previousHistory);

  await page.getByRole("button", { name: "编辑页面" }).click();
  await body.click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("，未保存草稿");
  const rootDialog = await chooseMove("");
  const movedToRoot = nextRequest(`${treePath}/${leaf}`, "PATCH");
  await rootDialog.getByRole("button", { name: "确认移动" }).click();
  expect((await (await movedToRoot).json()).parent_id).toBeNull();
  await expect(rootDialog).toHaveCount(0);
  await expect(tree.locator(`:scope > ul > [data-node-id="${leaf}"]`)).toBeVisible();
  await expect(body).toHaveText("移动后保留的正文，未保存草稿");
  await expect(row(leaf).locator(".tree-node")).toHaveAttribute("aria-current", "true");

  const deletes: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "DELETE") deletes.push(new URL(request.url()).pathname);
  });
  const beginDelete = () => clickWorkspaceNodeAction(page, "删除");
  const confirmation = page.getByRole("dialog", { name: "移入回收站" });
  await beginDelete();
  await expect(confirmation).toContainText("已保存正文及历史可恢复");
  await expect(confirmation).toContainText("当前正文有未保存的修改");
  await page.screenshot({ path: test.info().outputPath("delete-confirmation.png") });
  await confirmation.getByRole("button", { name: "取消" }).click();
  await expect(confirmation).toHaveCount(0);
  await beginDelete();
  await page.keyboard.press("Escape");
  await expect(confirmation).toHaveCount(0);
  expect(deletes).toEqual([]);
  await expect(body).toHaveText("移动后保留的正文，未保存草稿");
  expect(await (await page.request.get(documentPath + "/revisions", { headers })).json()).toEqual(previousHistory);

  await beginDelete();
  const finalDelete = nextRequest(`${treePath}/${leaf}`, "DELETE");
  await confirmation.getByRole("button", { name: "确认移入回收站", exact: true }).click();
  expect((await finalDelete).status()).toBe(204);
  expect(deletes).toEqual([`${treePath}/${leaf}`]);
  await expect(confirmation).toHaveCount(0);
  await expect(item(leaf)).toHaveCount(0);
  await expect(body).toHaveCount(0);
  await expect(header).toHaveText("个人工作空间");
  for (const suffix of ["", "/revisions", "/revisions/1", "/revisions/2"]) {
    expect((await page.request.get(documentPath + suffix, { headers })).status()).toBe(404);
  }
  await page.reload();
  await expect(row(second).locator(".tree-node")).toBeVisible();
  await expect(item(leaf)).toHaveCount(0);
});

test("keeps or archives children, restores revisions, and requires fresh confirmation to empty trash", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The local workspace test token is missing");
  const headers = { Authorization: `Bearer ${token}` };
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const entered = nextWorkspaceRequest(page);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const workspace = await (await entered).json();
  const base = `/api/workspaces/${workspace.id}`;
  const tree = page.getByRole("navigation", { name: "知识库" });
  const node = (id: string) => tree.locator(`[data-node-id="${id}"]`);
  const pick = (id: string) => node(id).locator(":scope > .knowledge-row > .tree-node").click();
  const trash = page.getByRole("button", { name: "回收站", exact: true });
  const remove = () => clickWorkspaceNodeAction(page, "删除");
  const deleteDialog = page.getByRole("dialog", { name: "移入回收站" });
  const commitDelete = deleteDialog.getByRole("button", { name: "确认移入回收站" });
  const requests: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "DELETE" || path.endsWith("/trash/empty") && request.method() === "POST") {
      requests.push(path);
    }
  });

  async function create(kind: "page" | "folder", title: string, parent_id: string | null = null): Promise<string> {
    const response = await page.request.post(`${base}/nodes`, { headers, data: { kind, title, parent_id } });
    expect(response.status()).toBe(201);
    return (await response.json()).id;
  }

  const initialTrash = await (await page.request.get(`${base}/trash/empty-preview`, { headers })).json();
  if (initialTrash.node_count > 0) {
    const reset = await page.request.post(`${base}/trash/empty`, { headers, data: { confirmation: initialTrash.confirmation } });
    expect(reset.status()).toBe(204);
  }
  const keepSource = await create("folder", "去掉这一层");
  const survivor = await create("page", "保留下来的子页", keepSource);
  const branch = await create("folder", "整棵归档");
  const savedPage = await create("page", "可恢复的版本", branch);
  const pagePath = `${base}/pages/${savedPage}`;
  const saved = await page.request.put(pagePath, { headers, data: {
    version: 1,
    blocks: [{ id: "archive-e2e", type: "paragraph", props: {}, children: [],
      content: [{ type: "text", text: "回收前已保存", styles: {} }] }],
  } });
  expect(saved.status()).toBe(200);
  const history = await (await page.request.get(`${pagePath}/revisions`, { headers })).json();
  expect(history.map((revision: { version: number }) => revision.version)).toEqual([2, 1]);

  await page.reload();
  await pick(keepSource);
  await remove();
  await expect(deleteDialog.getByRole("radio", { name: "保留子项并提升一级" })).toBeChecked();
  await expect(deleteDialog.getByText("1 个直接子项将移到「Workspace 根目录」。")).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("delete-modes.png") });
  await commitDelete.click();
  await expect(deleteDialog).toHaveCount(0);
  await expect(node(keepSource)).toHaveCount(0);
  await expect(tree.locator(`:scope > ul > [data-node-id="${survivor}"]`)).toBeVisible();

  await trash.click();
  await page.getByRole("button", { name: "恢复 去掉这一层" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("去掉这一层");
  await expect(tree.locator(`:scope > ul > [data-node-id="${survivor}"]`)).toBeVisible();
  await expect(node(keepSource).locator(`[data-node-id="${survivor}"]`)).toHaveCount(0);

  async function archiveBranch() {
    await pick(branch);
  await remove();
    await deleteDialog.getByRole("radio", { name: "连同所有子项移入回收站" }).check();
    await expect(deleteDialog.getByText("将移入回收站 2 个节点，其中 1 个页面。已保存正文及历史可恢复。")).toBeVisible();
    await commitDelete.click();
    await expect(deleteDialog).toHaveCount(0);
    await expect(node(branch)).toHaveCount(0);
  }

  await archiveBranch();
  expect((await page.request.get(`${pagePath}/revisions`, { headers })).status()).toBe(404);
  await trash.click();
  await page.getByRole("button", { name: "恢复 整棵归档" }).click();
  await expect(node(branch).locator(`[data-node-id="${savedPage}"]`)).toBeVisible();
  await pick(savedPage);
  await expect(page.getByRole("textbox", { name: "页面正文" })).toHaveText("回收前已保存");
  expect(await (await page.request.get(`${pagePath}/revisions`, { headers })).json()).toEqual(history);
  await page.reload();
  await node(branch).getByRole("button", { name: "展开 整棵归档" }).click();
  await pick(savedPage);
  await expect(page.getByRole("textbox", { name: "页面正文" })).toHaveText("回收前已保存");

  await archiveBranch();
  await trash.click();
  const empty = page.getByRole("button", { name: "清空回收站", exact: true });
  await empty.click();
  const clearDialog = page.getByRole("dialog", { name: "清空回收站" });
  const clear = clearDialog.getByRole("button", { name: "确认永久清空" });
  await expect(clearDialog.getByText(/将永久删除 2 个节点/)).toBeVisible();
  await clearDialog.getByRole("button", { name: "取消" }).click();
  expect(requests.filter((path) => path.endsWith("/trash/empty"))).toEqual([]);
  await empty.click();
  await expect(clearDialog.getByText(/将永久删除 2 个节点/)).toBeVisible();

  const newer = await create("page", "另一会话放入的条目");
  expect((await page.request.delete(`${base}/nodes/${newer}`, { headers })).status()).toBe(204);
  await clear.click();
  await expect(clearDialog.getByRole("alert")).toHaveText("回收站范围已变化，请重新确认。");
  await expect(clearDialog.getByText(/将永久删除 3 个节点/)).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("empty-trash-review.png") });
  await clear.click();
  await expect(clearDialog).toHaveCount(0);
  await expect(page.getByText("回收站是空的。")).toBeVisible();
  expect(requests.filter((path) => path.endsWith("/trash/empty"))).toHaveLength(2);
  expect((await page.request.get(`${pagePath}/revisions/2`, { headers })).status()).toBe(404);
  await page.reload();
  await expect(node(survivor)).toBeVisible();
  await expect(node(branch)).toHaveCount(0);
});

async function openTestWorkspace(page: Page) {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The local workspace test token is missing");
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const entered = nextWorkspaceRequest(page);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const response = await entered;
  expect(response.status()).toBe(200);
  const workspace = await response.json();
  return {
    base: `/api/workspaces/${workspace.id}`,
    headers: { Authorization: `Bearer ${token}` },
    input: page.getByRole("combobox", { name: "搜索知识库" }),
  };
}

test("does not call BlockNote HTML renderers from a React lifecycle while opening and editing a page", async ({ page }) => {
  const warnings: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && message.text().includes("flushSync was called from inside a lifecycle method")) {
      warnings.push(message.text());
    }
  });
  const { base, headers } = await openTestWorkspace(page);
  const target = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title: "链接目标" } });
  const source = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title: "flushSync 回归" } });
  expect(target.status()).toBe(201);
  expect(source.status()).toBe(201);
  const targetId = (await target.json()).id as string;
  const { id } = await source.json();
  const saved = await page.request.put(`${base}/pages/${id}`, { headers, data: { version: 1, blocks: [{
    id: "rich-content", type: "paragraph", props: {}, children: [],
    content: [{ type: "text", text: "包含内部引用 ", styles: {} },
      { type: "folioPageLink", props: { pageId: targetId, titleSnapshot: "链接目标" } }],
  }] } });
  expect(saved.status()).toBe(200);
  await page.reload();
  await page.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  await expect(page.getByRole("textbox", { name: "页面正文" })).toBeVisible();
  await page.getByRole("button", { name: "编辑页面" }).click();
  const editor = page.getByRole("textbox", { name: "页面正文" });
  await editor.click();
  await page.keyboard.insertText("触发一次文档内容转换");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await page.waitForTimeout(80);
  expect(warnings).toEqual([]);
});

test("V2 workspace keeps the document mounted across Agent-panel changes and saves Session settings", async ({ page }) => {
  const { base, headers } = await openTestWorkspace(page);
  await expect(page.getByRole("button", { name: "Context Workspace" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();

  const created = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title: "V2 阅读模式验收" } });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  await page.reload();
  await page.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  const body = page.getByRole("textbox", { name: "页面正文" });
  await expect(body).toBeVisible();
  await expect(body).toHaveAttribute("contenteditable", "false");
  await page.getByRole("button", { name: "编辑页面" }).click();
  await expect(body).toBeEditable();
  await body.click();
  await page.keyboard.insertText("折叠 Agent 仍保留的本机草稿");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();

  await page.getByRole("button", { name: "收起 Agent 面板" }).click();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeHidden();
  await page.getByRole("button", { name: "打开 Agent" }).click();
  await expect(page.getByRole("region", { name: "Agent 面板" })).toBeVisible();
  await expect(body).toContainText("折叠 Agent 仍保留的本机草稿");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();

  const sessionApi = base + "/sessions";
  const creation = page.waitForResponse((response) => new URL(response.url()).pathname === sessionApi
    && response.request().method() === "POST");
  await page.getByRole("button", { name: "新建会话" }).click();
  const createdSession = await creation;
  expect(createdSession.status()).toBe(201);
  const session = await createdSession.json();
  await page.locator(".agent-more-menu > summary").click();
  await page.locator(".agent-settings-details > summary").click();
  await page.getByLabel("会话名称").fill("V2 会话设置验收");
  await page.getByRole("button", { name: "保存名称" }).click();
  await expect(page.getByText("会话名称已保存", { exact: false })).toBeVisible();
  await page.getByLabel("会话目标").fill("只研究当前 Workspace 知识库");
  await page.getByLabel("会话指令").fill("回答必须说明资料依据");
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(page.getByText("目标与指令已保存", { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.locator(".agent-current-title")).toHaveText("V2 会话设置验收");
  const persistedSessions = await (await page.request.get(sessionApi, { headers })).json();
  expect(persistedSessions.some((item: { id: string }) => item.id === session.id)).toBe(true);
  await page.locator(".agent-more-menu > summary").click();
  await page.locator(".agent-settings-details > summary").click();
  await expect(page.getByLabel("会话目标")).toHaveValue("只研究当前 Workspace 知识库");
  await expect(page.getByLabel("会话指令")).toHaveValue("回答必须说明资料依据");
  await page.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  const recovery = page.getByRole("region", { name: "本机草稿" });
  await expect(recovery).toContainText("基于版本 1");
  await recovery.getByRole("button", { name: "恢复草稿" }).click();
  const persistedBody = page.getByRole("textbox", { name: "页面正文" });
  await expect(persistedBody).toContainText("折叠 Agent 仍保留的本机草稿");
  expect(await (await page.request.get(`${base}/pages/${id}`, { headers })).json()).toMatchObject({ version: 1 });
});

test("keeps the last in-memory draft through trash and distinguishes missing access", async ({ page }) => {
  await page.addInitScript(() => {
    const put = IDBObjectStore.prototype.put;
    IDBObjectStore.prototype.put = function (value, key) {
      const request = put.call(this, value, key);
      if (this.name === "drafts" && localStorage.getItem("kb05-unverified-write") === "yes") this.transaction.abort();
      return request;
    };
  });
  const { base, headers } = await openTestWorkspace(page);
  const created = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title: "草稿保持验收" } });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const nodePath = `${base}/nodes/${id}`;
  const bodyPath = `${base}/pages/${id}`;
  const editor = page.locator(".bn-editor");
  await page.reload();
  await page.getByRole("button", { name: "草稿保持验收", exact: true }).click();
  await page.getByRole("button", { name: "编辑页面" }).click();
  await editor.press("End");
  await page.evaluate(() => localStorage.setItem("kb05-unverified-write", "yes"));
  await page.keyboard.insertText("最后输入一");
  await page.keyboard.insertText("和最后输入二");
  await expect(page.getByRole("alert")).toContainText("无法更新本机草稿");
  const trash = await page.request.delete(nodePath, { headers });
  expect(trash.status()).toBe(204);
  await page.getByRole("button", { name: "保存正文" }).click();
  await expect(page.getByText("页面已移入回收站。")).toBeVisible();
  await expect(editor).toContainText("最后输入一和最后输入二");
  await expect(editor).toHaveAttribute("contenteditable", "false");
  await expect(page.getByRole("button", { name: "复制草稿 JSON" })).toBeVisible();
  const entry = (await (await page.request.get(base + "/trash", { headers })).json()).find(
    (item: { node_id: string }) => item.node_id === id,
  );
  await page.evaluate(() => localStorage.removeItem("kb05-unverified-write"));
  await page.getByRole("button", { name: "重试保存本机草稿" }).click();
  await expect(page.getByText("未保存的草稿已保留。")).toBeVisible();
  expect(await page.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open("folio-page-drafts");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    try {
      return await new Promise<boolean>((resolve, reject) => {
        const request = db.transaction("drafts").objectStore("drafts").getAll();
        request.onsuccess = () => resolve(JSON.stringify(request.result).includes("和最后输入二"));
        request.onerror = () => reject(request.error);
      });
    } finally {
      db.close();
    }
  })).toBe(true);
  expect((await page.request.post(`${base}/trash/${entry.id}/restore`, { headers })).ok()).toBe(true);
  expect((await page.request.put(bodyPath, { headers, data: { version: 1, blocks: [{
    id: "remote-revision", type: "paragraph", props: {}, children: [],
    content: [{ type: "text", text: "恢复后的另一份正文", styles: {} }],
  }] } })).ok()).toBe(true);
  await page.getByRole("button", { name: "重新检查页面" }).click();
  await expect(page.getByText("其他会话已保存更新。", { exact: false })).toBeVisible();
  await expect(editor).toContainText("最后输入一和最后输入二");
  await enterPageEditing(page);
  await expect(page.getByRole("button", { name: "保存正文" })).toBeDisabled();

  await page.evaluate(() => localStorage.setItem("kb05-unverified-write", "yes"));
  await editor.press("End");
  await page.keyboard.insertText("权限更新前最后一次输入");
  const forbidden = (url: URL) => url.pathname === bodyPath;
  await page.route(forbidden, (route) => route.fulfill({ status: 403, json: { detail: "权限已更新" } }));
  await expect(page.getByRole("button", { name: "加载最新版本", exact: true })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "加载最新版本", exact: true }).click();
  await expect(page.getByLabel("本机开发令牌")).toBeVisible();
  await expect(editor).toHaveCount(0);
  await expect(page.getByText("权限更新前最后一次输入", { exact: false })).toHaveCount(0);
  await page.unroute(forbidden);
  await page.evaluate(() => localStorage.removeItem("kb05-unverified-write"));
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN!);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await page.getByRole("button", { name: "草稿保持验收", exact: true }).click();
  await page.getByRole("button", { name: "恢复草稿", exact: true }).click();
  await expect(editor).toContainText("权限更新前最后一次输入");
});

test("retries the selected page in place and wraps long titles on narrow screens", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  const { base, headers } = await openTestWorkspace(page);
  const title = "Blueprint".repeat(13);
  const response = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title } });
  expect(response.status()).toBe(201);
  const { id } = await response.json();
  await page.route((url) => url.pathname === `${base}/pages/${id}`,
    (route) => route.fulfill({ status: 503, json: { detail: "暂时无法打开页面" } }), { times: 1 });
  await page.reload();
  await page.getByRole("button", { name: "打开导航" }).click();
  await expect(page.getByLabel("知识库导航")).toBeVisible();
  await page.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  await expect(page.getByText("暂时无法打开页面")).toBeVisible();
  await page.getByRole("button", { name: "重试打开页面" }).click();
  await expect(page.getByRole("region", { name: "正文" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
  const dimensions = await page.getByRole("main").evaluate((main) => [main.scrollWidth, main.clientWidth]);
  expect(dimensions[0]).toBeLessThanOrEqual(dimensions[1] + 1);
  await expect(page.getByRole("button", { name: "历史版本" })).toBeVisible();
});

async function transferFixture(page: Page, base: string, headers: Record<string, string>, suffix = "") {
  async function node(kind: "folder" | "page", title: string, parent_id: string | null = null) {
    const created = await page.request.post(base + "/nodes", { headers, data: { kind, title, parent_id } });
    expect(created.status()).toBe(201);
    return (await created.json()).id as string;
  }
  const left = await node("folder", "资料 A" + suffix);
  const right = await node("folder", "资料 B" + suffix);
  const source = await node("page", "迁移源" + suffix, left);
  const target = await node("page", "跨目录目标" + suffix, right);
  const child = await node("page", "真实子页面" + suffix, source);
  await node("folder", "迁移空目录" + suffix);
  const createdTag = await page.request.post(base + "/tags", { headers, data: { name: "迁移标签" + suffix } });
  expect(createdTag.status()).toBe(201);
  const tag = (await createdTag.json()).id;
  const assigned = await page.request.put(`${base}/pages/${source}/tags/${tag}`, { headers });
  expect(assigned.status()).toBe(204);
  const saved = await page.request.put(`${base}/pages/${source}`, { headers, data: {
    version: 1, blocks: [{
      id: "saved", type: "paragraph", props: {}, children: [],
      content: [{ type: "text", text: "已保存迁移正文 ", styles: {} },
        { type: "folioPageLink", props: { pageId: target, titleSnapshot: "原始名称" } }],
    }],
  } });
  expect(saved.status()).toBe(200);
  return { left, right, source, target, child };
}

test("downloads the saved Markdown and complete typed ZIP paths", async ({ page }) => {
  const { base, headers } = await openTestWorkspace(page);
  const fixture = await transferFixture(page, base, headers);
  await page.reload();
  const tree = page.getByRole("navigation", { name: "知识库" });
  await tree.getByRole("button", { name: "展开 资料 A", exact: true }).click();
  await tree.locator(`[data-node-id="${fixture.source}"] > .knowledge-row .tree-node`).click();
  const body = page.getByRole("textbox", { name: "页面正文" });
  await enterPageEditing(page);
  await body.press("End");
  await page.keyboard.insertText("临时草稿不导出");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await page.locator(".page-options > summary").click();
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 Markdown", exact: true }).click();
  const file = await downloading;
  expect(file.suggestedFilename()).toBe("迁移源.md");
  const markdown = await readFile(await file.path(), "utf8");
  expect(markdown).toContain("title: 迁移源");
  expect(markdown).toContain("迁移标签");
  expect(markdown).toContain("跨目录目标（未随此文件导出）");
  expect(markdown).not.toContain("临时草稿不导出");
  expect(markdown).not.toContain(fixture.target);
  const zipping = page.waitForEvent("download");
  await clickWorkspaceAction(page, "导出 Workspace");
  const zip = unzipSync(await readFile(await (await zipping).path()));
  const manifest = JSON.parse(strFromU8(zip[".folio-manifest.json"]));
  expect(manifest.nodes).toContainEqual({
    path: "资料 A/迁移源/真实子页面.md", parent: "资料 A/迁移源.md", kind: "page", title: "真实子页面",
  });
  expect(zip["迁移空目录/"]).toBeDefined();
  const archived = strFromU8(zip["资料 A/迁移源.md"]);
  expect(archived).toContain("[跨目录目标](../%E8%B5%84%E6%96%99%20B/%E8%B7%A8%E7%9B%AE%E5%BD%95%E7%9B%AE%E6%A0%87.md)");
  expect(archived).not.toContain("临时草稿不导出");
  await expect(body).toContainText("临时草稿不导出");
});

test("previews plain and ZIP files without writes and rechecks a changed collision", async ({ page }) => {
  const { base, headers } = await openTestWorkspace(page);
  const target = await page.request.post(base + "/nodes", {
    headers, data: { kind: "folder", title: "导入预览目的地" },
  });
  expect(target.status()).toBe(201);
  const { id: targetId } = await target.json();
  await page.reload();
  const remoteRequests: string[] = [];
  await page.route("https://attachment.example.invalid/**", async (route) => {
    remoteRequests.push(route.request().url());
    await route.abort();
  });
  const dialog = page.getByRole("dialog", { name: "导入 Markdown" });
  const select = dialog.getByLabel("Markdown 文件或 ZIP");
  const start = async () => clickWorkspaceAction(page, "导入 Markdown");
  const plan = dialog.getByRole("region", { name: "导入预览" });
  const confirm = dialog.getByRole("button", { name: "确认导入" });
  const count = async () => (await (await page.request.get(base + "/nodes", { headers })).json()).length;
  const before = await count();

  await start();
  await expect(confirm).toBeDisabled();
  const filechooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "选择文件", exact: true }).click();
  await (await filechooser).setFiles([
    {
      name: "批次甲.md", mimeType: "text/markdown",
      buffer: Buffer.from("# 预览标题\n\n**加粗正文** · [外链](https://attachment.example.invalid/page)\n\n![外部](https://attachment.example.invalid/image.png)"),
    },
    { name: "批次乙.md", mimeType: "text/markdown", buffer: Buffer.from("正文") },
  ]);
  await expect(plan).toContainText("页面 2");
  await expect(dialog.getByText("批次甲.md、批次乙.md")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "重新选择" })).toBeVisible();
  await expect(plan.getByRole("heading", { name: "预计变更" })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("markdown-import-plan.png") });

  const first = plan.getByRole("button", { name: "预览 批次甲", exact: true });
  const popup = page.getByRole("dialog", { name: "页面预览", exact: true });
  const body = popup.getByRole("region", { name: "正文预览" });
  await first.click();
  await expect(body.getByRole("heading", { name: "预览标题" })).toBeVisible();
  await expect(body.locator("strong")).toHaveText("加粗正文");
  await expect(body.locator(".bn-editor")).toHaveAttribute("contenteditable", "false");
  await expect(body).toContainText("附件");
  await expect(body.getByRole("link")).toHaveCount(0);
  await expect(body.locator("img")).toHaveCount(0);
  expect(remoteRequests).toEqual([]);
  expect(await count()).toBe(before);
  await page.screenshot({ path: test.info().outputPath("markdown-page-preview.png") });
  await page.keyboard.press("Escape");
  await expect(popup).toHaveCount(0);
  await expect(first).toBeFocused();
  await expect(confirm).toBeEnabled();

  await plan.getByRole("button", { name: "预览 批次乙", exact: true }).press("Enter");
  await expect(body).toContainText("正文");
  await expect(body.getByRole("heading", { name: "预览标题" })).toHaveCount(0);
  await popup.getByRole("button", { name: "关闭预览" }).click();
  await expect(popup).toHaveCount(0);

  const updatedPlan = page.waitForResponse((response) =>
    new URL(response.url()).pathname === base + "/markdown/import/preview"
    && response.request().postDataJSON()?.destination_id === targetId);
  await dialog.getByLabel("导入位置").selectOption(targetId);
  expect((await updatedPlan).ok()).toBe(true);
  await expect(plan).toContainText("页面 2");
  expect(await count()).toBe(before);
  expect(remoteRequests).toEqual([]);
  await dialog.getByRole("button", { name: "取消", exact: true }).click();
  expect(await count()).toBe(before);

  await start();
  await dialog.getByLabel("导入位置").selectOption("");
  const zip = zipSync({ "预览子目录/计划.md": strToU8("ZIP 内的计划") });
  const dropFiles = await page.evaluateHandle((bytes) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(bytes)], "preview.zip", { type: "application/zip" }));
    return transfer;
  }, Array.from(zip));
  try {
    await dialog.locator(".markdown-import-upload").dispatchEvent("drop", { dataTransfer: dropFiles });
  } finally {
    await dropFiles.dispose();
  }
  await expect(plan).toContainText("文件夹 1 · 页面 1");
  expect(await count()).toBe(before);
  await dialog.getByRole("button", { name: "取消", exact: true }).click();
  expect(await count()).toBe(before);

  await start();
  await select.setInputFiles({ name: "冲突验收.md", mimeType: "text/markdown", buffer: Buffer.from("# 导入到新页面") });
  await expect(plan).toContainText("页面 1");
  const collision = await page.request.post(base + "/nodes", {
    headers, data: { kind: "page", title: "冲突验收" },
  });
  expect(collision.status()).toBe(201);
  await confirm.click();
  await expect(dialog.getByRole("alert")).toContainText("请重新生成预览");
  expect(await count()).toBe(before + 1);
  await dialog.getByRole("button", { name: "重新预览" }).click();
  await expect(plan).toContainText("跳过 1");
  await dialog.getByLabel("重名处理").selectOption("rename");
  await expect(plan).toContainText("冲突验收 (2)");
  await confirm.click();
  await expect(dialog.getByRole("heading", { name: "导入完成" })).toBeVisible();
  await dialog.getByRole("button", { name: "完成", exact: true }).click();
  await page.reload();
  const tree = page.getByRole("navigation", { name: "知识库" });
  await tree.getByRole("button", { name: "冲突验收 (2)", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "页面正文" })).toContainText("导入到新页面");
  await expect(page.getByText("正文版本 1", { exact: true })).toBeVisible();

  await start();
  await select.setInputFiles([
    { name: "批次甲.md", mimeType: "text/markdown", buffer: Buffer.from("# 第一篇") },
    { name: "批次乙.markdown", mimeType: "text/markdown", buffer: Buffer.from("# 第二篇") },
  ]);
  await expect(plan).toContainText("页面 2");
  await confirm.click();
  await expect(dialog.getByRole("region", { name: "导入结果" })).toContainText("页面 2");
  await dialog.getByRole("button", { name: "完成", exact: true }).click();
  await expect(tree.getByRole("button", { name: "批次甲", exact: true })).toBeVisible();
  await tree.getByRole("button", { name: "批次乙", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "页面正文" })).toContainText("第二篇");
});

test("round-trips a Workspace ZIP with fresh IDs, hierarchy, links, tags and repeat protection", async ({ page }) => {
  const { base, headers } = await openTestWorkspace(page);
  const original = await transferFixture(page, base, headers, "往返");
  const downloading = page.waitForEvent("download");
  await clickWorkspaceAction(page, "导出 Workspace");
  const data = await readFile(await (await downloading).path());
  const createdFolder = await page.request.post(base + "/nodes", { headers, data: { kind: "folder", title: "往返验收目的地" } });
  expect(createdFolder.status()).toBe(201);
  const destination = (await createdFolder.json()).id;
  await page.reload();
  const dialog = page.getByRole("dialog", { name: "导入 Markdown" });
  async function stage() {
    await clickWorkspaceAction(page, "导入 Markdown");
    await dialog.getByLabel("导入位置").selectOption(destination);
    await dialog.getByLabel("Markdown 文件或 ZIP").setInputFiles({
      name: "export.zip", mimeType: "application/zip", buffer: data,
    });
    await expect(dialog.getByRole("region", { name: "导入预览" })).toBeVisible();
  }
  await stage();
  await dialog.getByRole("button", { name: "确认导入" }).click();
  await expect(dialog.getByRole("heading", { name: "导入完成" })).toBeVisible();
  await test.info().attach("markdown-round-trip", { body: await page.screenshot(), contentType: "image/png" });
  await dialog.getByRole("button", { name: "完成", exact: true }).click();
  await page.reload();

  const saved = await page.request.get(base + "/nodes", { headers });
  const nodes: { id: string; parent_id: string | null; title: string; kind: string }[] = await saved.json();
  const left = nodes.find((node) => node.parent_id === destination && node.title === "资料 A往返")!;
  const right = nodes.find((node) => node.parent_id === destination && node.title === "资料 B往返")!;
  const source = nodes.find((node) => node.parent_id === left.id && node.title === "迁移源往返")!;
  const target = nodes.find((node) => node.parent_id === right.id && node.title === "跨目录目标往返")!;
  const child = nodes.find((node) => node.parent_id === source.id && node.title === "真实子页面往返")!;
  expect(nodes.some((node) => node.parent_id === destination && node.title === "迁移空目录往返" && node.kind === "folder")).toBe(true);
  expect(source.id).not.toBe(original.source);
  expect(target.id).not.toBe(original.target);
  expect(child.id).not.toBe(original.child);
  const tree = page.getByRole("navigation", { name: "知识库" });
  await tree.getByRole("button", { name: "展开 往返验收目的地", exact: true }).click();
  const importedTree = tree.locator(`[data-node-id="${destination}"]`);
  await importedTree.getByRole("button", { name: "展开 资料 A往返", exact: true }).click();
  await importedTree.getByRole("button", { name: "迁移源往返", exact: true }).click();
  const editor = page.getByRole("textbox", { name: "页面正文" });
  await expect(editor).toContainText("已保存迁移正文");
  await page.locator(".page-options > summary").click();
  await expect(page.getByRole("region", { name: "页面标签" })).toContainText("迁移标签往返");
  // 标签菜单位于文档内容之上；完成查看后像用户一样关闭菜单再跟随正文链接。
  await page.locator(".page-options > summary").click();
  await editor.getByRole("link", { name: "跨目录目标往返", exact: true }).click();
  await expect(tree.locator(`[data-node-id="${target.id}"] > .knowledge-row .tree-node`)).toHaveAttribute("aria-current", "true");
  const pageOptions = page.locator(".page-options");
  if (!await pageOptions.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await pageOptions.locator(":scope > summary").click();
  }
  const pageBacklinks = pageOptions.locator("details.page-backlinks");
  if (!await pageBacklinks.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await pageBacklinks.locator(":scope > summary").click();
  }
  await expect(page.getByRole("region", { name: "反向引用" })).toContainText("迁移源往返");
  await stage();
  await expect(dialog.getByRole("region", { name: "导入预览" })).toContainText("文件夹 0 · 页面 0 · 标签 0");
  await confirmRepeat();

  async function confirmRepeat() {
    await dialog.getByRole("button", { name: "确认导入" }).click();
    await expect(dialog.getByRole("heading", { name: "导入完成" })).toBeVisible();
    expect((await (await page.request.get(base + "/nodes", { headers })).json()).length).toBe(nodes.length);
  }
});

test("manages Workspace tags, assigns by id and combines tags with search", async ({ page }) => {
  const { base, headers, input } = await openTestWorkspace(page);
  for (const title of ["标签验收关键词甲", "标签验收关键词乙"]) {
    const created = await page.request.post(base + "/nodes", { headers, data: { kind: "page", title } });
    expect(created.status()).toBe(201);
  }
  await page.reload();
  const tagManager = page.getByRole("region", { name: "工作空间标签" });
  await tagManager.getByRole("button", { name: "标签管理" }).click();
  await tagManager.getByLabel("标签名称", { exact: true }).fill("  计划  资料  ");
  await tagManager.getByRole("button", { name: "创建标签" }).click();
  await tagManager.getByRole("button", { name: "重命名标签 计划 资料" }).click();
  await tagManager.getByLabel("新的标签名称").fill("规划");
  await tagManager.getByRole("button", { name: "保存标签名称" }).click();
  await expect(tagManager.getByRole("list", { name: "标签列表" })).toContainText("规划");
  await page.getByRole("navigation", { name: "知识库" }).getByRole("button", { name: "标签验收关键词甲" }).click();
  await page.locator(".page-options > summary").click();
  const tags = page.getByRole("region", { name: "页面标签" });
  await tags.getByLabel("选择要添加的标签").selectOption({ label: "规划" });
  await tags.getByRole("button", { name: "添加标签" }).click();
  await expect(tags.getByRole("list", { name: "已关联标签" })).toContainText("规划");
  await openWorkspaceSearch(page);
  await page.getByLabel("按标签筛选").selectOption({ label: "规划" });
  const results = page.getByRole("listbox", { name: "标题定位结果" });
  await expect(results.getByRole("option")).toHaveCount(1);
  await expect(results.getByRole("option").first()).toContainText("标签验收关键词甲");
  await input.fill("标签验收关键词乙");
  await expect(page.getByText("没有匹配的页面或文件夹。")).toBeVisible();
  await input.fill("标签验收关键词");
  await expect(results.getByRole("option")).toHaveCount(1);
  await expect(results.getByRole("option").first()).toContainText("标签验收关键词甲");

  await closeWorkspaceSearch(page);
  page.once("dialog", (dialog) => dialog.dismiss());
  await tagManager.getByRole("button", { name: "删除标签 规划" }).click();
  await expect(tags.getByRole("list", { name: "已关联标签" })).toContainText("规划");
  await tags.getByRole("button", { name: "移除标签 规划" }).click();
  await expect(tags.getByText("此页面暂无标签。")).toBeVisible();
  await openWorkspaceSearch(page);
  await input.fill("标签验收关键词");
  await expect(results.getByRole("option")).toHaveCount(2);
  await closeWorkspaceSearch(page);
  page.once("dialog", (dialog) => dialog.accept());
  await tagManager.getByRole("button", { name: "删除标签 规划" }).click();
  await expect(tagManager.getByRole("button", { name: "删除标签 规划" })).toHaveCount(0);
  await openWorkspaceSearch(page);
  await input.fill("标签验收关键词");
  await expect(results.getByRole("option")).toHaveCount(2);
});

test("search opens and reveals the matching page after the existing draft confirmation", async ({ page }) => {
  const { base, headers, input } = await openTestWorkspace(page);
  async function create(kind: "page" | "folder", title: string, parent_id: string | null = null): Promise<string> {
    const created = await page.request.post(base + "/nodes", { headers, data: { kind, title, parent_id } });
    expect(created.status()).toBe(201);
    return (await created.json()).id;
  }

  const folder = await create("folder", "检索归档");
  const match = await create("page", "评审详情", folder);
  await create("page", "星图计划摘要");
  const draft = await create("page", "检索切页草稿");
  const saved = await page.request.put(`${base}/pages/${match}`, { headers, data: {
    version: 1,
    blocks: [{
      id: "search-e2e", type: "paragraph", props: {}, children: [],
      content: [{ type: "text", text: "星图计划已记录", styles: {} }],
    }],
  } });
  expect(saved.status()).toBe(200);

  await page.reload();
  const tree = page.getByRole("navigation", { name: "知识库" });
  const row = (id: string) => tree.locator(`[data-node-id="${id}"] > .knowledge-row`);
  const editor = page.getByRole("textbox", { name: "页面正文" });
  await row(draft).getByRole("button", { name: "检索切页草稿" }).click();
  await enterPageEditing(page);
  await editor.click();
  await page.keyboard.insertText("保留这段草稿");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await openWorkspaceSearch(page);
  await input.fill("星图计划");

  const results = page.getByRole("listbox", { name: "标题定位结果" });
  const options = results.getByRole("option");
  await expect(options).toHaveCount(2);
  await expect(options.first()).toContainText("星图计划摘要");
  const detail = options.filter({ hasText: "评审详情" });
  await expect(detail).toHaveCount(1);
  await expect(detail).toContainText("星图计划已记录");
  await expect(detail).toContainText("检索归档");
  await expect(row(folder).getByRole("button", { name: "展开 检索归档" })).toBeVisible();

  const confirmation = page.waitForEvent("dialog");
  const firstClick = detail.click();
  await (await confirmation).dismiss();
  await firstClick;
  await expect(editor).toHaveText("保留这段草稿");
  await expect(row(draft).getByRole("button", { name: "检索切页草稿" })).toHaveAttribute("aria-current", "true");
  page.once("dialog", (dialog) => dialog.accept());
  await detail.click();
  await expect(editor).toHaveText("星图计划已记录");
  await expect(row(match).getByRole("button", { name: "评审详情" })).toHaveAttribute("aria-current", "true");

  await enterPageEditing(page);
  await editor.click();
  await page.keyboard.insertText("检索即时保存标记");
  await expect(editor).toContainText("检索即时保存标记");
  await openWorkspaceSearch(page);
  await input.fill("检索即时保存标记");
  await expect(page.getByText("没有匹配的页面或文件夹。")).toBeVisible();
  await closeWorkspaceSearch(page);
  await page.getByRole("button", { name: "保存正文" }).click();
  await openWorkspaceSearch(page);
  await input.fill("检索即时保存标记");
  await expect(detail).toContainText("检索即时保存标记");
  await input.fill("");
  await expect(results).toHaveCount(0);
  await expect(editor).toContainText("检索即时保存标记");
});

test("search debounces incremental input for 250 ms", async ({ page }) => {
  const { base, input } = await openTestWorkspace(page);
  await openWorkspaceSearch(page);
  await expect(input).toBeVisible();
  const terms: string[] = [];
  const query = "防抖验收终词";
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === base + "/search") terms.push(url.searchParams.get("q") ?? "");
  });

  const clockStart = new Date("2026-01-01T12:00:00Z");
  await page.clock.install({ time: clockStart });
  await page.clock.pauseAt(new Date(clockStart.getTime() + 1000));
  await input.fill("暂");
  await page.clock.runFor(100);
  await input.fill("暂不");
  await page.clock.runFor(100);
  await input.fill(query);
  await page.clock.runFor(249);
  expect(terms).toEqual([]);
  await expect(page.getByText("正在搜索正文…")).toBeVisible();
  const settled = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === base + "/search" && url.searchParams.get("q") === query;
  });
  await page.clock.runFor(1);
  expect((await settled).status()).toBe(200);
  expect(terms).toEqual([query]);
});

test("search shows errors and retries the same term", async ({ page }) => {
  const { base, input } = await openTestWorkspace(page);
  await openWorkspaceSearch(page);
  const terms: string[] = [];
  const query = "暂不可用终词";
  await page.route((url) => url.pathname === base + "/search", async (route) => {
    terms.push(new URL(route.request().url()).searchParams.get("q") ?? "");
    if (terms.length === 1) {
      await route.fulfill({ status: 503, json: { detail: "搜索暂不可用。" } });
    } else {
      await route.continue();
    }
  });

  await input.fill(query);
  await expect(page.getByRole("alert")).toHaveText("正文搜索暂时不可用：搜索暂不可用。");
  expect(terms).toEqual([query]);
  await expect(input).toHaveValue(query);
  const retry = page.getByRole("button", { name: "重试搜索" });
  await expect(retry).toBeEnabled();
  await retry.press("Enter");
  await expect(page.getByText("没有匹配的页面或文件夹。")).toBeVisible();
  expect(terms).toEqual([query, query]);
});

test("recovers drafts across reload and tab close, retaining failures and edits made while saving", async ({ page, context }) => {
  const { base, headers } = await openTestWorkspace(page);
  const created = await page.request.post(base + "/nodes", {
    headers, data: { kind: "page", title: "草稿恢复验收", parent_id: null },
  });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const path = `${base}/pages/${id}`;
  const pattern = `**${path}`;
  const body = (tab: Page) => tab.getByRole("textbox", { name: "页面正文" });
  const save = (tab: Page) => tab.getByRole("button", { name: "保存正文" });
  const recovery = (tab: Page) => tab.getByRole("region", { name: "本机草稿" });
  async function open(tab: Page) {
    await tab.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
    await enterPageEditing(tab);
  }
  async function recover(tab: Page) {
    await expect(recovery(tab)).toContainText("基于版本 1");
    await recovery(tab).getByRole("button", { name: "恢复草稿" }).click();
    await expect(body(tab)).toHaveText("跨会话的本机草稿");
    await expect(tab.getByText("草稿已保存在本机")).toBeVisible();
  }

  await page.reload();
  await open(page);
  await body(page).click();
  await page.keyboard.insertText("跨会话的本机草稿");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.reload();
  await open(page);
  await expect(body(page)).toHaveText("");
  await recover(page);

  await page.route(pattern, async (route) => {
    if (route.request().method() === "PUT") {
      await route.fulfill({ status: 503, json: { detail: "保存暂不可用。" } });
    } else {
      await route.continue();
    }
  });
  await save(page).click();
  await expect(page.getByRole("alert")).toHaveText("保存暂不可用。");
  await expect(body(page)).toHaveText("跨会话的本机草稿");
  const beforeSave = await page.request.get(path, { headers });
  expect(await beforeSave.json()).toMatchObject({ version: 1 });
  await page.close();

  const reopened = await context.newPage();
  await openTestWorkspace(reopened);
  await open(reopened);
  await recover(reopened);
  let releaseSave!: () => void;
  const waitToSave = new Promise<void>((resolve) => { releaseSave = resolve; });
  await reopened.route(pattern, async (route) => {
    if (route.request().method() === "PUT") await waitToSave;
    await route.continue();
  });
  const outgoing = reopened.waitForRequest((request) => new URL(request.url()).pathname === path && request.method() === "PUT");
  await save(reopened).click();
  try {
    const request = await outgoing;
    expect(request.postDataJSON().version).toBe(1);
    await expect(reopened.getByText("正在保存…")).toBeVisible();
    await body(reopened).press("End");
    await reopened.keyboard.insertText("，提交后继续写");
  } finally {
    releaseSave();
  }
  await expect(reopened.getByText("正文版本 2", { exact: true })).toBeVisible();
  await expect(reopened.getByText("草稿已保存在本机")).toBeVisible();
  await expect(reopened.getByText("草稿已保存在本机")).toBeVisible();
  const saved = await (await reopened.request.get(path, { headers })).json();
  expect(saved.blocks[0].content[0].text).toBe("跨会话的本机草稿");
  reopened.once("dialog", (dialog) => dialog.accept());
  await reopened.reload();
  await open(reopened);
  await expect(body(reopened)).toHaveText("跨会话的本机草稿");
  await expect(recovery(reopened)).toContainText("基于版本 2");
  await recovery(reopened).getByRole("button", { name: "恢复草稿" }).click();
  await expect(body(reopened)).toHaveText("跨会话的本机草稿，提交后继续写");
  await save(reopened).click();
  await expect(reopened.getByText("正文版本 3", { exact: true })).toBeVisible();
  await expect(reopened.getByText("已保存", { exact: true })).toBeVisible();
  await reopened.reload();
  await open(reopened);
  await expect(recovery(reopened)).toHaveCount(0);
  await expect(body(reopened)).toHaveText("跨会话的本机草稿，提交后继续写");
});

test("compares full history, refuses a competing restore, retains the stale draft, and appends restored content", async ({ page, playwright }) => {
  const { base, headers } = await openTestWorkspace(page);
  const created = await page.request.post(base + "/nodes", {
    headers, data: { kind: "page", title: "历史恢复验收", parent_id: null },
  });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const path = `${base}/pages/${id}`;
  const secondSession = await playwright.request.newContext({ baseURL: new URL(page.url()).origin, extraHTTPHeaders: headers });
  const body = page.getByRole("textbox", { name: "页面正文" });
  const restore = page.getByRole("button", { name: "恢复为新版本" });
  const history = page.getByRole("region", { name: "历史版本", exact: true });
  const selectVersion = (version: number) => history.getByRole("button", { name: new RegExp(`^版本 ${version} `) }).click();
  const selectPage = () => page.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  const serverWrite = async (version: number, text: string) => {
    const response = await secondSession.put(path, { data: {
      version, blocks: [{
        id: "server-body", type: "paragraph", props: {}, children: [],
        content: [{ type: "text", text, styles: { bold: true } }],
      }],
    } });
    expect(response.status()).toBe(200);
  };
  try {
    await serverWrite(1, "早期完整正文");
    await page.reload();
    await selectPage();
    await expect(body).toHaveText("早期完整正文");
    await enterPageEditing(page);
    await body.press("End");
    await page.keyboard.insertText("，我的未保存草稿");
    await expect(page.getByText("草稿已保存在本机")).toBeVisible();
    await expect(page.getByText("草稿已保存在本机")).toBeVisible();
    await serverWrite(2, "当前服务器正文");
    page.once("dialog", (dialog) => dialog.accept());
    await page.reload();
    await selectPage();
    await expect(body).toHaveText("当前服务器正文");
    const candidate = page.getByRole("region", { name: "本机草稿" });
    await expect(candidate).toContainText("与已保存版本不同");
    await candidate.getByRole("button", { name: "恢复草稿" }).click();
    await expect(body).toHaveText("早期完整正文，我的未保存草稿");
    await enterPageEditing(page);
    await expect(page.getByRole("button", { name: "保存正文" })).toBeDisabled();

    await page.getByRole("button", { name: "历史版本", exact: true }).click();
    await selectVersion(2);
    await expect(history.locator("time")).toHaveCount(3);
    await expect(history.getByRole("button", { name: /^版本 3 / })).toContainText("当前版本");
    await history.getByRole("checkbox", { name: "对比当前版本" }).check();
    const previous = history.getByRole("region", { name: "历史版本 2" });
    await expect(previous).toContainText("早期完整正文");
    await expect(previous.getByRole("textbox")).not.toBeEditable();
    await expect(previous.getByRole("textbox")).toHaveAttribute("contenteditable", "false");
    await expect(history.getByRole("region", { name: "当前已保存版本 3" })).toContainText("当前服务器正文");
    await expect(body).toHaveText("早期完整正文，我的未保存草稿");
    await test.info().attach("history-comparison", { body: await page.screenshot(), contentType: "image/png" });

    const restoreRequests: number[] = [];
    page.on("response", (response) => {
      if (new URL(response.url()).pathname === `${path}/revisions/2/restore`) restoreRequests.push(response.status());
    });
    page.once("dialog", (dialog) => dialog.dismiss());
    await restore.click();
    expect(restoreRequests).toEqual([]);
    await expect(body).toHaveText("早期完整正文，我的未保存草稿");
    await expect(history.getByRole("button", { name: /^版本 3 / })).toContainText("当前版本");
    await serverWrite(3, "恢复前抢先保存");
    page.once("dialog", (dialog) => dialog.accept());
    await restore.click();
    await expect(history.getByRole("alert")).toContainText("当前正文版本已变化");
    expect(restoreRequests).toEqual([409]);
    await expect(body).toHaveText("早期完整正文，我的未保存草稿");
    await expect(history.getByRole("region", { name: "当前已保存版本 4" })).toContainText("恢复前抢先保存");
    await expect(history.getByRole("button", { name: /^版本 4 / })).toContainText("当前版本");
    await expect(history.locator("time")).toHaveCount(4);

    page.once("dialog", (dialog) => dialog.accept());
    await page.reload();
    await selectPage();
    await candidate.getByRole("button", { name: "恢复草稿" }).click();
    await expect(body).toHaveText("早期完整正文，我的未保存草稿");
    await enterPageEditing(page);
    await page.getByRole("button", { name: "历史版本", exact: true }).click();
    await selectVersion(2);
    page.once("dialog", (dialog) => {
      expect(dialog.message()).toContain("恢复成功后会丢弃编辑器中未保存的内容");
      return dialog.accept();
    });
    await restore.click();
    await expect(page.getByText("正文版本 5", { exact: true })).toBeVisible();
    await expect(page.getByText("已保存", { exact: true })).toBeVisible();
    expect(restoreRequests).toEqual([409, 200]);
    await expect(history.locator("time")).toHaveCount(5);
    await expect(history.getByRole("button", { name: /^版本 5 / })).toContainText("当前版本");
    await selectVersion(3);
    await expect(history.getByRole("region", { name: "历史版本 3" })).toContainText("当前服务器正文");
    await selectVersion(2);
    await expect(previous).toContainText("早期完整正文");
    await expect(body).toHaveText("早期完整正文");
    await test.info().attach("history-after-restore", { body: await page.screenshot(), contentType: "image/png" });
    await page.reload();
    await selectPage();
    await expect(body).toHaveText("早期完整正文");
    await expect(body.locator("strong")).toHaveText("早期完整正文");
    await expect(candidate).toHaveCount(0);
    await expect(page.getByText("正文版本 5", { exact: true })).toBeVisible();
  } finally {
    await secondSession.dispose();
  }
});

test("inserts stable page links and follows backlinks through rename, move and trash", async ({ page }) => {
  const { base, headers } = await openTestWorkspace(page);
  async function create(kind: "page" | "folder", title: string, parent_id: string | null = null) {
    const response = await page.request.post(base + "/nodes", { headers, data: { kind, title, parent_id } });
    expect(response.status()).toBe(201);
    return (await response.json()).id as string;
  }

  const original = await create("folder", "内链原位置");
  const destination = await create("folder", "内链新位置");
  const source = await create("page", "内链验收来源");
  const target = await create("page", "内链验收目标", original);
  await create("page", "内链验收目标", destination);
  await page.reload();
  const body = page.getByRole("textbox", { name: "页面正文" });
  const title = page.getByRole("heading", { level: 1 });
  const tree = page.getByRole("navigation", { name: "知识库" });
  const backlinks = page.getByRole("region", { name: "反向引用" });
  const select = (id: string) => tree.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`).click();
  const nodeButton = (id: string) => tree.locator(`[data-node-id="${id}"] > .knowledge-row .tree-node`);
  const follow = (name: string) => body.getByRole("link", { name, exact: true }).first().click();
  const save = page.getByRole("button", { name: "保存正文" });

  async function openBacklinks() {
    const options = page.locator(".page-options");
    if (!(await options.evaluate((element) => (element as HTMLDetailsElement).open))) {
      await options.locator(":scope > summary").click();
    }
    const section = options.locator("details.page-backlinks");
    if (!(await section.evaluate((element) => (element as HTMLDetailsElement).open))) {
      await section.locator(":scope > summary").click();
    }
    await expect(backlinks).toBeVisible();
  }

  async function insert() {
    await enterPageEditing(page);
    await page.getByRole("button", { name: "插入页面链接", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "插入页面链接" });
    await picker.getByLabel("搜索目标页面").fill("内链验收目标");
    const options = picker.getByRole("button", { name: "链接到 内链验收目标" });
    await expect(options).toHaveCount(2);
    await options.filter({ hasText: "内链原位置" }).click();
    await expect(picker).toHaveCount(0);
  }

  async function trashSelected() {
    await clickWorkspaceNodeAction(page, "删除");
    const dialog = page.getByRole("dialog", { name: "移入回收站" });
    await dialog.getByRole("button", { name: "确认移入回收站" }).click();
    await expect(dialog).toHaveCount(0);
  }

  async function restoreTrashed(name: string) {
    await page.getByRole("button", { name: "回收站", exact: true }).click();
    await page.getByRole("button", { name: `恢复 ${name}`, exact: true }).click();
    await expect(title).toHaveText(name);
  }

  await select(source);
  await body.click();
  await page.keyboard.insertText("两次引用 ");
  await insert();
  await body.press("End");
  await insert();
  await expect(body.getByRole("link", { name: "内链验收目标" })).toHaveCount(2);
  page.once("dialog", (dialog) => dialog.dismiss());
  await follow("内链验收目标");
  await expect(title).toHaveText("内链验收来源");
  await save.click();
  await expect(page.getByText("正文版本 2", { exact: true })).toBeVisible();
  await follow("内链验收目标");
  await expect(nodeButton(target)).toHaveAttribute("aria-current", "true");
  await openBacklinks();
  await expect(backlinks.getByRole("heading")).toHaveText("反向引用（1）");
  await expect(backlinks.getByRole("button")).toHaveCount(1);
  await backlinks.getByRole("button", { name: "打开引用来源 内链验收来源" }).click();
  await expect(title).toHaveText("内链验收来源");

  await follow("内链验收目标");
  await clickWorkspaceNodeAction(page, "重命名");
  await page.getByLabel("名称", { exact: true }).fill("内链改名目标");
  await page.getByRole("button", { name: "保存名称" }).click();
  await expect(title).toHaveText("内链改名目标");
  await clickWorkspaceNodeAction(page, "移动");
  const move = page.getByRole("dialog", { name: "移动节点" });
  await move.getByLabel("目标位置").selectOption(destination);
  await move.getByRole("button", { name: "确认移动" }).click();
  await expect(move).toHaveCount(0);

  await select(source);
  await expect(title).toHaveText("内链验收来源");
  await expect(nodeButton(source)).toHaveAttribute("aria-current", "true");
  await expect(body.getByRole("link", { name: "内链改名目标" })).toHaveCount(2);
  await expect(page.getByText("正文版本 2", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "历史版本", exact: true }).click();
  const history = page.getByRole("region", { name: "历史版本", exact: true });
  await expect(history.getByRole("link", { name: "内链改名目标" })).toHaveCount(2);
  await page.getByRole("button", { name: "历史版本", exact: true }).click();
  await follow("内链改名目标");
  await expect(tree.locator(`[data-node-id="${destination}"] [data-node-id="${target}"]`)).toBeVisible();
  await test.info().attach("backlinks", { body: await page.screenshot(), contentType: "image/png" });
  await trashSelected();
  await select(source);
  await expect(body.locator('[data-link-status="trash"]')).toHaveCount(2);
  await expect(body.getByRole("link", { name: "内链改名目标" })).toHaveCount(0);
  await restoreTrashed("内链改名目标");
  await openBacklinks();
  await expect(backlinks.getByRole("heading")).toHaveText("反向引用（1）");

  await select(source);
  await trashSelected();
  await select(target);
  await openBacklinks();
  await expect(backlinks.getByText("暂无反向引用。")).toBeVisible();
  await restoreTrashed("内链验收来源");
  await follow("内链改名目标");
  await openBacklinks();
  await expect(backlinks.getByRole("heading")).toHaveText("反向引用（1）");
  await trashSelected();
  await page.getByRole("button", { name: "回收站", exact: true }).click();
  await page.getByRole("button", { name: "清空回收站", exact: true }).click();
  await page.getByRole("button", { name: "确认永久清空" }).click();
  await expect(page.getByText("回收站是空的。")).toBeVisible();
  await select(source);
  const broken = body.locator('[data-link-status="missing"]');
  await expect(broken).toHaveCount(2);
  await expect(broken.first()).toHaveText("内链验收目标 · 链接失效");
  await expect(page.getByText("正文版本 2", { exact: true })).toBeVisible();
  await test.info().attach("broken-links", { body: await page.screenshot(), contentType: "image/png" });
});
