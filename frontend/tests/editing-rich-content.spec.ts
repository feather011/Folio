import { expect, test } from "@playwright/test";

test("rich content renders, remains editable, and survives a Revision round trip", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // The cold Vite graph can take longer to emit `load`; wait for the document
  // commit, then let the following UI locators verify the app is interactive.
  await page.goto("/", { waitUntil: "commit" });
  await page.getByLabel("本机开发令牌").fill(token);
  const workspaceResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/workspaces/default"
    && response.request().method() === "POST");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const workspace = await (await workspaceResponse).json() as { id: string };
  const base = `/api/workspaces/${workspace.id}`;
  const headers = { Authorization: `Bearer ${token}` };
  const created = await page.request.post(`${base}/nodes`, { headers, data: { kind: "page", title: "富内容往返验收" } });
  expect(created.status()).toBe(201);
  const note = await created.json() as { id: string };
  const body = [
    { id: "rich-p", type: "paragraph", props: {}, children: [], content: [
      { type: "text", text: "数学：", styles: {} }, { type: "math", content: "x^2", styles: {} },
      { type: "text", text: "。", styles: {} },
    ] },
    { id: "rich-code", type: "codeBlock", props: { language: "typescript" }, children: [],
      content: [{ type: "text", text: "const folioAnswer: number = 42;", styles: {} }] },
    { id: "rich-math", type: "mathBlock", props: {}, children: [],
      content: [{ type: "text", text: "E = mc^2", styles: {} }] },
    { id: "rich-mermaid", type: "folioMermaid", props: { label: "" }, children: [],
      content: [{ type: "text", text: "graph TD\n  A[Read] --> B[Review]", styles: {} }] },
    { id: "rich-mermaid-hostile", type: "folioMermaid", props: { label: "" }, children: [],
      content: [{ type: "text", text: 'graph TD\n  A["<img src=x onerror=alert(1)>"] --> B[Safe]', styles: {} }] },
  ];
  const saved = await page.request.put(`${base}/pages/${note.id}`, { headers, data: { version: 1, blocks: body } });
  expect(saved.status()).toBe(200);
  await page.reload();
  await page.locator(`[data-node-id="${note.id}"] > .knowledge-row .tree-node`).click();
  await expect(page.locator(".katex").first()).toBeVisible();
  await expect(page.locator(".bn-editor .bn-block-content[data-content-type=codeBlock]")).toContainText("const folioAnswer");
  const diagrams = page.locator(".folio-mermaid-preview svg");
  await expect(diagrams).toHaveCount(2, { timeout: 15_000 });
  await expect(diagrams.first()).toBeVisible();
  await expect(diagrams.last()).toBeVisible();
  await expect(diagrams.first()).toContainText("Read");
  await expect(diagrams.first()).toContainText("Review");
  await expect(page.locator(".folio-mermaid-preview img, .folio-mermaid-preview svg [onerror], .folio-mermaid-preview svg [onclick]")).toHaveCount(0);
  await page.screenshot({
    path: test.info().outputPath("rich-document-reading.png"),
    fullPage: true,
  });

  await page.getByRole("button", { name: "编辑页面" }).click();
  const editor = page.getByRole("textbox", { name: "页面正文" });
  await editor.locator(".bn-block-content[data-content-type=paragraph]").first().click();
  await page.keyboard.press("End");
  await page.keyboard.insertText(" 往返后仍可继续编辑。");
  const put = page.waitForResponse((response) => response.request().method() === "PUT"
    && new URL(response.url()).pathname === `${base}/pages/${note.id}`);
  await page.getByRole("button", { name: "保存正文" }).click();
  expect((await put).status()).toBe(200);
  const persisted = await page.request.get(`${base}/pages/${note.id}`, { headers });
  expect(persisted.status()).toBe(200);
  const persistedPage = await persisted.json() as { blocks: Array<{ type: string; props: Record<string, unknown> }> };
  expect(persistedPage.blocks.find((block) => block.type === "codeBlock")?.props.language).toBe("typescript");
  await page.reload();
  await page.locator(`[data-node-id="${note.id}"] > .knowledge-row .tree-node`).click();
  await expect(page.locator(".bn-editor")).toContainText("往返后仍可继续编辑");
  await expect(page.locator(".folio-mermaid-preview svg")).toHaveCount(2, { timeout: 15_000 });

  // Render the same shared projection used by Agent messages in a real browser DOM.
  await page.goto("/tests/fixtures/rich-content.html");
  const chatDiagram = page.locator('section[aria-label="Agent chat fixture"] .folio-mermaid-preview svg');
  await expect(chatDiagram).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('section[aria-label="Agent chat fixture"] img, section[aria-label="Agent chat fixture"] svg [onerror], section[aria-label="Agent chat fixture"] svg [onclick]')).toHaveCount(0);
  await expect(page.locator('section[aria-label="Proposal preview fixture"] .folio-mermaid-preview svg')).toBeVisible();
  await expect(page.locator('section[aria-label="Malformed Mermaid fixture"] [role="status"]'))
    .toContainText("图表语法无法解析");
  await expect(page.locator('section[aria-label="Oversized Mermaid fixture"] [role="status"]'))
    .toContainText("源码过长");
  await expect(page.locator('section[aria-label="Legacy content fixture"] [role="alert"]'))
    .toContainText("尚未支持");
  expect(errors).toEqual([]);
});
