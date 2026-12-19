import { expect, test } from "@playwright/test";

test("Research web access is explicit, keyboard-operable, and disabled Runs make no provider request", async ({ page }) => {
  const externalRequests: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.hostname === "api.tavily.com" || url.hostname === "mcp.exa.ai") externalRequests.push(url.hostname);
  });

  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.getByRole("button", { name: "新建会话" }).click();
  const mode = panel.getByLabel("Agent 模式");
  await mode.selectOption("research");

  const web = panel.getByLabel("联网搜索公开网页");
  await expect(web).toBeChecked();
  await web.focus();
  await expect(panel.getByText(/查询会发送给免费搜索服务/)).toBeVisible();
  await page.keyboard.press("Space");
  await expect(web).not.toBeChecked();
  await panel.locator(".agent-tool-summary > summary").click();
  await expect(panel.getByText(/仅知识库/)).toBeVisible();

  await panel.getByLabel("发送给 Agent").fill("仅在本地知识库里回答即可。");
  const request = page.waitForRequest((item) => item.url().endsWith("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await request).postDataJSON()).toMatchObject({ web_enabled: false });
  await expect(panel.locator(".agent-run-state")).toHaveClass(/run-status-succeeded/);
  await expect(panel.locator(".agent-run-state")).toHaveText("已完成", { timeout: 20_000 });
  expect(externalRequests).toEqual([]);
});
