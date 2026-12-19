import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { KnowledgeNode, WorkspaceSummary } from "../src/workspace-api";

const editor = (page: Page) => page.getByRole("textbox", { name: "页面正文" });
const tree = (page: Page) => page.getByRole("navigation", { name: "知识库", exact: true });
const row = (page: Page, id: string) => tree(page).locator(`[data-node-id="${id}"] > .knowledge-row > .tree-node`);
const recents = (page: Page) => page.getByRole("navigation", { name: "最近打开" });

async function editPage(page: Page) {
  const edit = page.getByRole("button", { name: "编辑页面" });
  await expect(edit).toBeVisible();
  await edit.click();
  await expect(page.getByRole("button", { name: "完成阅读" })).toBeVisible();
  await expect(page.locator(".page-editor")).toHaveAttribute("data-edit-mode", "edit");
  await expect(editor(page)).toBeEditable();
}

async function nodeAction(page: Page, label: string) {
  await page.locator(".workspace-more-menu > summary").click();
  await page.getByRole("menu").getByRole("menuitem", { name: label === "删除" ? "移入回收站" : label, exact: true }).click();
}

async function enter(page: Page) {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN!;
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const [response] = await Promise.all([
    page.waitForResponse((reply) => new URL(reply.url()).pathname === "/api/workspaces/default"),
    page.getByRole("button", { name: "进入 Workspace" }).click(),
  ]);
  expect(response.status()).toBe(200);
  const scope: WorkspaceSummary = await response.json();
  const base = `/api/workspaces/${scope.id}`;
  const headers = { Authorization: `Bearer ${token}` };
  return {
    scope, base, headers,
    async create(kind: KnowledgeNode["kind"], title: string, parent_id: string | null = null): Promise<KnowledgeNode> {
      const reply = await page.request.post(base + "/nodes", { headers, data: { kind, title, parent_id } });
      expect(reply.status()).toBe(201);
      return reply.json();
    },
  };
}

test("locates duplicate titles and folders with the keyboard, protecting the current draft", async ({ page }) => {
  const { scope, create, base, headers } = await enter(page);
  const a = await create("folder", "定位 A");
  const b = await create("folder", "定位 B");
  const first = await create("page", "重复定位页", a.id);
  const second = await create("page", "重复定位页", b.id);
  await create("page", "即将失效定位页");

  const open = page.locator(".global-search-trigger");
  const dialog = page.getByRole("dialog", { name: "快速定位", exact: true });
  const input = dialog.getByRole("combobox", { name: "搜索知识库" });
  await open.focus();
  await page.keyboard.press("Control+k");
  await expect(input).toBeFocused();
  await input.fill("重复定位页");
  const options = dialog.getByRole("option");
  await expect(options).toHaveCount(2);
  await expect(options.first().locator("small").first()).toHaveText(`页面标题 · ${scope.name} / ${a.title}`);
  await expect(options.last().locator("small").first()).toHaveText(`页面标题 · ${scope.name} / ${b.title}`);
  await test.info().attach("title-locator", { body: await dialog.screenshot(), contentType: "image/png" });
  await input.press("ArrowDown");
  await expect(options.last()).toHaveAttribute("aria-selected", "true");
  await input.press("Enter");
  await expect(dialog).toHaveCount(0);
  await expect(open).toBeFocused();
  await expect(row(page, second.id)).toHaveAttribute("aria-current", "true");
  await expect(row(page, first.id)).toHaveCount(0);
  await editPage(page);
  await editor(page).press("End");
  await page.keyboard.insertText("正文独有定位词");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await open.click();
  await input.fill("正文独有定位词");
  await expect(dialog.getByText("没有匹配的页面或文件夹。")).toBeVisible();
  await input.fill(a.title);
  await expect(options.first()).toContainText("文件夹 · ");
  // Keep the cancel/accept policy deterministic here. Chromium's native dialog
  // can be auto-handled during the concurrent SPA rerender, making a second
  // Playwright dialog handler race with the browser rather than test navigation.
  await page.evaluate(() => {
    let calls = 0;
    window.confirm = () => ++calls > 1;
  });
  const folderRefresh = page.waitForResponse((response) => response.request().method() === "GET"
    && new URL(response.url()).pathname === `${base}/nodes`);
  await input.press("Enter");
  await folderRefresh;
  await expect(dialog).toBeVisible();
  await expect(options.first()).toHaveAttribute("aria-disabled", "false");
  await expect(editor(page)).toHaveText("正文独有定位词");
  await input.press("Enter");
  await expect(dialog).toHaveCount(0);
  await expect(row(page, a.id)).toHaveAttribute("aria-current", "true");
  await expect(row(page, first.id)).toBeVisible();
  await open.click();
  await input.fill("即将失效定位页");
  await expect(options).toHaveCount(1);
  const nodes = await (await page.request.get(base + "/nodes", { headers })).json() as KnowledgeNode[];
  const stale = nodes.find((node) => node.title === "即将失效定位页")!;
  expect((await page.request.delete(base + "/nodes/" + stale.id, { headers })).status()).toBe(204);
  await input.press("Enter");
  await expect(dialog.getByRole("alert")).toContainText("该节点已不可用");
  await expect(options).toHaveCount(0);
  await input.press("Escape");
  await expect(open).toBeFocused();
});

