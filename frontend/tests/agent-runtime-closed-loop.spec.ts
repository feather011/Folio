import { expect, test } from "@playwright/test";

test("Research and Editing runs use their frozen tools and persist real citation and proposal records", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // Start interacting as soon as the document is committed; the cold Vite
  // module graph can delay the `load` event while compiling the Workspace UI.
  await page.goto("/", { waitUntil: "commit" });
  await page.getByLabel("本机开发令牌").fill(process.env.FOLIO_E2E_ACCESS_TOKEN ?? "");
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toContainText("RTM 自动化验收资料");

  const panel = page.getByRole("region", { name: "Agent 面板" });
  const created = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  const createdResponse = await created;
  expect(createdResponse.status()).toBe(201);
  const session = await createdResponse.json() as { id: string };
  const workspaceMatch = new URL(createdResponse.url()).pathname.match(/\/workspaces\/([^/]+)\/sessions$/);
  expect(workspaceMatch).not.toBeNull();
  const authHeaders = { Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN ?? ""}` };
  await expect(panel.getByRole("region", { name: "Agent 运行面板" })).toBeVisible();
  const mode = panel.getByLabel("Agent 模式");
  let activeSessionId = session.id;
  const sessionBase = (id: string) =>
    `http://127.0.0.1:8037/api/workspaces/${workspaceMatch![1]}/sessions/${id}`;
  await mode.selectOption("research");
  await expect(mode).toHaveValue("research");
  // This closed-loop fixture validates internal Retrieval and citations; keep
  // network search disabled so the browser journey remains fully deterministic.
  await panel.getByLabel("联网搜索公开网页").uncheck();
  const send = async (prompt: string) => {
    const beforeResponse = await page.request.get(`${sessionBase(activeSessionId)}/runs/current`, { headers: authHeaders });
    const before = beforeResponse.ok() ? await beforeResponse.json() as { run_id: string; status: string } | null : null;
    await panel.getByLabel("发送给 Agent").fill(prompt);
    const response = page.waitForResponse((item) => item.url().includes("/runs/stream")
      && item.request().method() === "POST");
    await panel.getByRole("button", { name: "发送消息" }).click();
    const streamed = await response;
    expect(streamed.status()).toBe(200);
    const streamedSession = new URL(streamed.url()).pathname.match(/\/sessions\/([^/]+)\/runs\/stream$/);
    expect(streamedSession, `Unexpected Run API path: ${streamed.url()}`).not.toBeNull();
    const runSessionId = streamedSession![1];
    await expect.poll(async () => {
      const latestResponse = await page.request.get(`${sessionBase(runSessionId)}/runs/current`, { headers: authHeaders });
      if (!latestResponse.ok()) return "request-failed";
      const latest = await latestResponse.json() as { run_id: string; status: string } | null;
      if (!latest || (runSessionId === activeSessionId && latest.run_id === before?.run_id)) return "unchanged";
      return latest.status;
    }, { timeout: 20_000 }).toBe("succeeded");
    activeSessionId = runSessionId;
    return streamed.url();
  };

  await send("请搜索资料并给出可核验引用。");
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取页面" })).toHaveCount(1);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "关键词搜索" })).toHaveCount(1);
  // Ordinary Research does not force a browse/semantic pass or separate evidence-ID tool;
  // the inline source marker is resolved by the service after the real page read.
  const citation = panel.getByRole("button", { name: "查看引用 1" });
  await expect(citation).toBeVisible();
  await citation.click();
  const citationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(citationDetails).toContainText("RTM 自动化验收资料");
  await expect(citationDetails).toContainText("deterministic retrieval citation anchor");
  await citationDetails.getByRole("button", { name: "关闭" }).click();

  await panel.getByRole("button", { name: "新建会话" }).click();
  await panel.locator(".agent-history-switcher > summary").click();
  await panel.locator(".agent-history-menu").getByRole("button", { name: /请搜索资料并给出可核验引用/ }).click();
  await mode.selectOption("editing");
  await expect(mode).toHaveValue("editing");
  // Editing proposals require an explicit writable target; source-read access alone is not write authority.
  await page.getByRole("navigation", { name: "知识库" })
    .getByRole("button", { name: "RTM 自动化验收资料", exact: true }).click();
  await expect(page.getByRole("heading", { name: "RTM 自动化验收资料" })).toBeVisible();
  await panel.getByLabel("联网搜索公开网页").uncheck();

  await expect(panel.getByLabel("本次编辑范围")).toHaveValue("page_local");
  await panel.getByLabel("本次编辑范围").selectOption("whole");
  const proposalRunUrl = await send("请基于资料准备一份待审核的修改提案。");
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "关键词搜索" })).toHaveCount(1);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "语义搜索" })).toHaveCount(0);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "准备修改提案" })).toHaveCount(1);
  const artifactRail = panel.locator(".agent-artifact-rail");
  if (!await artifactRail.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await artifactRail.locator(":scope > summary").click();
  }
  const proposalLauncher = panel.getByRole("button", { name: /查看提案.*待审核/ });
  await expect(proposalLauncher).toBeVisible();
  const runPath = new URL(proposalRunUrl).pathname;
  const ids = runPath.match(/\/workspaces\/([^/]+)\/sessions\/([^/]+)\/runs\/stream$/);
  expect(ids, `Unexpected Run API path: ${runPath}`).not.toBeNull();
  const proposalsResponse = await page.request.get(
    `http://127.0.0.1:8037/api/workspaces/${ids![1]}/sessions/${ids![2]}/proposals`,
    { headers: { Authorization: `Bearer ${process.env.FOLIO_E2E_ACCESS_TOKEN ?? ""}` } },
  );
  expect(proposalsResponse.ok()).toBeTruthy();
  const persistedProposals = await proposalsResponse.json() as Array<{ status: string }>;
  expect(persistedProposals.some((proposal) => proposal.status === "pending")).toBeTruthy();
  await proposalLauncher.click();
  await expect(page.getByRole("region", { name: "工作区产物" }).getByRole("region", { name: "结构化正文差异" }))
    .toContainText("RTM 自动化提案候选正文");

  const curatorSessionResponse = page.waitForResponse((response) => /\/api\/workspaces\/[^/]+\/sessions$/.test(
    new URL(response.url()).pathname) && response.request().method() === "POST");
  await panel.getByRole("button", { name: "新建会话" }).click();
  expect((await curatorSessionResponse).status()).toBe(201);
  await panel.getByLabel("Agent 模式").selectOption("curator");
  await expect(panel.getByLabel("Agent 模式")).toHaveValue("curator");
  await send("整理资料并给出来源。");
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "浏览知识库" })).toHaveCount(1);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "读取页面" })).toHaveCount(1);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "关键词搜索" })).toHaveCount(1);
  await expect(panel.getByTestId("runtime-tool-activity").filter({ hasText: "语义搜索" })).toHaveCount(1);

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  const restored = page.getByRole("region", { name: "Agent 面板" });
  await restored.locator(".agent-history-switcher > summary").click();
  await restored.locator(".agent-history-menu")
    .getByRole("button", { name: /请搜索资料并给出可核验引用/ }).click();
  await expect(restored).toContainText("索引通过事务意图和完整代次原子激活保持一致性。");
  const restoredRail = restored.locator(".agent-artifact-rail");
  if (!await restoredRail.evaluate((element) => (element as HTMLDetailsElement).open)) {
    await restoredRail.locator(":scope > summary").click();
  }
  await expect(restored.getByRole("button", { name: /查看提案.*待审核/ })).toBeVisible();
  const screenshot = test.info().outputPath("rtm-runtime-closed-loop.png");
  await page.screenshot({ path: screenshot });
  await test.info().attach("rtm-runtime-closed-loop.png", { path: screenshot, contentType: "image/png" });
  expect(errors).toEqual([]);
});
