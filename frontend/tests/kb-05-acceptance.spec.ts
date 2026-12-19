import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { strFromU8, strToU8, unzipSync, zipSync } from "fflate";
import { readFile } from "node:fs/promises";

type Node = { id: string; kind: "folder" | "page"; parent_id: string | null; title: string };

async function enter(page: Page) {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  const [response] = await Promise.all([
    page.waitForResponse((reply) => new URL(reply.url()).pathname === "/api/workspaces/default"),
    page.getByRole("button", { name: "进入 Workspace" }).click(),
  ]);
  expect(response.status()).toBe(200);
  const workspace = await response.json();
  const base = `/api/workspaces/${workspace.id}`;
  const headers = { Authorization: `Bearer ${token}` };
  return {
    base,
    async create(kind: Node["kind"], title: string, parent_id: string | null = null): Promise<Node> {
      const reply = await page.request.post(`${base}/nodes`, { headers, data: { kind, title, parent_id } });
      expect(reply.status()).toBe(201);
      return reply.json();
    },
    async nodes(): Promise<Node[]> {
      const reply = await page.request.get(`${base}/nodes`, { headers });
      expect(reply.status()).toBe(200);
      return reply.json();
    },
    async saveFixture(id: string, targets: Node[]) {
      const reply = await page.request.put(`${base}/pages/${id}`, { headers, data: {
        version: 1,
        blocks: [{ id: "kb05-export-body", type: "paragraph", props: {}, children: [], content: [
          { type: "text", text: "验收正文 ", styles: {} },
          ...targets.map((target) => ({ type: "folioPageLink", props: { pageId: target.id, titleSnapshot: target.title } })),
        ] }],
      } });
      expect(reply.status()).toBe(200);
    },
    async read(id: string) {
      const reply = await page.request.get(`${base}/pages/${id}`, { headers });
      expect(reply.status()).toBe(200);
      return reply.json();
    },
  };
}

function tree(page: Page) {
  return page.getByRole("navigation", { name: "知识库" });
}

function pick(page: Page, id: string) {
  return tree(page).locator(`[data-node-id="${id}"] > .knowledge-row > .tree-node`).click();
}

async function editPage(page: Page) {
  const edit = page.getByRole("button", { name: "编辑页面" });
  await expect(edit).toBeVisible();
  await edit.click();
  await expect(page.getByRole("button", { name: "完成阅读" })).toBeVisible();
  await expect(page.locator(".page-editor")).toHaveAttribute("data-edit-mode", "edit");
  await expect(page.getByRole("textbox", { name: "页面正文" })).toBeEditable();
}

async function workspaceAction(page: Page, label: string) {
  const menu = page.locator(".workspace-more-menu");
  if (!await menu.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await menu.locator(":scope > summary").click();
  }
  await page.getByRole("menu").getByRole("button", { name: label, exact: true }).click();
}

async function nodeAction(page: Page, label: string) {
  await page.locator(".workspace-more-menu > summary").click();
  await page.getByRole("menu").getByRole("menuitem", { name: label === "删除" ? "移入回收站" : label, exact: true }).click();
}

