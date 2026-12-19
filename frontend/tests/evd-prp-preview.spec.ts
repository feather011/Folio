import { expect, test } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const previewDirectory = process.env.FOLIO_PREVIEW_DATA_DIR ?? resolve("..", ".local", "evd-prp-preview");
const api = `${process.env.FOLIO_PREVIEW_API_URL ?? "http://127.0.0.1:8024"}/api`;
const artifactDirectory = previewDirectory;

test("real PostgreSQL API browser flow: citation, proposal review, draft guard, accept/reject, unavailable source", async ({ page }) => {
  test.setTimeout(60_000);
  mkdirSync(artifactDirectory, { recursive: true });
  const token = process.env.FOLIO_E2E_ACCESS_TOKEN ?? "";
  expect(token, "isolated preview token must be supplied by the caller").not.toBe("");
  const headers = { Authorization: `Bearer ${token}` };
  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  const failedRequests: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") consoleErrors.push(message.text()); });
  page.on("response", (response) => {
    if (response.status() >= 400 && !(/\/proposals\/[0-9a-f-]+$/.test(new URL(response.url()).pathname)
      && response.status() === 404)) {
      failedRequests.push(`${response.status()} ${response.request().method()} ${response.url()}`);
    }
  });
  page.on("requestfailed", (request) => {
    const error = request.failure()?.errorText;
    if (error && error !== "net::ERR_ABORTED") failedRequests.push(`${request.method()} ${request.url()} ${error}`);
  });

  const workspaceResponse = await page.request.post(`${api}/workspaces/default`, { headers });
  expect(workspaceResponse.ok()).toBeTruthy();
  const workspace = await workspaceResponse.json() as { id: string };
  const draftPageResponse = await page.request.post(`${api}/workspaces/${workspace.id}/nodes`, { headers,
    data: { kind: "page", title: "POC 草稿保护页面" } });
  expect(draftPageResponse.status()).toBe(201);
  const draftPage = await draftPageResponse.json() as { id: string };

  const sessionResponse = await page.request.get(`${api}/workspaces/${workspace.id}/sessions`, { headers });
  expect(sessionResponse.ok()).toBeTruthy();
  const sessions = await sessionResponse.json() as Array<{ id: string }>;
  expect(sessions).toHaveLength(1);
  const sessionId = sessions[0].id;
  const sessionBase = `${api}/workspaces/${workspace.id}/sessions/${sessionId}`;
  const historyResponse = await page.request.get(`${sessionBase}/history`, { headers });
  expect(historyResponse.ok()).toBeTruthy();
  const history = await historyResponse.json() as { messages: Array<{ citations: Array<{ citation_id: string }> }> };
  const citationId = history.messages.flatMap((message) => message.citations).at(0)?.citation_id;
  expect(citationId).toBeTruthy();
  const proposalResponse = await page.request.get(`${sessionBase}/proposals`, { headers });
  expect(proposalResponse.ok()).toBeTruthy();
  const proposals = await proposalResponse.json() as Array<{ id: string; status: string }>;
  expect(proposals).toHaveLength(4);
  const fixture = JSON.parse(readFileSync(resolve(previewDirectory, "fixture.json"), "utf8")) as {
    source_page_id: string;
    targets: { accept: string; reject: string; stale: string; unavailable: string };
  };
  const proposalDetails = await Promise.all(proposals.map(async (proposal) => {
    const response = await page.request.get(`${sessionBase}/proposals/${proposal.id}`, { headers });
    return response.ok()
      ? { id: proposal.id, review: await response.json() as { proposal: { target_page_id: string } } }
      : { id: proposal.id, review: null };
  }));
  const acceptProposal = proposalDetails.find((item) => item.review?.proposal.target_page_id === fixture.targets.accept);
  const rejectProposal = proposalDetails.find((item) => item.review?.proposal.target_page_id === fixture.targets.reject);
  const staleProposal = proposalDetails.find((item) => item.review?.proposal.target_page_id === fixture.targets.stale);
  const unavailableProposal = proposalDetails.find((item) => item.review === null);
  expect(acceptProposal).toBeDefined();
  expect(rejectProposal).toBeDefined();
  expect(staleProposal).toBeDefined();
  expect(unavailableProposal).toBeDefined();

  await page.goto("/");
  await page.getByLabel("本机开发令牌").fill(token);
  await page.getByRole("button", { name: "进入 Workspace" }).click();
  await expect(page.getByRole("navigation", { name: "知识库" })).toBeVisible();
  const draftTreeButton = page.locator(`li[data-node-id="${draftPage.id}"] .tree-node`);
  await expect(draftTreeButton).toBeVisible();
  await draftTreeButton.click();
  await expect(draftTreeButton).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("heading", { name: "POC 草稿保护页面" })).toBeVisible();
  await page.getByRole("button", { name: "编辑页面" }).click();
  const editorParagraph = page.locator(".bn-editor .bn-block-content[data-content-type=paragraph]").first();
  await editorParagraph.click();
  await page.keyboard.insertText("草稿保护验收，尚未保存。");
  await expect(page.locator(".page-save-status")).toContainText("草稿已保存在本机");

  const sessionPanel = page.getByRole("region", { name: "Agent 面板" });
  await page.getByLabel("Agent 模式").selectOption("editing");
  await expect(sessionPanel.getByRole("alert")).toContainText("未保存的草稿");
  const editingComposer = sessionPanel.getByLabel("发送给 Agent");
  await editingComposer.fill("请改写当前页面");
  const blockedRunRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.endsWith("/runs/stream")) blockedRunRequests.push(request.url());
  });
  const editingSend = sessionPanel.getByRole("button", { name: "发送消息" });
  await expect(editingSend).toBeDisabled();
  await editingSend.evaluate((button) => (button as HTMLButtonElement).click());
  expect(blockedRunRequests).toEqual([]);

  await expect(sessionPanel).toBeVisible();
  await expect(sessionPanel).toContainText("这是经过来源核验的回答", { timeout: 15_000 });
  await sessionPanel.getByRole("button", { name: "查看引用 1" }).click();
  const citationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(citationDetails).toContainText("POC 引用来源");
  await expect(citationDetails).toContainText("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  const citationApi = await page.request.get(`${sessionBase}/citations/${citationId}`, { headers });
  expect(citationApi.ok()).toBeTruthy();
  const originalCitation = await citationApi.json() as { status: string; evidence: Array<{
    revision_id: string; revision_number: number; spans: Array<{ text: string }>;
  }> };
  expect(originalCitation.status).toBe("available");
  expect(originalCitation.evidence[0].spans[0].text)
    .toBe("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  await page.screenshot({ path: resolve(artifactDirectory, "citation-source.png"), fullPage: true });
  await citationDetails.getByRole("button", { name: "关闭" }).click();

  const sourceBeforeEditResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.source_page_id}`, { headers });
  expect(sourceBeforeEditResponse.ok()).toBeTruthy();
  const sourceBeforeEdit = await sourceBeforeEditResponse.json() as {
    version: number; blocks: Array<{ content: Array<{ text?: string }> }>;
  };
  sourceBeforeEdit.blocks[0].content[0].text = "来源正文已经更新，但引用必须保留旧版本。";
  const sourceEdit = await page.request.put(`${api}/workspaces/${workspace.id}/pages/${fixture.source_page_id}`, {
    headers, data: { version: sourceBeforeEdit.version, blocks: sourceBeforeEdit.blocks },
  });
  expect(sourceEdit.ok()).toBeTruthy();
  const currentSourceResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.source_page_id}`, { headers });
  expect(currentSourceResponse.ok()).toBeTruthy();
  const currentSource = await currentSourceResponse.json() as { version: number };
  expect(currentSource.version).toBeGreaterThan(originalCitation.evidence[0].revision_number);
  const historicalCitationResponse = await page.request.get(`${sessionBase}/citations/${citationId}`, { headers });
  const historicalCitation = await historicalCitationResponse.json() as typeof originalCitation;
  expect(historicalCitation.evidence[0].revision_id).toBe(originalCitation.evidence[0].revision_id);
  expect(historicalCitation.evidence[0].spans[0].text)
    .toBe("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  await sessionPanel.getByRole("button", { name: "查看引用 1" }).click();
  const historicalCitationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(historicalCitationDetails).toContainText("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  await expect(historicalCitationDetails).not.toContainText("来源正文已经更新");
  await historicalCitationDetails.getByRole("button", { name: "关闭" }).click();

  const launcherRail = sessionPanel.locator(".agent-artifact-rail");
  await launcherRail.locator("summary").click();
  const acceptLauncher = launcherRail.locator(`[data-artifact-proposal-id="${acceptProposal!.id}"]`);
  await acceptLauncher.click();
  let artifactHost = page.getByRole("region", { name: "工作区产物" });
  const acceptButton = artifactHost.getByRole("button", { name: "接受整份提案" });
  await expect(acceptButton).toBeDisabled();
  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  const saveResponse = page.waitForResponse((response) => response.url().includes(`/pages/${draftPage.id}`)
    && response.request().method() === "PUT");
  await page.getByRole("button", { name: "保存正文" }).click();
  const savedDraft = await saveResponse;
  expect(savedDraft.ok()).toBeTruthy();
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();

  const reopenedPanel = page.getByRole("region", { name: "Agent 面板" });
  const reopenedRail = reopenedPanel.locator(".agent-artifact-rail");
  await reopenedRail.locator(`[data-artifact-proposal-id="${acceptProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost.locator(".proposal-diff")).toContainText("POC 接受提案的候选正文");
  await expect(artifactHost.getByRole("region", { name: "结构化正文差异" })).toContainText("POC 接受提案的候选正文");
  await expect(artifactHost.getByRole("button", { name: "接受整份提案" })).toBeEnabled();
  const acceptBeforeResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.accept}`, { headers });
  const acceptBefore = await acceptBeforeResponse.json() as { version: number; blocks: Array<unknown> };
  expect(acceptBefore.version).toBe(2);
  expect(JSON.stringify(acceptBefore.blocks)).toContain("POC 接受提案 的原始正文。");
  const acceptHistoryBeforeResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.accept}/revisions`, { headers });
  expect(await acceptHistoryBeforeResponse.json()).toHaveLength(2);
  await page.screenshot({ path: resolve(artifactDirectory, "proposal-review.png"), fullPage: true });
  const acceptNetwork = page.waitForResponse((response) => response.url().endsWith(`/proposals/${acceptProposal!.id}/accept`));
  await artifactHost.getByRole("button", { name: "接受整份提案" }).click();
  const accepted = await acceptNetwork;
  expect(accepted.ok(), await accepted.text()).toBeTruthy();
  const acceptedProposalResult = await accepted.json() as { status: string; accepted_revision_id: string | null };
  expect(acceptedProposalResult.status).toBe("accepted");
  expect(acceptedProposalResult.accepted_revision_id).toBeTruthy();
  const acceptedPageResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.accept}`, { headers });
  const acceptedPage = await acceptedPageResponse.json() as { version: number; blocks: Array<unknown> };
  expect(acceptedPage.version).toBe(3);
  expect(JSON.stringify(acceptedPage.blocks)).toContain("POC 接受提案的候选正文。");
  const acceptedHistoryResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.accept}/revisions`, { headers });
  expect(acceptedHistoryResponse.ok()).toBeTruthy();
  expect(await acceptedHistoryResponse.json()).toHaveLength(3);
  await expect(artifactHost).toContainText("提案已应用；候选副本已清除。");
  await expect(artifactHost).not.toContainText("POC 接受提案的候选正文");

  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${rejectProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost.locator(".proposal-diff")).toContainText("POC 拒绝提案的候选正文");
  const rejectBeforeResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.reject}`, { headers });
  const rejectBefore = await rejectBeforeResponse.json() as { version: number; blocks: Array<unknown> };
  expect(rejectBefore.version).toBe(2);
  expect(JSON.stringify(rejectBefore.blocks)).toContain("POC 拒绝提案 的原始正文。");
  page.once("dialog", (dialog) => dialog.accept());
  const rejectNetwork = page.waitForResponse((response) => response.url().endsWith(`/proposals/${rejectProposal!.id}/reject`));
  await artifactHost.getByRole("button", { name: "拒绝提案" }).click();
  const rejected = await rejectNetwork;
  expect(rejected.ok(), await rejected.text()).toBeTruthy();
  expect((await rejected.json() as { status: string }).status).toBe("rejected");
  const rejectAfterResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.reject}`, { headers });
  const rejectAfter = await rejectAfterResponse.json() as { version: number; blocks: Array<unknown> };
  expect(rejectAfter.version).toBe(rejectBefore.version);
  expect(rejectAfter.blocks).toEqual(rejectBefore.blocks);
  await expect(artifactHost).toContainText("提案已拒绝；候选副本已清除。");

  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${staleProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost.locator(".proposal-diff")).toContainText("POC 过期版本提案的候选正文");
  const trashPreviewResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/nodes/${fixture.targets.stale}/trash-preview?mode=keep-children`, { headers });
  expect(trashPreviewResponse.ok()).toBeTruthy();
  const trashPreview = await trashPreviewResponse.json() as { confirmation: string };
  const trashed = await page.request.delete(
    `${api}/workspaces/${workspace.id}/nodes/${fixture.targets.stale}?mode=keep-children&confirmation=${trashPreview.confirmation}`,
    { headers });
  expect(trashed.status()).toBe(204);
  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${staleProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost).toContainText("候选正文保持隐藏");
  await expect(artifactHost).not.toContainText("POC 过期版本提案的候选正文");

  const trashResponse = await page.request.get(`${api}/workspaces/${workspace.id}/trash`, { headers });
  expect(trashResponse.ok()).toBeTruthy();
  const trashEntries = await trashResponse.json() as Array<{ id: string; node_id: string }>;
  const trashEntry = trashEntries.find((item) => item.node_id === fixture.targets.stale);
  expect(trashEntry).toBeDefined();
  const restored = await page.request.post(
    `${api}/workspaces/${workspace.id}/trash/${trashEntry!.id}/restore`, { headers });
  expect(restored.ok()).toBeTruthy();
  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${staleProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost.locator(".proposal-diff")).toContainText("POC 过期版本提案的候选正文");

  const currentPageResponse = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.stale}`, { headers });
  expect(currentPageResponse.ok()).toBeTruthy();
  const currentPage = await currentPageResponse.json() as { version: number; blocks: Array<Record<string, unknown>> };
  const newBaseBlocks = structuredClone(currentPage.blocks);
  const firstBlock = newBaseBlocks[0] as { content: Array<{ text?: string }> };
  firstBlock.content[0].text = "目标正文已由另一编辑窗口更新。";
  const edited = await page.request.put(`${api}/workspaces/${workspace.id}/pages/${fixture.targets.stale}`, {
    headers, data: { version: currentPage.version, blocks: newBaseBlocks },
  });
  expect(edited.ok()).toBeTruthy();
  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${staleProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost).toContainText("目标正文已更新。此提案保留供参考，但不能应用。");
  await expect(artifactHost.getByRole("button", { name: "接受整份提案" })).toBeDisabled();
  const staleDetailResponse = await page.request.get(`${sessionBase}/proposals/${staleProposal!.id}`, { headers });
  expect(staleDetailResponse.ok()).toBeTruthy();
  const staleDetail = await staleDetailResponse.json() as { proposal: { status_version: number } };
  const staleAccept = await page.request.post(`${sessionBase}/proposals/${staleProposal!.id}/accept`, {
    headers, data: { expected_status_version: staleDetail.proposal.status_version },
  });
  expect(staleAccept.status()).toBe(409);
  const staleCurrentPage = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.stale}`, { headers });
  const staleCurrent = await staleCurrentPage.json() as { version: number; blocks: Array<unknown> };
  expect(staleCurrent.version).toBe(currentPage.version + 1);
  expect(JSON.stringify(staleCurrent.blocks)).toContain("目标正文已由另一编辑窗口更新。");
  const staleHistory = await page.request.get(
    `${api}/workspaces/${workspace.id}/pages/${fixture.targets.stale}/revisions`, { headers });
  expect(await staleHistory.json()).toHaveLength(3);
  await expect(artifactHost.getByRole("button", { name: "接受整份提案" })).toBeDisabled();

  await artifactHost.getByRole("button", { name: "关闭产物" }).click();
  await reopenedRail.locator(`[data-artifact-proposal-id="${unavailableProposal!.id}"]`).click();
  artifactHost = page.getByRole("region", { name: "工作区产物" });
  await expect(artifactHost).toContainText("候选正文保持隐藏");
  await expect(artifactHost).not.toContainText("POC 不可用提案的候选正文");

  const citationTrashPreview = await page.request.get(
    `${api}/workspaces/${workspace.id}/nodes/${fixture.source_page_id}/trash-preview?mode=keep-children`, { headers });
  expect(citationTrashPreview.ok()).toBeTruthy();
  const citationTrash = await citationTrashPreview.json() as { confirmation: string };
  const sourceTrashed = await page.request.delete(
    `${api}/workspaces/${workspace.id}/nodes/${fixture.source_page_id}?mode=keep-children&confirmation=${citationTrash.confirmation}`,
    { headers });
  expect(sourceTrashed.status()).toBe(204);
  const unavailableCitationResponse = await page.request.get(`${sessionBase}/citations/${citationId}`, { headers });
  const unavailableCitation = await unavailableCitationResponse.json() as { status: string; evidence: unknown[] };
  expect(unavailableCitation.status).toBe("unavailable");
  expect(unavailableCitation.evidence).toEqual([]);
  let releaseCitationResponse!: () => void;
  const citationResponseGate = new Promise<void>((resolveGate) => { releaseCitationResponse = resolveGate; });
  await page.route(`**/citations/${citationId}`, async (route) => {
    await citationResponseGate;
    await route.continue();
  });
  await reopenedPanel.getByRole("button", { name: "查看引用 1" }).click();
  const unavailableCitationDetails = page.getByRole("dialog", { name: "引用来源详情" });
  await expect(unavailableCitationDetails).toContainText("正在核验来源权限…");
  await expect(unavailableCitationDetails)
    .not.toContainText("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  releaseCitationResponse();
  await expect(unavailableCitationDetails).toContainText("来源已回收、删除或撤权，无法读取。");
  await expect(unavailableCitationDetails)
    .not.toContainText("PostgreSQL keeps Folio revisions and retrieval intent in one atomic write.");
  await page.unroute(`**/citations/${citationId}`);
  expect(pageErrors).toEqual([]);
  const expectedUnavailable404 = "Failed to load resource: the server responded with a status of 404 (Not Found)";
  expect(consoleErrors).toEqual([expectedUnavailable404, expectedUnavailable404]);
  expect(failedRequests).toEqual([]);
});
