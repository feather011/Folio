import { expect, test } from "@playwright/test";

test("captures Research citations and saves a report as a new Knowledge Page", async ({ page }, info) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 960 });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => response.request().method() === "POST"
    && /\/api\/workspaces\/[^/]+\/sessions$/.test(new URL(response.url()).pathname));
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await created).status()).toBe(201);
  await page.locator(".tree-node").filter({ hasText: "RTM 自动化验收资料" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("RTM 自动化验收资料");
  await expect(panel).toBeVisible();
  await panel.getByLabel("Agent 模式").selectOption("research");
  const composer = panel.getByLabel("发送给 Agent");
  await composer.fill("直接回答：分析索引资料冲突");
  const running = page.waitForResponse((response) => response.request().method() === "POST"
    && new URL(response.url()).pathname.endsWith("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await running).ok()).toBeTruthy();
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("资料冲突", { timeout: 60_000 });
  await expect(panel.getByRole("region", { name: "会话历史" })).toContainText("冲突");
  await expect(panel.getByRole("button", { name: /查看引用/ }).first()).toBeVisible();
  await page.screenshot({ path: info.outputPath("research-report-citations.png"), fullPage: false });

  await panel.locator(".agent-history-message.assistant").last()
    .getByRole("button", { name: "查看完整研究报告" }).click();
  const reportHost = page.getByRole("region", { name: "工作区产物" });
  await expect(reportHost).toHaveAttribute("data-artifact-kind", "research-report");
  await expect(reportHost.getByRole("button", { name: /查看引用/ }).first()).toBeVisible();
  await page.screenshot({ path: info.outputPath("research-report-artifact-host.png"), fullPage: false });
  await reportHost.getByRole("button", { name: "保存为笔记" }).click();
  const saveDialog = reportHost.getByRole("dialog", { name: "预览并保存研究报告" });
  await expect(saveDialog.getByLabel("研究报告保存位置")).toHaveValue("root");
  await saveDialog.getByLabel("研究报告标题").fill("索引冲突研究简报");
  const saveResponse = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().endsWith("/research-reports"));
  await saveDialog.getByRole("button", { name: "确认创建页面" }).click();
  const saved = await saveResponse;
  expect(saved.status()).toBe(201);
  const savedPage = await saved.json() as { page_id: string; title: string };
  expect(savedPage.title).toBe("索引冲突研究简报");
  await expect(reportHost.getByText("报告已保存为独立页面。", { exact: true })).toBeVisible();
  await expect(page.locator(`[data-node-id="${savedPage.page_id}"]`)).toContainText(savedPage.title);
  await page.screenshot({ path: info.outputPath("research-report-saved-page.png"), fullPage: false });
  expect(errors).toEqual([]);
});
