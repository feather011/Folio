import { expect, test } from "@playwright/test";

test("Curator separates stored relationships from source-backed model suggestions", async ({ page }) => {
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN;
  if (!token) throw new Error("The isolated Workspace token is missing");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  const panel = page.getByRole("region", { name: "Agent 面板" });
  await panel.getByRole("button", { name: "新建会话" }).click();
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByText("Agent 模式已更新。", { exact: true })).toBeVisible();

  await panel.locator(".agent-artifact-rail").locator("summary").click();
  await panel.getByRole("button", { name: "打开知识关系地图" }).click();
  const map = page.getByRole("region", { name: "工作区产物" }).locator(".curator-relationship-map");
  await expect(map).toBeVisible();
  await expect(map).toContainText("Curator Topic A");
  await expect(map).toContainText("Curator Topic B");
  await expect(map).toContainText("已保存链接 · 1");
  await expect(map).toContainText("共享标签 · 1");
  await expect(map).toContainText("retrieval");
  const unavailable = map.getByRole("region", { name: "不可用的页面链接" });
  await expect(unavailable).toContainText("1 个链接目标当前不可用");
  await expect(unavailable).not.toContainText("Curator Former Restricted Page");
  await map.getByLabel("筛选知识关系页面").fill("Curator Topic A");
  await expect(map.getByRole("region", { name: "页面列表" })).toContainText("Curator Topic A");
  await expect(map.getByRole("region", { name: "页面列表" })).not.toContainText("Curator Topic B");
  await map.getByLabel("筛选知识关系页面").fill("");
  await map.getByLabel("筛选知识关系页面").fill("no matching page");
  await expect(map.getByRole("region", { name: "页面列表" })).toContainText("没有匹配的页面");
  await map.getByLabel("筛选知识关系页面").fill("");
  await page.getByRole("button", { name: "关闭产物" }).click();

  await panel.getByLabel("发送给 Agent").fill("请阅读并比较相关资料，给我一个有依据的知识关联建议。 ");
  const response = page.waitForResponse((item) => item.request().method() === "POST"
    && item.url().includes("/runs/stream"));
  await panel.getByRole("button", { name: "发送消息" }).click();
  expect((await response).status()).toBe(200);
  const comparison = panel.getByRole("region", { name: "页面内容比较" });
  const compareTool = panel.getByTestId("runtime-tool-activity").filter({ hasText: "比较相关页面" });
  await expect(compareTool).toBeVisible({ timeout: 20_000 });
  await expect(comparison).toHaveCount(0);
  await compareTool.locator("summary").click();
  await expect(comparison).toBeVisible({ timeout: 20_000 });
  await expect(comparison).toContainText("检索投影将页面内容拆成可追溯的来源片段");
  await expect(comparison).toContainText("检索索引保留页面来源和版本定位");
  const recommendation = panel.getByRole("region", { name: "模型整理建议" });
  const recommendationTool = panel.getByTestId("runtime-tool-activity").filter({ hasText: "整理建议" });
  await expect(recommendationTool).toBeVisible({ timeout: 20_000 });
  await recommendationTool.locator("summary").click();
  await expect(recommendation).toBeVisible({ timeout: 20_000 });
  await expect(recommendation).toContainText("本次运行的建议 · 未修改知识库");
  await expect(panel.locator(".agent-history-transcript article.assistant"))
    .toContainText("本轮没有生成可审核的整理方案。");
  await expect(panel.locator("[data-artifact-plan-id]")).toHaveCount(0);
  await expect(recommendation).toContainText("Curator Topic A");
  await expect(recommendation).toContainText("Curator Topic B");
  const citation = panel.getByRole("button", { name: "查看引用 1" });
  await citation.click();
  const citationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(citationDetails).toBeVisible();
  await expect(citationDetails).toContainText("Curator Topic A");
  await expect(citationDetails).toContainText("Curator Topic B");
  expect(errors).toEqual([]);
});
