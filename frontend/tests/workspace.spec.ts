import { expect, test } from "@playwright/test";

test("edits and reloads BlockNote JSON, converts Markdown, and renders the SDK tool stream", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Folio 项目启动笔记" })).toBeVisible();
  await expect(page.getByText("Mock 模型")).toBeVisible();

  const callout = page.locator('.note-callout[data-tone="sage"]');
  await expect(callout).toContainText("Agent 读取的是上次保存的版本");
  const firstParagraph = page.locator(".bn-editor .bn-block-content[data-content-type=paragraph]").first();
  await firstParagraph.click();
  await page.keyboard.press("End");
  await page.keyboard.insertText(" 集成验证保留这段文字。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();
  await page.reload();
  await expect(firstParagraph).toContainText("集成验证保留这段文字。");
  await expect(callout).toBeVisible();

  await page.getByRole("button", { name: "读取示例笔记", exact: true }).click();
  await expect(page.getByTestId("note-tool")).toBeVisible();
  await expect(page.getByTestId("note-tool").getByRole("link")).toContainText("v2");
  await expect(page.locator(".assistant-message")).toContainText("集成验证保留这段文字。");
  await expect(page.getByRole("button", { name: "停止" })).toHaveCount(0);

  await page.getByText("Markdown 导入与导出").click();
  const markdown = page.getByLabel("Markdown 内容");
  await page.getByRole("button", { name: "导出正文" }).click();
  await expect(markdown).toHaveValue(/## 第一阶段目标/);
  await markdown.fill("## 导入的标题\n\n**粗体示例**");
  await page.getByRole("button", { name: "导入并替换正文" }).click();
  await expect(page.locator(".bn-editor")).toContainText("导入的标题");
  await expect(page.locator(".bn-editor strong")).toContainText("粗体示例");
  expect(errors).toEqual([]);
});

test("streams ordered tool and text events before the terminal event", async ({ page }) => {
  await page.goto("/");
  const frames = await page.evaluate(async () => {
    const response = await fetch("/api/agent/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: "读取示例笔记" }),
    });
    if (!response.ok || !response.body) throw new Error("Missing agent stream");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let content = "";
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      content += chunk.value;
    }
    return content.split("\n").filter(Boolean).map((line) => JSON.parse(line));
  });
  const types = frames.map((frame) => frame.type);
  expect(types[0]).toBe("tool-started");
  expect(types).toContain("tool-completed");
  expect(types.indexOf("text-delta")).toBeGreaterThan(types.indexOf("tool-completed"));
  expect(types.at(-1)).toBe("run-completed");
  expect(new Set(frames.map((frame) => frame.run_id)).size).toBe(1);
  expect(frames.map((frame) => frame.sequence)).toEqual(frames.map((_, index) => index + 1));
});