test("migrates the same old draft across two tabs and preserves the losing tab in a save conflict", async ({ page, context }) => {
  const { scope, base, headers, create } = await enter(page);
  const note = await create("page", "IndexedDB 双标签页");
  const second = await context.newPage();
  await enter(second);
  const key = `folio.page-draft.v1/${scope.owner_id}/${scope.id}/${note.id}/previous`;
  const original = "旧版草稿";
  await page.evaluate(({ key, original }) => localStorage.setItem(key, JSON.stringify({
    id: "previous", stamp: "old", updatedAt: 1, baseVersion: 1,
    blocks: [{ id: "legacy-body", type: "paragraph", props: {}, children: [], content: [{ type: "text", text: original, styles: {} }] }],
  })), { key, original });
  await page.reload();
  await Promise.all([row(page, note.id).click(), row(second, note.id).click()]);
  const recovery = (tab: Page) => tab.getByRole("region", { name: "本机草稿" });
  for (const tab of [page, second]) await expect(recovery(tab).getByRole("button", { name: "恢复草稿" })).toHaveCount(1);
  expect(await page.evaluate((key) => localStorage.getItem(key), key)).toBeNull();
  await page.bringToFront();
  await recovery(page).getByRole("button", { name: "恢复草稿" }).click();
  await expect(editor(page)).toHaveText(original);
  await editPage(page);
  const firstEdit = "，标签页 A 新输入";
  await editor(page).press("End");
  await editor(page).pressSequentially(firstEdit);
  await expect(editor(page)).toHaveText(original + firstEdit);
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  await second.bringToFront();
  await editPage(second);
  await editor(second).press("End");
  await editor(second).pressSequentially("独立草稿 B");
  await expect(second.getByText("草稿已保存在本机")).toBeVisible();
  await page.bringToFront();
  await page.getByRole("button", { name: "保存正文" }).click();
  await expect(page.getByText("正文版本 2", { exact: true })).toBeVisible();
  await second.bringToFront();
  const [conflict] = await Promise.all([
    second.waitForResponse((response) => new URL(response.url()).pathname === `${base}/pages/${note.id}`
      && response.request().method() === "PUT"),
    second.getByRole("button", { name: "保存正文" }).click(),
  ]);
  expect(conflict.status()).toBe(409);
  await expect(second.getByText("其他会话已保存更新。", { exact: false })).toBeVisible();
  await expect(editor(second)).toHaveText("独立草稿 B");
  second.once("dialog", (prompt) => prompt.accept());
  await second.reload();
  await row(second, note.id).click();
  await expect(editor(second)).toHaveText(original + firstEdit);
  await expect(recovery(second).getByRole("button", { name: "恢复草稿" })).toHaveCount(1);
  await expect(recovery(second)).toContainText("与已保存版本不同");
  await recovery(second).getByRole("button", { name: "恢复草稿" }).click();
  await expect(editor(second)).toHaveText("独立草稿 B");
  await editPage(second);
  await expect(second.getByRole("button", { name: "保存正文" })).toBeDisabled();
  await test.info().attach("indexeddb-conflict", { body: await second.screenshot(), contentType: "image/png" });
  expect(await (await page.request.get(`${base}/pages/${note.id}`, { headers })).json()).toMatchObject({
    version: 2,
    blocks: [{ content: [{ text: original + firstEdit }] }],
  });
});