test("KB-05 acceptance: two tabs can copy a trashed page draft and detect the restored revision conflict", async ({ page: first, context }) => {
  const workspace = await enter(first);
  const node = await workspace.create("page", "双标签页草稿验收");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const second = await context.newPage();
  await enter(second);
  await first.reload();
  await first.bringToFront();
  await pick(first, node.id);
  await expect(first.getByRole("heading", { level: 1, name: node.title })).toBeVisible();
  await first.bringToFront();
  await editPage(first);
  const editor = first.locator(".bn-editor");
  const draft = "标签页 A 未保存的最后一次输入";
  await editor.click();
  await editor.press("End");
  await first.keyboard.insertText(draft);
  await expect(first.getByText("有未保存的修改")).toBeVisible();

  await pick(second, node.id);
  await nodeAction(second, "删除");
  await second.getByRole("button", { name: "确认移入回收站" }).click();
  await expect(tree(second).locator(`[data-node-id="${node.id}"]`)).toHaveCount(0);
  await first.bringToFront();
  await first.getByRole("button", { name: "保存正文", exact: true }).click();
  await expect(first.getByText("页面已移入回收站。")).toBeVisible();
  await expect(editor).toBeVisible();
  await expect(editor).toHaveText(draft);
  await first.getByRole("button", { name: "复制草稿 JSON", exact: true }).click();
  await expect(first.getByText("草稿 JSON 已复制。")).toBeVisible();
  const clipboard = await first.evaluate(() => navigator.clipboard.readText());
  expect(JSON.parse(clipboard)[0].content).toContainEqual(expect.objectContaining({ text: draft }));

  await second.bringToFront();
  await second.getByRole("button", { name: "回收站", exact: true }).click();
  await second.getByRole("button", { name: `恢复 ${node.title}` }).click();
  await editPage(second);
  await second.getByRole("textbox", { name: "页面正文" }).press("End");
  const remote = "标签页 B 恢复后保存的新正文";
  await second.keyboard.insertText(remote);
  await second.getByRole("button", { name: "保存正文", exact: true }).click();
  await expect(second.getByText("正文版本 2", { exact: true })).toBeVisible();
  await first.bringToFront();
  await first.getByRole("button", { name: "重新检查页面" }).click();
  await expect(first.getByText("其他会话已保存更新。", { exact: false })).toBeVisible();
  await expect(editor).toHaveText(draft);
  await expect(first.getByRole("button", { name: "保存正文", exact: true })).toBeDisabled();
  expect(await workspace.read(node.id)).toMatchObject({ version: 2, blocks: [{ content: [{ text: remote }] }] });
  await first.screenshot({ path: test.info().outputPath("draft-conflict.png") });
});

test("KB-05 acceptance: a Markdown download resolves itself and workspace ZIP links resolve across directories", async ({ page }) => {
  const workspace = await enter(page);
  const left = await workspace.create("folder", "验收导出来源");
  const right = await workspace.create("folder", "验收导出目标");
  const source = await workspace.create("page", "CON", left.id);
  const target = await workspace.create("page", "目标 笔记", right.id);
  await workspace.saveFixture(source.id, [source, target]);
  await page.reload();
  await tree(page).getByRole("button", { name: `展开 ${left.title}`, exact: true }).click();
  await pick(page, source.id);
  await page.locator(".page-options > summary").click();

  const [single] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("button", { name: "导出 Markdown", exact: true }).click(),
  ]);
  expect(single.suggestedFilename()).toBe("_CON.md");
  const markdown = await readFile(await single.path(), "utf8");
  const selfLink = markdown.match(/\[CON\]\(([^)]+)\)/)?.[1];
  expect(selfLink).toBe("./_CON.md");
  expect(new URL(selfLink!, "https://fixture.invalid/" + single.suggestedFilename()).pathname).toBe("/_CON.md");
  expect(markdown).toContain("目标 笔记（未随此文件导出）");
  expect(markdown).not.toMatch(/\[目标 笔记\]\(/);

  const [archive] = await Promise.all([
    page.waitForEvent("download"), workspaceAction(page, "导出 Workspace"),
  ]);
  const entries = unzipSync(await readFile(await archive.path()));
  const sourcePath = `${left.title}/_CON.md`;
  const targetPath = `${right.title}/${target.title}.md`;
  expect(entries[sourcePath]).toBeDefined();
  expect(entries[targetPath]).toBeDefined();
  const crossLink = strFromU8(entries[sourcePath]).match(/\[目标 笔记\]\(([^)]+)\)/)?.[1];
  expect(crossLink).toMatch(/^\.\.\//);
  const resolved = decodeURIComponent(new URL(crossLink!, "https://fixture.invalid/" + sourcePath).pathname).slice(1);
  expect(resolved).toBe(targetPath);
  expect(strFromU8(entries[resolved])).toContain(`title: ${target.title}`);
  await test.info().attach("single-page.md", { body: markdown, contentType: "text/markdown" });
  await test.info().attach("workspace-source.md", { body: strFromU8(entries[sourcePath]), contentType: "text/markdown" });
});

