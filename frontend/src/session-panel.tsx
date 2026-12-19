import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AssistantRuntimeProvider, AuiIf, ComposerPrimitive, ErrorPrimitive,
  MessagePrimitive, ThreadPrimitive, useAuiState, useLocalRuntime } from "@assistant-ui/react";
import type { TextMessagePartProps, ToolCallMessagePartProps } from "@assistant-ui/react";
import { ArrowUp, BookOpen, ChevronDown, MoreHorizontal, PanelRightClose, Plus, Search, Sparkles, Square } from "lucide-react";
import type { KnowledgeNode, SessionConfiguration, SessionHistory, SessionMode, SessionSummary } from "./workspace-api";
import { workspaceRequest } from "./workspace-api";
import { createSessionChatAdapter, readAgentEvents } from "./agent-stream";
import type { AgentRunState } from "./agent-stream";
import { curatorCoverageUnknown, defaultSessionSearchPolicy, sessionMessageText, sessionModelHistoryLabel } from "./session-panel-state";
import { CitedMessage } from "./session-evidence";
import { ProposalArtifactLaunchers } from "./proposal-review";
import type { TransientSource } from "./context-transients";
import { useResearchReview, ResearchActivity, EditingPlanNotice, runStatusLabel } from "./research-review";
import type { ResearchPlan, ResearchProgress } from "./agent-stream";
import type { EditableAnchor } from "./editing-anchor";
import { RichMarkdown } from "./rich-markdown";
import { CuratorInspectionReport } from "./curator-report";
import { parseCuratorComparison, parseCuratorRecommendation } from "./curator-relationships";
import { CurationPlanArtifactLaunchers, renderCurationPlanActivity } from "./curation-plan-review";
import type { WorkspaceArtifactRef } from "./workspace-view-state";

const modes: SessionMode[] = ["research", "editing", "curator"];
const modeNames: Record<SessionMode, string> = { research: "Research", editing: "Editing", curator: "Curator" };
const curatorStopReasons: Record<number, string> = { 1: "页面上限", 2: "发现数量上限", 3: "时间预算", 4: "上下文预算", 5: "来源不可用", 6: "服务不可用" };

function RuntimeTool({ toolName, status, result, labelFor, onOpenPage }: ToolCallMessagePartProps & {
  labelFor: (id: string) => string; onOpenPage: (id: string) => void;
}) {
  const labels: Record<string, string> = {
    browse_knowledge_tree: "浏览知识库", read_page: "读取页面", search_keywords: "关键词搜索",
    search_semantic: "语义搜索", web_search: "搜索公开网页", web_read: "读取公开网页",
    inspect_knowledge: "巡检知识库",
    compare_pages: "比较相关页面",
    recommend_organization: "整理建议",
    stage_curation_plan: "准备整理方案",
    create_evidence_candidate: "准备引用", create_page_proposal_candidate: "准备修改提案",
    apply_frozen_edit: "准备局部修改", replace_exact_page_text: "准备局部修改",
    create_page_draft_candidate: "生成新页面草稿", add_editing_document_section: "编写文档章节",
    finalize_planned_page_draft: "整理完整文档", finalize_planned_page_proposal: "整理修改提案",
  };
  const statusText = status.type === "running" ? (toolName === "add_editing_document_section" ? "正在撰写" : "处理中")
    : status.type === "complete" ? "已完成" : status.type === "incomplete" ? "未完成" : "等待确认";
  const data = result && typeof result === "object" ? result as Record<string, unknown> : null;
  const read = data?.read_summary && typeof data.read_summary === "object" ? data.read_summary as Record<string, unknown> : null;
  const search = Array.isArray(data?.search_summary) ? data.search_summary : null;
  return <details className="session-runtime-tool" data-testid="runtime-tool-activity">
    <summary>
      <BookOpen size={14} aria-hidden="true" />
      <span>{labels[toolName] ?? "知识工具"}</span>
      <small data-status={status.type}>{statusText}</small>
      <ChevronDown size={13} aria-hidden="true" />
    </summary>
    <div className="session-runtime-tool-content">
      {read && <p>{typeof read.title_snapshot === "string" ? `页面：${read.title_snapshot}` : "已读取授权页面"}
        {read.truncated === true && "（只读取了部分内容）"}</p>}
      {search && <div><p>显示 {search.length} 条资料{data?.search_truncated === true ? "（部分结果未显示）" : ""}</p>{search.map((item, index) =>
        item && typeof item === "object" && typeof item.title === "string" ?
          <p key={index}>{item.title}</p> : null)}</div>}
      {!read && !search && !["inspect_knowledge", "recommend_organization", "compare_pages", "stage_curation_plan"].includes(toolName) &&
        <p>{status.type === "running" ? "正在执行，请稍候。" : status.type === "complete" ? "操作已完成，暂无更多详情。" : "操作未完成，未产生可展示的结果。"}</p>}
      {toolName === "inspect_knowledge" && Boolean(result) && typeof result === "object" &&
        <CuratorInspectionReport value={(result as Record<string, unknown>).inspection}
          labelFor={labelFor} onOpenPage={onOpenPage} />}
      {toolName === "recommend_organization" && Boolean(result) && typeof result === "object" &&
        <CuratorRecommendationCard value={(result as Record<string, unknown>).recommendation}
          labelFor={labelFor} onOpenPage={onOpenPage} />}
      {toolName === "compare_pages" && Boolean(result) && typeof result === "object" &&
        <CuratorComparisonCard value={(result as Record<string, unknown>).comparison}
          labelFor={labelFor} onOpenPage={onOpenPage} />}
      {toolName === "stage_curation_plan" && Boolean(result) && typeof result === "object" &&
        renderCurationPlanActivity(result)}
    </div>
  </details>;
}