test("reopens recent page IDs and keeps breadcrumbs current after a move and rename", async ({ page }) => {
  const { create, base, headers } = await enter(page);
  const folder = await create("folder", "原目录");
  const target = await create("folder", "移动后目录");
  const parent = await create("page", "父页面", folder.id);
  const child = await create("page", "面包屑子页", parent.id);
  const unvisited = await create("page", "未访问页面");
  await page.reload();
  await tree(page).getByRole("button", { name: "展开 原目录", exact: true }).click();
  await tree(page).getByRole("button", { name: "展开 父页面", exact: true }).click();
  await row(page, child.id).click();
  await editPage(page);
  const path = page.getByRole("navigation", { name: "页面路径" });
  await expect(path).toContainText(parent.title);
  await path.getByRole("button", { name: parent.title }).click();
  await expect(row(page, parent.id)).toHaveAttribute("aria-current", "true");
  await expect(recents(page).getByRole("button").first()).toContainText(parent.title);
  await editPage(page);
  await editor(page).click();
  await editor(page).press("End");
  await page.keyboard.insertText("确认离开前保留");
  await expect(page.getByText("草稿已保存在本机")).toBeVisible();
  page.once("dialog", (prompt) => prompt.dismiss());
  await recents(page).getByRole("button", { name: /面包屑子页/ }).click();
  await expect(editor(page)).toHaveText("确认离开前保留");
  await expect(recents(page).getByRole("button").first()).toContainText(parent.title);

  for (const data of [{ title: "重命名父页面" }, { parent_id: target.id }]) {
    expect((await page.request.patch(`${base}/nodes/${parent.id}`, { headers, data })).status()).toBe(200);
  }
  page.once("dialog", (prompt) => prompt.accept());
  await page.reload();
  const renamedRecent = recents(page).getByRole("button", { name: /^重命名父页面 / });
  await expect(renamedRecent).toContainText(target.title);
  await recents(page).getByRole("button", { name: /面包屑子页/ }).click();
  await expect(path).toContainText("移动后目录");
  await expect(path).toContainText("重命名父页面");
  await expect(row(page, child.id)).toHaveAttribute("aria-current", "true");
  await test.info().attach("breadcrumb-and-recents", { body: await page.screenshot(), contentType: "image/png" });

  await page.route(`**${base}/pages/${unvisited.id}`, (route) => route.fulfill({ status: 503, json: { detail: "暂时无法读取" } }));
  await row(page, unvisited.id).click();
  await expect(page.getByText("暂时无法读取")).toBeVisible();
  await expect(recents(page).getByRole("button", { name: /未访问页面/ })).toHaveCount(0);
  const childRecent = recents(page).getByRole("button", { name: /^面包屑子页 / });
  await childRecent.click();
  await expect(row(page, child.id)).toHaveAttribute("aria-current", "true");
  await nodeAction(page, "删除");
  await page.getByRole("dialog", { name: "移入回收站" }).getByRole("button", { name: "确认移入回收站" }).click();
  await expect(childRecent).toHaveCount(0);
  await expect(renamedRecent).toBeVisible();
  await page.reload();
  await expect(renamedRecent).toBeVisible();
  await expect(childRecent).toHaveCount(0);
});