test("KB-05 acceptance: nested same-name ZIP branches are skipped or renamed with their references", async ({ page }) => {
  const workspace = await enter(page);
  const title = "验收同名目录";
  const branchA = "a-甲分支";
  const branchB = "b-乙分支";
  const nestedPath = `${branchB}/子目录`;
  const sourcePath = `${branchA}/来源.md`;
  const targetPath = `${nestedPath}/目标.md`;
  const emptyPath = `${branchB}/空目录`;
  const manifest = [
    { path: branchA, parent: null, title, kind: "folder" },
    { path: branchB, parent: null, title, kind: "folder" },
    { path: nestedPath, parent: branchB, title: "子目录", kind: "folder" },
    { path: emptyPath, parent: branchB, title: "空目录", kind: "folder" },
    { path: sourcePath, parent: branchA, title: "来源", kind: "page" },
    { path: targetPath, parent: nestedPath, title: "目标", kind: "page" },
  ];
  const archive = zipSync({
    [`${branchA}/`]: new Uint8Array(),
    [`${branchB}/`]: new Uint8Array(),
    [`${nestedPath}/`]: new Uint8Array(),
    [`${emptyPath}/`]: new Uint8Array(),
    [sourcePath]: strToU8(`[迁移目标](../${targetPath})`),
    [targetPath]: strToU8("# 乙分支目标正文"),
    ".folio-manifest.json": strToU8(JSON.stringify({ version: 1, nodes: manifest })),
  });
  const skip = await workspace.create("folder", "跳过策略目标");
  const rename = await workspace.create("folder", "改名策略目标");
  const skipExisting = await workspace.create("folder", title, skip.id);
  const renameExisting = await workspace.create("folder", title, rename.id);
  await page.reload();

  async function apply(policy: "skip" | "rename", destination: Node) {
    await workspaceAction(page, "导入 Markdown");
    const dialog = page.getByRole("dialog", { name: "导入 Markdown" });
    await dialog.getByLabel("导入位置").selectOption(destination.id);
    await dialog.getByLabel("重名处理").selectOption(policy);
    const planned = page.waitForResponse((reply) => new URL(reply.url()).pathname === `${workspace.base}/markdown/import/preview`);
    await dialog.getByLabel("Markdown 文件或 ZIP").setInputFiles({
      name: "验收-同名分支.zip", mimeType: "application/zip", buffer: Buffer.from(archive),
    });
    const response = await planned;
    expect(response.status()).toBe(200);
    const preview = await response.json();
    const actions = Object.fromEntries(preview.items.map((item: { path: string; action: string }) => [item.path, item.action]));
    expect(actions).toEqual({
      [branchA]: "reuse", [branchB]: policy, [sourcePath]: "create",
      [nestedPath]: policy === "skip" ? "skip" : "create",
      [targetPath]: policy === "skip" ? "skip" : "create",
      [emptyPath]: policy === "skip" ? "skip" : "create",
    });
    await expect(dialog.getByRole("region", { name: "导入预览" })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath(`import-${policy}.png`) });
    const applied = page.waitForResponse((reply) => new URL(reply.url()).pathname === `${workspace.base}/markdown/import/apply`);
    await dialog.getByRole("button", { name: "确认导入" }).click();
    const reply = await applied;
    expect(reply.status()).toBe(200);
    await dialog.getByRole("button", { name: "完成", exact: true }).click();
    const { created } = await reply.json();
    return Object.fromEntries(created.map((item: { path: string; id: string }) => [item.path, item.id])) as Record<string, string>;
  }

  const skipped = await apply("skip", skip);
  expect(Object.keys(skipped)).toEqual([sourcePath]);
  const skippedBody = await workspace.read(skipped[sourcePath]);
  expect(skippedBody.blocks[0].content).toMatchObject([{ type: "text", text: expect.stringContaining(targetPath) }]);
  expect((await workspace.nodes()).filter((node) => node.parent_id === skipExisting.id)).toMatchObject([{ id: skipped[sourcePath] }]);

  const renamed = await apply("rename", rename);
  const rows = new Map((await workspace.nodes()).map((node) => [node.id, node]));
  expect(rows.get(renamed[sourcePath])?.parent_id).toBe(renameExisting.id);
  expect(rows.get(renamed[branchB])).toMatchObject({ parent_id: rename.id, title: `${title} (2)`, kind: "folder" });
  expect(rows.get(renamed[nestedPath])?.parent_id).toBe(renamed[branchB]);
  expect(rows.get(renamed[emptyPath])?.parent_id).toBe(renamed[branchB]);
  expect(rows.get(renamed[targetPath])?.parent_id).toBe(renamed[nestedPath]);
  await tree(page).getByRole("button", { name: `展开 ${rename.title}`, exact: true }).click();
  const existingRow = tree(page).locator(`[data-node-id="${renameExisting.id}"]`);
  await existingRow.getByRole("button", { name: `展开 ${title}`, exact: true }).click();
  await pick(page, renamed[sourcePath]);
  await page.getByRole("link", { name: "目标", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "目标", exact: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "页面正文" })).toHaveText("乙分支目标正文");
  await expect(tree(page).locator(`[data-node-id="${renamed[targetPath]}"] > .knowledge-row .tree-node`))
    .toHaveAttribute("aria-current", "true");
});