function CuratorRecommendationCard({ value, labelFor, onOpenPage }: {
  value: unknown; labelFor: (id: string) => string; onOpenPage: (id: string) => void;
}) {
  if (!value || typeof value !== "object") return null;
  const item = parseCuratorRecommendation(value);
  if (!item) return <p role="status">建议结构无法验证，请查看原始知识库来源。</p>;
  const labels: Record<string, string> = { topic_cluster: "主题分类推断", similar_pages: "相似页面推断",
    suggested_tag: "标签建议", suggested_folder: "目录建议", suggested_link: "关联建议",
    coverage_gap: "知识缺口", conflicting_content: "观点冲突" };
  return <section className="curator-recommendation" aria-label="模型整理建议">
    <header><strong>{labels[String(item.kind)] ?? "模型建议"}</strong><small>本次运行的建议 · 未修改知识库</small></header>
    <p>{item.summary}</p>
    {item.suggested_value && <p><span>建议</span> {item.suggested_value}</p>}
    {item.sources.map((source, index) => {
      return <button type="button" key={`${source.page_id}-${index}`} onClick={() => onOpenPage(source.page_id as string)}>
        {labelFor(source.page_id)} · v{source.revision_number}
      </button>;
    })}
  </section>;
}

function CuratorComparisonCard({ value, labelFor, onOpenPage }: {
  value: unknown; labelFor: (id: string) => string; onOpenPage: (id: string) => void;
}) {
  const pages = parseCuratorComparison(value);
  if (!pages) return <p role="status">比较结果无法验证。</p>;
  return <section className="curator-comparison" aria-label="页面内容比较">
    <header><strong>精确版本比较</strong><small>只读 · 未修改知识库</small></header>
    {pages.map((page, index) => {
      return <article key={`${page.page_id}-${index}`}>
        <button type="button" onClick={() => onOpenPage(page.page_id)}>{labelFor(page.page_id)} · v{page.revision_number}</button>
        <p>{page.excerpt}</p>
      </article>;
    })}
  </section>;
}

function RuntimeRichText({ text }: TextMessagePartProps) {
  return <RichMarkdown content={text} />;
}

const RuntimeDisplayContext = createContext<{
  committedUsers: ReadonlySet<string>; committedAnswers: ReadonlySet<string>;
  labelFor: (id: string) => string; onOpenPage: (id: string) => void;
  showInlineError: boolean;
} | null>(null);

function RuntimeUserMessage() {
  const committed = useContext(RuntimeDisplayContext)!.committedUsers;
  const content = useAuiState((state) => state.message.content);
  const index = useAuiState((state) => state.message.index);
  const length = useAuiState((state) => state.thread.messages.length);
  const isRunning = useAuiState((state) => state.thread.isRunning);
  const text = content.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n").trim();
  // 当前执行中的用户输入仍需展示；已写入历史的本地副本不重复显示。
  if (committed.has(text) && !(isRunning && index >= length - 2)) return null;
  return <MessagePrimitive.Root className="session-runtime-user">
    <MessagePrimitive.Parts components={{ Text: RuntimeRichText }} />
  </MessagePrimitive.Root>;
}

function RuntimeAssistantTool(props: ToolCallMessagePartProps) {
  const { labelFor, onOpenPage } = useContext(RuntimeDisplayContext)!;
  return <RuntimeTool {...props} labelFor={labelFor} onOpenPage={onOpenPage} />;
}

function RuntimeAssistantText(props: TextMessagePartProps) {
  return useContext(RuntimeDisplayContext)!.committedAnswers.has(props.text.trim()) ? null : <RuntimeRichText {...props} />;
}

function RuntimeAssistantMessage() {
  const { showInlineError } = useContext(RuntimeDisplayContext)!;
  return <MessagePrimitive.Root className="session-runtime-assistant">
    <MessagePrimitive.Parts components={{ Text: RuntimeAssistantText, tools: { Fallback: RuntimeAssistantTool } }} />
    {showInlineError && <MessagePrimitive.Error>
      <ErrorPrimitive.Root role="alert" className="error"><ErrorPrimitive.Message /></ErrorPrimitive.Root>
    </MessagePrimitive.Error>}
  </MessagePrimitive.Root>;
}

type EditScope = EditableAnchor["kind"] | "page_local" | "whole" | "create";
type RunFailureDetails = { code: string; stage: string | null; message: string; runId: string };
type CurrentRun = { run_id: string; status: string; terminal_code?: string | null;
  failure?: Omit<RunFailureDetails, "runId"> };