test("KB-05 acceptance: a narrow viewport wraps a long title and supports editing and history", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  const workspace = await enter(page);
  const openKnowledgeNavigation = async () => {
    const openNavigation = page.getByRole("button", { name: "打开导航" });
    await expect(openNavigation).toBeVisible();
    await openNavigation.click();
    await expect(page.getByRole("main").getByRole("button", { name: "关闭导航" })).toHaveAttribute("aria-expanded", "true");
    await expect(tree(page)).toBeVisible();
  };
  await openKnowledgeNavigation();
  const title = "NarrowWrap".repeat(11);
  const node = await workspace.create("page", title);
  await page.reload();
  await openKnowledgeNavigation();
  await expect(tree(page).getByRole("button", { name: title, exact: true })).toBeVisible();
  await pick(page, node.id);
  const heading = page.getByRole("heading", { level: 1, name: title });
  await expect(heading).toBeVisible();
  const dimensions = await heading.evaluate((element) => ({
    height: element.getBoundingClientRect().height, lineHeight: parseFloat(getComputedStyle(element).lineHeight),
  }));
  expect(dimensions.height).toBeGreaterThan(dimensions.lineHeight * 1.5);
  const main = await page.getByRole("main").evaluate((element) => ({ width: element.clientWidth, scroll: element.scrollWidth }));
  expect(main.scroll).toBeLessThanOrEqual(main.width + 1);

  const editor = page.getByRole("textbox", { name: "页面正文" });
  await editPage(page);
  await editor.click();
  await editor.press("End");
  await page.keyboard.insertText("窄屏编辑保存成功");
  await page.getByRole("button", { name: "保存正文", exact: true }).click();
  await expect(page.getByText("正文版本 2", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "历史版本", exact: true }).press("Enter");
  await expect(page.getByRole("region", { name: "历史版本", exact: true })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("narrow-workspace.png") });
  await page.reload();
  await openKnowledgeNavigation();
  await expect(tree(page).getByRole("button", { name: title, exact: true })).toBeVisible();
  await tree(page).getByRole("button", { name: title, exact: true }).click();
  await expect(editor).toHaveText("窄屏编辑保存成功");
});