const failureStageLabels: Record<string, string> = {
  preparation: "准备任务", execution: "执行任务", output: "校验模型输出", commit: "保存结果",
};
const failureAdvice: Record<string, string> = {
  citation_missing: "请明确指定要参考的页面后重试。答案需要引用能够支持结论的原文。",
  context_budget: "减少引用资料，或把问题拆成几个任务。",
  output_limit: "减少一次要生成的内容，或按章节分别生成。",
  output_invalid: "简化本次任务或明确所需的输出格式后重试。",
  commit_failed: "重新打开会话检查保存状态。若问题持续，可用运行编号排查。",
};

function RunFailureNotice({ failure }: { failure: RunFailureDetails }) {
  const advice = failureAdvice[failure.code];
  return <details className="agent-run-error">
    <summary><span role="status">{failure.message}</span></summary>
    <dl>
      <dt>阶段</dt><dd>{failure.stage ? failureStageLabels[failure.stage] ?? "未记录" : "未记录"}</dd>
      <dt>错误代码</dt><dd><code>{failure.code}</code></dd>
      <dt>运行编号</dt><dd><code>{failure.runId}</code></dd>
    </dl>
    {advice && <p>{advice}</p>}
  </details>;
}

function SessionRunChat({ editScope, base, token, transientInputs, mentions = [], webEnabled, researchDepth, editableTargetPageId, editableAnchor,
  editingBlocked, onTerminal, onStarted, activeRun, labelFor, onOpenPage, transcriptTarget, history }: {
  base: string; token: string; transientInputs: readonly TransientSource[];
  mentions?: readonly { node_id: string; kind: "page" | "folder" }[]; onTerminal: () => void;
  onStarted: () => void; activeRun: CurrentRun | null;
  webEnabled: boolean; researchDepth?: "ordinary" | "deep"; editableTargetPageId: string | null;
  editableAnchor: EditableAnchor | null;
  editScope?: EditScope;
  editingBlocked: boolean;
  labelFor: (id: string) => string; onOpenPage: (id: string) => void;
  transcriptTarget: HTMLElement | null;
  history: SessionHistory;
}) {
  const review = useResearchReview();
  const [progress, setProgress] = useState<ResearchProgress[]>([]);
  const [editingPlan, setEditingPlan] = useState<ResearchPlan | null>(null);
  const [runState, setRunState] = useState<AgentRunState>("idle");
  const [liveFailure, setLiveFailure] = useState<RunFailureDetails | null>(null);
  const activeRunId = useRef<string | null>(null);
  const activeSubmissionId = useRef<string | null>(null);
  const terminalCallback = useRef(onTerminal);
  useEffect(() => { terminalCallback.current = onTerminal; }, [onTerminal]);
  const externalActive = Boolean(activeRun && ["created", "preparing", "running", "committing"].includes(activeRun.status));
  useEffect(() => {
    if (activeRun && activeRunId.current === activeRun.run_id &&
        ["succeeded", "partial", "failed", "cancelled"].includes(activeRun.status)) {
      setRunState(activeRun.status as AgentRunState);
    }
  }, [activeRun?.run_id, activeRun?.status]);
  useEffect(() => {
    if (!activeRun || !externalActive || activeRunId.current === activeRun.run_id) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await fetch(`/api/workspaces${base}/runs/${encodeURIComponent(activeRun.run_id)}/events`, {
          headers: { Authorization: `Bearer ${token}` }, signal: controller.signal,
        });
        if (!response.ok || !response.body) return;
        for await (const _ of readAgentEvents(response.body, () => terminalCallback.current())) { /* status only */ }
      } catch { /* durable status polling handles disconnect or failure */ }
    })();
    return () => controller.abort();
  }, [base, token, activeRun?.run_id, externalActive]);
  const grant = useMemo(() => ({ editScope, editableTargetPageId, editableAnchor, editingBlocked }),
    [editScope, editableTargetPageId, editableAnchor, editingBlocked]);
  const currentGrant = useRef(grant);
  useEffect(() => { currentGrant.current = grant; }, [grant]);
  const adapter = useMemo(() => createSessionChatAdapter({
    base, token, transientInputs, mentions, webEnabled, researchDepth, onTerminal: () => onTerminal(),
    ...grant, isEditCurrent: () => currentGrant.current === grant, reviewPlan: review.reviewPlan,
    onEditingPlan: setEditingPlan,
    onRunId: (id) => { activeRunId.current = id; onStarted(); },
    onSubmissionId: (id) => { activeSubmissionId.current = id; },
    onProgress: (event) => setProgress((events) => [...events.slice(-23), event]),
    onFailure: (failure) => {
      setLiveFailure({ code: failure.code, stage: failure.stage, message: failure.message, runId: failure.runId });
      onStarted();
    },
    onRunState: (state) => {
      if (state === "preparing") {
        setProgress([]);
        setLiveFailure(null);
        activeRunId.current = null;
        activeSubmissionId.current = null;
      }
      setRunState(state);
    },
  }), [base, token, transientInputs, mentions, webEnabled, researchDepth, grant, onTerminal, onStarted, review.reviewPlan]);
  const runtime = useLocalRuntime(adapter);
  const committedUsers = new Set(history.messages.filter((message) => message.role === "user" && message.content !== null)
    .map((message) => message.content!.trim()));
  const committedAnswers = new Set(history.messages.filter((message) => message.role === "assistant" && message.content !== null)
    .map((message) => message.content!.trim()));
  const persistedFailure = activeRun?.status === "failed" && !["preparing", "running", "recovering", "committing"].includes(runState)
    ? { code: activeRun.failure?.code && activeRun.failure.code !== "unknown"
          ? activeRun.failure.code : activeRun.terminal_code ?? "unknown",
        message: activeRun.failure?.message ?? "Agent 运行失败。", stage: activeRun.failure?.stage ?? null, runId: activeRun.run_id }
    : null;
  const failure = liveFailure ?? persistedFailure;
  return <RuntimeDisplayContext.Provider value={{ committedUsers, committedAnswers, labelFor, onOpenPage,
    showInlineError: !liveFailure }}><AssistantRuntimeProvider runtime={runtime}>
    <section className="session-live-chat" aria-label="Agent 运行面板">
      {transcriptTarget && createPortal(<div className="session-run-updates" aria-label="运行进度">
        {runState === "recovering" && <div className="agent-recovery-status" role="status">
          连接暂时失败，正在安全重试；已使用的预算不会重置。
        </div>}
        {runState === "partial" && <div className="agent-partial-status" role="status">
          运行未完整完成；已保留通过校验的待审核产物。正式知识库尚未修改，请检查会话产物。
        </div>}
        {review.view}
        {editingPlan && <EditingPlanNotice plan={editingPlan} status={runState} progress={progress} />}
        <ResearchActivity events={progress} plan={editingPlan} status={runState} />
      </div>, transcriptTarget)}
      <ThreadPrimitive.Root>
        {transcriptTarget && createPortal(<ThreadPrimitive.Viewport className="session-live-messages" aria-label="本次运行消息">
          <ThreadPrimitive.Messages components={{ UserMessage: RuntimeUserMessage, AssistantMessage: RuntimeAssistantMessage }} />
          {failure && <RunFailureNotice key={failure.runId} failure={failure} />}
        </ThreadPrimitive.Viewport>, transcriptTarget)}
        <ComposerPrimitive.Root className="session-live-composer">
          <ComposerPrimitive.Input aria-label="发送给 Agent" placeholder="向 Agent 提问…" maxLength={4000} />
          <AuiIf condition={(state) => !state.thread.isRunning}>
            <ComposerPrimitive.Send className="button button-primary" aria-label="发送消息" disabled={editingBlocked || externalActive}>
              <ArrowUp size={15} />发送
            </ComposerPrimitive.Send>
          </AuiIf>
          <AuiIf condition={(state) => !state.thread.isRunning}>
            {externalActive && activeRun && <button type="button" className="button button-outline" onClick={() => {
              void fetch(`/api/workspaces${base}/runs/${encodeURIComponent(activeRun.run_id)}/cancel`, {
                method: "POST", headers: { Authorization: `Bearer ${token}` },
              }).catch(() => undefined).finally(() => terminalCallback.current());
            }}>停止当前运行</button>}
          </AuiIf>
          <AuiIf condition={(state) => state.thread.isRunning}>
            <ComposerPrimitive.Cancel className="button button-outline" aria-label="取消运行" onClick={() => {
              const id = activeRunId.current;
              const submission = activeSubmissionId.current;
              if (!id && !submission) return;
              const path = id ? `${encodeURIComponent(id)}/cancel` : `submissions/${encodeURIComponent(submission!)}/cancel`;
              void (async () => {
                for (let attempt = 0; attempt < 20; attempt++) {
                  const response = await fetch(`/api/workspaces${base}/runs/${path}`, {
                    method: "POST", headers: { Authorization: `Bearer ${token}` },
                  });
                  if (response.status !== 404 || id) break;
                  await new Promise((resolve) => setTimeout(resolve, 250));
                }
              })().catch(() => undefined).finally(() => onTerminal());
            }}><Square size={13} />停止</ComposerPrimitive.Cancel>
          </AuiIf>
        </ComposerPrimitive.Root>
      </ThreadPrimitive.Root>
    </section>
  </AssistantRuntimeProvider></RuntimeDisplayContext.Provider>;
}

export function WorkspaceAgentPanel({ workspaceId, token, nodes, transientInputs = [], onCollapse, onOpenArtifact,
  collapseLabel = "收起 Agent 面板", editableTargetPageId = null, editableAnchor = null, editingBlocked = false }: {
  workspaceId: string; token: string; nodes: KnowledgeNode[]; transientInputs?: readonly TransientSource[];
  editableTargetPageId?: string | null;
  editableAnchor?: EditableAnchor | null;
  editingBlocked?: boolean;
  onCollapse: () => void;
  collapseLabel?: string;
  onOpenArtifact: (artifact: WorkspaceArtifactRef) => void;
}) {
  const client = useQueryClient();
  const base = `/${workspaceId}/sessions`;
  const listKey = useMemo(() => ["workspaces", workspaceId, "sessions"] as const, [workspaceId]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [goal, setGoal] = useState("");
  const [instructions, setInstructions] = useState("");
  const [mentions, setMentions] = useState<{ node_id: string; kind: "page" | "folder" }[]>([]);
  const [webEnabled, setWebEnabled] = useState(true);
  const [researchDepth, setResearchDepth] = useState<"ordinary" | "deep">("ordinary");
  const [notice, setNotice] = useState("");
  const [transcriptTarget, setTranscriptTarget] = useState<HTMLElement | null>(null);
  const openPageArtifact = (pageId: string) => onOpenArtifact({ kind: "page-preview", pageId });
  useEffect(() => {
    if (!transcriptTarget) return;
    let following = true;
    const trackScroll = () => { following = transcriptTarget.scrollHeight - transcriptTarget.scrollTop - transcriptTarget.clientHeight < 60; };
    const observer = new MutationObserver(() => { if (following) transcriptTarget.scrollTop = transcriptTarget.scrollHeight; });
    transcriptTarget.addEventListener("scroll", trackScroll);
    observer.observe(transcriptTarget, { childList: true, subtree: true, characterData: true });
    return () => { observer.disconnect(); transcriptTarget.removeEventListener("scroll", trackScroll); };
  }, [transcriptTarget]);
  const list = useQuery({ queryKey: listKey,
    queryFn: ({ signal }) => workspaceRequest<SessionSummary[]>(token, base, { signal }), retry: false });
  useEffect(() => {
    if (selectedId && !list.data?.some((item) => item.id === selectedId)) setSelectedId(null);
    if (!selectedId && list.data?.length) setSelectedId(list.data[0].id);
  }, [selectedId, list.data]);
  const detailKey = [...listKey, selectedId] as const;
  const detail = useQuery({ queryKey: detailKey,
    queryFn: ({ signal }) => workspaceRequest<SessionConfiguration>(token, `${base}/${selectedId}`, { signal }),
    enabled: selectedId !== null, retry: false });
  useEffect(() => {
    if (!detail.data) return;
    setGoal(detail.data.goal);
    setInstructions(detail.data.instructions);
  }, [detail.data?.id, detail.data?.config_version]);
  const history = useQuery({ queryKey: [...detailKey, "history"],
    queryFn: ({ signal }) => workspaceRequest<SessionHistory>(token, `${base}/${selectedId}/history`, { signal }),
    enabled: selectedId !== null, retry: false });
  const drafts = useQuery({ queryKey: [...detailKey, "document-drafts"],
    queryFn: ({ signal }) => workspaceRequest<import("./workspace-api").EditingPageDraftSummary[]>(
      token, base + "/" + selectedId + "/document-drafts", { signal }),
    enabled: selectedId !== null, retry: false });
  const availability = useQuery({ queryKey: [...detailKey, "runtime-availability"],
    queryFn: ({ signal }) => workspaceRequest<{ available: boolean }>(token, `${base}/${selectedId}/runs/availability`, { signal }),
    enabled: selectedId !== null, retry: false });
  const currentRun = useQuery({ queryKey: [...detailKey, "current-run"],
    queryFn: ({ signal }) => workspaceRequest<CurrentRun | null>(
      token, `${base}/${selectedId}/runs/current`, { signal }), enabled: selectedId !== null, retry: false,
    refetchInterval: (query) => query.state.data && ["created", "preparing", "running", "committing"].includes(query.state.data.status) ? 1500 : false });
  const runStarted = useCallback(() => {
    if (selectedId) void client.invalidateQueries({ queryKey: [...listKey, selectedId, "current-run"] });
  }, [client, selectedId, workspaceId]);
  const refresh = useCallback(async (id = selectedId) => {
    await client.invalidateQueries({ queryKey: listKey });
    if (id) await Promise.all([
      client.invalidateQueries({ queryKey: [...listKey, id] }),
      client.invalidateQueries({ queryKey: [...listKey, id, "history"] }),
      client.invalidateQueries({ queryKey: [...listKey, id, "document-drafts"] }),
      client.invalidateQueries({ queryKey: [...listKey, id, "current-run"] }),
      client.invalidateQueries({ queryKey: [...listKey, id, "curation-plans"] }),
    ]);
  }, [client, listKey, selectedId]);
  const previousRun = useRef<{ id: string; status: string } | null>(null);
  useEffect(() => {
    const current = currentRun.data;
    if (current && previousRun.current?.id === current.run_id &&
        ["created", "preparing", "running", "committing"].includes(previousRun.current.status) &&
        ["succeeded", "partial", "failed", "cancelled"].includes(current.status)) void refresh();
    previousRun.current = current ? { id: current.run_id, status: current.status } : null;
  }, [currentRun.data?.run_id, currentRun.data?.status, selectedId]);
  const create = useMutation({ mutationFn: () => workspaceRequest<SessionSummary>(token, base, { method: "POST" }),
    onSuccess: async (item) => {
      client.setQueryData<SessionSummary[]>(listKey, (items) => [...(items ?? []).filter((x) => x.id !== item.id), item]);
      setSelectedId(item.id); setMentions([]); setNotice("会话已创建。"); await refresh(item.id);
    } });
  const rename = useMutation({ mutationFn: () => {
    if (!selected || !title.trim()) throw new Error("请输入会话名称。");
    return workspaceRequest<SessionSummary>(token, `${base}/${selected.id}`, { method: "PATCH",
      body: JSON.stringify({ expected_config_version: selected.config_version, title: title.trim() }) });
  }, onSuccess: async (item) => { setTitle(""); await refresh(item.id); setNotice("会话名称已保存。"); } });
  const saveSettings = useMutation({ mutationFn: () => {
    if (!selected) throw new Error("请选择会话。");
    return workspaceRequest<SessionConfiguration>(token, `${base}/${selected.id}`, { method: "PATCH",
      body: JSON.stringify({ expected_config_version: selected.config_version, goal, instructions }) });
  }, onSuccess: async () => { await refresh(); setNotice("目标与指令已保存；已创建的 Run 快照不会改变。"); } });
  const setMode = useMutation({ mutationFn: (mode_id: SessionMode) => {
    if (!selected) throw new Error("请选择会话。");
    return workspaceRequest<SessionSummary>(token, `${base}/${selected.id}/mode`, { method: "PUT",
      body: JSON.stringify({ expected_config_version: selected.config_version, mode_id }) });
  }, onSuccess: async () => { await refresh(); setNotice("Agent 模式已更新。"); } });
  const remove = useMutation({ mutationFn: (id: string) => workspaceRequest<{ deleted: boolean }>(token, `${base}/${id}`, {
    method: "DELETE", body: JSON.stringify({ confirmed: true }),
  }), onSuccess: async (_value, id) => {
    client.removeQueries({ queryKey: [...listKey, id] });
    setSelectedId(null); setMentions([]); await refresh(null); setNotice("会话及其历史已删除。");
  } });
  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const labelFor = (id: string) => {
    const node = byId.get(id);
    if (!node) return "不可用节点";
    const path: string[] = [node.title];
    let parent = node.parent_id;
    while (parent) { const item = byId.get(parent); if (!item) break; path.unshift(item.title); parent = item.parent_id; }
    return `${node.kind === "folder" ? "文件夹" : "页面"} · ${path.join(" / ")}`;
  };
  const selected = detail.data?.id === selectedId ? detail.data : undefined;
  const [requestedScope, setRequestedScope] = useState<EditScope>();
  const anchor = editableAnchor?.page_id === editableTargetPageId ? editableAnchor : null;
  useEffect(() => setRequestedScope(undefined), [selectedId, selected?.mode_id, editableTargetPageId, anchor]);
  const editScope = selected?.mode_id !== "editing" ? undefined
    : !editableTargetPageId ? "create" : requestedScope ?? anchor?.kind ?? "page_local";
  const editingPage = editScope && editScope !== "create" ? editableTargetPageId : null;
  // Run preparation fingerprints the Session configuration. Do not let the
  // composer race a mode/goal/title write and invalidate that frozen basis.
  const configurationPending = !selected || create.isPending || rename.isPending || saveSettings.isPending || setMode.isPending;
  const onTerminal = useCallback(() => { setRequestedScope(undefined); void refresh(); }, [refresh]);
  const errors = [list.error, detail.error, history.error, create.error, rename.error, saveSettings.error,
    setMode.error, remove.error, availability.error].filter(Boolean) as Error[];

  return <section className="session-panel v2-agent-panel" aria-label="Agent 面板">
    <header className="agent-panel-topbar">
      <details className="agent-history-switcher">
        <summary aria-label="会话历史">
          <span className="agent-status-mark" aria-hidden="true" />
          <span className="agent-current-title">{selected?.title ?? "新会话"}</span>
          <ChevronDown size={14} aria-hidden="true" />
        </summary>
        <div className="agent-history-menu" aria-label="最近会话">
          <small>最近会话</small>
          {(list.data ?? []).map((item) => <button type="button" key={item.id} className={item.id === selectedId ? "is-current" : ""}
            onClick={() => { setSelectedId(item.id); setMentions([]); }}>
            <span>{item.title ?? "新会话"}</span><small>{modeNames[item.mode_id]}</small>
          </button>)}
          {!list.data?.length && <p>还没有会话记录</p>}
        </div>
      </details>
      <div className="agent-header-actions">
        <button className="icon-button" type="button" aria-label="新建会话" title="新建会话"
          disabled={create.isPending} onClick={() => create.mutate()}><Plus size={17} aria-hidden="true" /></button>
        {selected && <details className="agent-more-menu">
          <summary className="icon-button" aria-label="更多会话操作" title="更多操作"><MoreHorizontal size={18} aria-hidden="true" /></summary>
          <div className="agent-more-menu-content">
            <label>会话名称<input aria-label="会话名称" value={title} onChange={(event) => setTitle(event.target.value)} placeholder={selected.title ?? "新会话"} /></label>
            <button type="button" disabled={!title.trim() || configurationPending} onClick={() => rename.mutate()}>保存名称</button>
            <details className="agent-settings-details">
              <summary>目标与指令</summary>
              <label>目标<textarea aria-label="会话目标" maxLength={4000} value={goal} onChange={(event) => setGoal(event.target.value)} /></label>
              <label>指令<textarea aria-label="会话指令" maxLength={12000} value={instructions} onChange={(event) => setInstructions(event.target.value)} /></label>
              <button type="button" disabled={configurationPending || (goal === selected.goal && instructions === selected.instructions)}
                onClick={() => saveSettings.mutate()}>保存设置</button>
            </details>
            <button type="button" className="agent-delete-action" onClick={() => {
              if (window.confirm("永久删除此会话及其历史？知识库和其他会话不会改变。")) remove.mutate(selected.id);
            }}>删除会话</button>
          </div>
        </details>}
        <button className="icon-button" type="button" aria-label={collapseLabel} title={collapseLabel} onClick={onCollapse}>
          <PanelRightClose size={17} aria-hidden="true" />
        </button>
      </div>
    </header>
    <div className="agent-panel-body">
      {list.isPending && <p role="status">正在加载会话…</p>}
      {list.isError && <button className="button button-quiet" onClick={() => void list.refetch()}>重试加载</button>}
      {selected && <>
        <section ref={setTranscriptTarget} className="session-transcript agent-history-transcript" aria-label="会话历史">
          {history.isPending && <p role="status">正在读取历史…</p>}
          {history.data?.messages.map((message) => <article key={message.sequence} className={`agent-history-message ${message.role}`}>
            <strong>{message.role === "user" ? "你" : "Folio"}</strong>
            {message.content === null ? <RichMarkdown content={sessionMessageText(message)} /> : message.citations.length
              ? <CitedMessage content={message.content} citations={message.citations} token={token} base={`${base}/${selected.id}`} />
              : <RichMarkdown content={sessionMessageText(message)} />}
            {curatorCoverageUnknown(message) && <small>此历史消息没有覆盖记录，实际覆盖范围未知。</small>}
            {message.curator_coverage && message.content !== null && <section aria-label="本轮资料覆盖">
              <strong>本轮资料覆盖（不代表语义理解）</strong>
              <p>结构巡检：{message.curator_coverage.curator_structural_pages < 0 ? "未执行" :
                `${message.curator_coverage.curator_structural_pages}/${message.curator_coverage.curator_scope_pages} 篇`}
                {message.curator_coverage.curator_structural_status > 1 ? `（部分：${curatorStopReasons[message.curator_coverage.curator_structural_stop] ?? "未覆盖全部"}）` : ""}
                {message.curator_coverage.curator_unavailable_pages > 0 ? `；${message.curator_coverage.curator_unavailable_pages} 篇不可用` : ""}</p>
              <p>已交付节选：{message.curator_coverage.curator_excerpt_pages} 篇；已交付全文：{message.curator_coverage.curator_full_pages} 篇</p>
              <p>生成的候选操作：{message.curator_coverage.curator_candidate_actions} 项，涉及 {message.curator_coverage.curator_candidate_targets} 个目标；实际执行状态以方案为准。</p>
            </section>}
            {message.role === "assistant" && message.mode_id === "research" && message.content && <button
              type="button" className="agent-message-artifact-link" data-artifact-turn-id={message.turn_id}
              onClick={() => onOpenArtifact({ kind: "research-report", sessionId: selected.id, turnId: message.turn_id })}>
              查看完整研究报告
            </button>}
            {message.role === "assistant" && message.mode_id === "research" && message.content && message.citations.some(
              (citation) => citation.evidence_ids.length > 0 || citation.external_source_ids.length > 0,
            ) && <small className="agent-message-citation-count">{message.citations.length} 条引用</small>}
          </article>)}
          {!history.data?.messages.length && !history.isPending && <div className="agent-empty-state">
            <span className="agent-empty-mark"><Sparkles size={17} aria-hidden="true" /></span>
            <p className="agent-empty-history">围绕你的资料提问，Folio 会在这里展示引用和研究进展。</p>
          </div>}
          {history.data?.model_history_states.filter(([, state]) => state === "corrupt" || state === "incompatible")
            .map(([turn, state]) => <small key={turn}>部分会话上下文{sessionModelHistoryLabel(state)}</small>)}
        </section>
        <details className="agent-artifact-rail">
          <summary>会话产物</summary>
          <div>
            <ProposalArtifactLaunchers token={token} base={`${base}/${selected.id}`} workspaceId={workspaceId}
              sessionId={selected.id} labelFor={labelFor}
              onOpen={(proposalId) => onOpenArtifact({ kind: "proposal", sessionId: selected.id, proposalId })} />
            {selected.mode_id === "curator" && <>
              <CurationPlanArtifactLaunchers token={token} workspaceId={workspaceId} sessionId={selected.id}
                onOpen={(planId) => onOpenArtifact({ kind: "curation-plan", sessionId: selected.id, planId })} />
              <button type="button" className="agent-message-artifact-link agent-map-launcher"
                onClick={() => onOpenArtifact({ kind: "relationship-map" })}>打开知识关系地图</button>
            </>}
            {drafts.data?.map((draft) => <button key={draft.id} type="button" className="agent-message-artifact-link"
              onClick={() => onOpenArtifact({ kind: "editing-draft", sessionId: selected.id, draftId: draft.id })}>
              查看新页面草稿 · {draft.title ?? "未命名草稿"}
            </button>)}
          </div>
        </details>
        {drafts.isError && <p className="error" role="alert">新页面草稿加载失败。<button type="button" onClick={() => void drafts.refetch()}>重试</button></p>}
        <div className="agent-input-dock">
        {editScope && <label className="agent-mode-picker agent-edit-scope">
          <select aria-label="本次编辑范围" value={editScope}
            onChange={event => setRequestedScope(event.target.value as EditScope)}>
            {anchor && <option value={anchor.kind}>{anchor.kind === "selection" ? "仅选区" : "光标续写"}</option>}
            {editableTargetPageId && <><option value="page_local">页内局部</option>
              <option value="whole">整篇重写</option></>}
            <option value="create">新建文档</option>
          </select>
          <small title={editingPage ? labelFor(editingPage) : undefined}>{editingPage ? labelFor(editingPage) : "仅生成待确认草稿"}</small>
        </label>}
        {selected.mode_id === "editing" && editingBlocked && <p className="error" role="alert">
          当前页面有未保存的草稿。请先在文档中保存，或选择“加载最新版本”放弃草稿后再运行 Editing。
        </p>}
        <div className="agent-composer-shell">
        <section className="agent-mentions" aria-label="Run 资料范围">
          {!!mentions.length && <ul className="agent-mention-chips">{mentions.map((item) => <li key={item.node_id}>
            <span>{labelFor(item.node_id)}</span><button type="button" aria-label={`移除 ${labelFor(item.node_id)}`}
              onClick={() => setMentions((all) => all.filter((value) => value.node_id !== item.node_id))}>×</button>
          </li>)}</ul>}
          <label className="agent-mention-picker" htmlFor="run-mention-select"><span>@</span>
            <select id="run-mention-select" aria-label="添加本次运行资料" value="" onChange={(event) => {
              const node = byId.get(event.target.value); if (!node) return;
              setMentions((items) => items.some((item) => item.node_id === node.id)
                ? items : [...items, { node_id: node.id, kind: node.kind }]);
            }}>
              <option value="">{mentions.length ? "引用其他资料" : "引用资料（默认搜索整个 Workspace）"}</option>
              {nodes.map((node) => <option key={node.id} value={node.id}>{labelFor(node.id)}</option>)}
            </select>
          </label>
          <small>{mentions.length ? "本次运行只读取已选择范围；重叠范围会自动去重。" : "未指定范围时，在有权访问的 Workspace 内搜索。"}</small>
        </section>
        <div className="agent-composer-options">
          <label className="agent-mode-picker" htmlFor="agent-mode-select"><span>模式</span>
            <select id="agent-mode-select" aria-label="Agent 模式" value={selected.mode_id} disabled={configurationPending}
              onChange={(event) => setMode.mutate(event.target.value as SessionMode)}>
              {modes.map((mode) => <option key={mode} value={mode}>{modeNames[mode]}</option>)}
            </select>
          </label>
          {(selected.mode_id === "research" || selected.mode_id === "editing") && <label className="agent-web-toggle">
            <input type="checkbox" aria-label="联网搜索公开网页" checked={webEnabled}
              onChange={(event) => setWebEnabled(event.target.checked)} />
            <span>联网</span>
            <small>查询会发送给免费搜索服务；不会主动发送内部笔记摘录，但这不是绝对的数据泄露防护。</small>
          </label>}
          {selected.mode_id === "research" && <label className="agent-web-toggle">
            <input type="checkbox" aria-label="深度研究" checked={researchDepth === "deep"}
              onChange={(event) => setResearchDepth(event.target.checked ? "deep" : "ordinary")} />
            <span>深度研究</span>
          </label>}
          <details className="agent-tool-summary">
            <summary><Search size={14} aria-hidden="true" />工具</summary>
            <div><p>工具由当前模式的授权范围控制。</p>
              <span>{selected.mode_id === "editing" ? `读取 · 关键词搜索 · ${webEnabled ? "可联网" : "仅知识库"} · 提案` : selected.mode_id === "research" ? `读取 · 关键词与语义搜索 · ${webEnabled ? "联网" : "仅知识库"} · 引用` : "浏览 · 巡检 · 读取 · 关键词与语义搜索 · 整理"}</span>
            </div>
          </details>
          {currentRun.data && <span className={`agent-run-state run-status-${currentRun.data.status}`} role="status">
            {runStatusLabel(currentRun.data.status)}
          </span>}
        </div>
        <section className="session-runtime" aria-label="Agent 运行">
          {availability.isPending && <p role="status">正在检查模型和预算…</p>}
          {configurationPending && <p role="status">正在保存会话设置…</p>}
          {availability.data?.available && history.data && !configurationPending && <SessionRunChat key={selected.id}
            base={`${base}/${selected.id}`} token={token} transientInputs={transientInputs} mentions={mentions}
            webEnabled={(selected.mode_id === "research" || selected.mode_id === "editing") && webEnabled}
            researchDepth={selected.mode_id === "research" ? researchDepth : undefined}
            editScope={editScope}
            editableTargetPageId={editingPage}
            editableAnchor={editScope === anchor?.kind ? anchor : null}
            editingBlocked={selected.mode_id === "editing" && editingBlocked}
            labelFor={labelFor} onOpenPage={openPageArtifact} transcriptTarget={transcriptTarget} history={history.data}
            onTerminal={onTerminal} onStarted={runStarted} activeRun={currentRun.data ?? null} />}
          {availability.data && !availability.data.available && <p role="status" className="muted">Agent 暂不可用。</p>}
        </section>
        </div>
        </div>
      </>}
      {!list.isPending && !list.isError && !list.data?.length && <p className="agent-empty-history">开始一个新会话，在工作区知识库中提问。</p>}
      {notice && <p role="status">{notice}</p>}
      {errors.map((error, index) => <p className="error" role="alert" key={`${error.message}-${index}`}>{error.message}</p>)}
    </div>
  </section>;
}
