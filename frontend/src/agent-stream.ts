import type { ChatModelAdapter, ChatModelRunResult } from "@assistant-ui/react";
import type { EditableAnchor } from "./editing-anchor";

type Part = NonNullable<ChatModelRunResult["content"]>[number];
type ToolArgs = Extract<Part, { type: "tool-call" }>["args"];

export type NoteSource = { note_id: string; title: string; version: number };

type AgentEvent =
  | { type: "text-delta"; item_id: string; delta: string }
  | { type: "tool-call"; call_id: string; name: string; args: ToolArgs }
  | { type: "tool-result"; call_id: string; result: Record<string, unknown> }
  | { type: "run-completed" }
  | { type: "run-partial" }
  | { type: "run-cancelled" };
export type ResearchProgress = { stage: "exploration" | "synthesis"; action: string;
  dimension_id?: string; method?: string; source_count?: number; candidate_count?: number;
  coverage?: string; stop_reason?: string; outcome?: string; attempt?: number };
export type ResearchPlan = { goal: string; dimensions: { id: string; objective: string; required: boolean }[]; deliverable: string };
export type ResearchPreview = { decision: "direct" | "plan" | "choose"; handle: string | null;
  version?: number; expires_at?: string; plan?: ResearchPlan; message?: string; auto_continue?: boolean;
  limits?: { max_model_requests: number; max_tool_calls: number; max_context_tokens: number; output_reserve_tokens: number } | null };
export type PlanSelection = { action: "confirm" | "skip" | "direct" | "plan"; plan?: ResearchPlan };
export type AgentRunState = "idle" | "preparing" | "running" | "recovering" | "committing" | "cancelling" | "succeeded" | "partial" | "failed" | "cancelled";
export type AgentTerminalEvent = "run-completed" | "run-partial" | "run-cancelled";

type WireEvent = {
  schema_version: 1;
  run_id: string;
  sequence: number;
  type: string;
  payload: Record<string, unknown>;
};

const safeRunFailureMessages = new Set([
  "Agent 运行中断，请重试。",
  "Agent 运行超时，请重试。",
  "此 submission 已结束，请使用新的 submission ID。",
  "资料与对话内容超出本次上下文预算，请缩小资料范围或拆分任务后重试。",
  "模型输出不完整，任务未完成；请缩小任务范围后重试。",
  "本次运行达到调用次数限制，任务未完成；请缩小范围后重试。",
  "模型服务额度不足，本次任务未完成。请检查账户额度后重试。",
  "模型服务正在限流，本次任务未完成。请稍后重试。",
  "模型服务凭证不可用，本次任务未完成。请检查本机配置。",
  "模型服务暂时不可用或请求超时，本次任务未完成。请稍后重试。",
  "此 Run 已结束，请查看会话历史。",
  "回答缺少可验证的引用，未能保存。",
  "模型服务拒绝了本次请求，请检查模型配置。",
  "本次运行所用的资料或版本已不可用。",
  "本次运行的资料访问权限不可用。",
  "本次运行的执行进程已中断。",
  "模型未能生成符合要求的回答。",
  "答案或产物未能保存。",
]);

class StreamInterruptedError extends Error {}

const failureCodes = new Set(["citation_missing", "context_budget", "output_limit", "call_limit", "timed_out",
  "provider_quota", "provider_rate_limit", "provider_authentication", "provider_unavailable",
  "provider_request", "source_unavailable", "authorization_revoked", "orphaned",
  "output_invalid", "commit_failed", "unknown"]);
const failureStages = new Set(["preparation", "execution", "output", "commit"]);

export class AgentRunFailure extends Error {
  readonly code: string;
  readonly stage: string | null;
  readonly runId: string;

  constructor(payload: Record<string, unknown>, runId: string) {
    super(typeof payload.message === "string" && safeRunFailureMessages.has(payload.message)
    ? payload.message
    : "Agent 运行中断，请重试。");
    this.code = typeof payload.failure_code === "string" && failureCodes.has(payload.failure_code)
      ? payload.failure_code : "unknown";
    this.stage = typeof payload.failure_stage === "string" && failureStages.has(payload.failure_stage)
      ? payload.failure_stage : null;
    this.runId = runId;
  }
}

function parseWireEvent(line: string, expected: { runId?: string; sequence: number }): WireEvent {
  const value: unknown = JSON.parse(line);
  if (!value || typeof value !== "object") throw new Error("Agent 返回了无效事件。");
  const event = value as Partial<WireEvent>;
  if (event.schema_version !== 1 || typeof event.run_id !== "string" ||
      !Number.isInteger(event.sequence) || !event.payload || typeof event.payload !== "object") {
    throw new Error("Agent 事件版本或结构无效。");
  }
  if ((expected.runId && expected.runId !== event.run_id) || event.sequence !== expected.sequence) {
    throw new Error("Agent 事件顺序或运行标识不一致。");
  }
  return event as WireEvent;
}

export async function* readAgentEvents(stream: ReadableStream<Uint8Array<ArrayBuffer>>,
                                       onTerminal?: (type: AgentTerminalEvent) => void,
                                       onProgress?: (value: ResearchProgress) => void,
                                       onRunState?: (state: AgentRunState) => void) {
  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let runId: string | undefined;
  let sequence = 1;
  let terminal = false;
  try {
    while (true) {
      let chunk: ReadableStreamReadResult<string>;
      try { chunk = await reader.read(); }
      catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") throw error;
        throw new StreamInterruptedError("Agent 连接中断，正在尝试重新连接。");
      }
      const { done, value } = chunk;
      if (done) {
        if (buffer.trim()) {
          const wire = parseWireEvent(buffer, { runId, sequence });
          runId ??= wire.run_id;
          sequence++;
          if (wire.type === "run-completed" || wire.type === "run-partial" || wire.type === "run-cancelled") {
            terminal = true;
            if (wire.type === "run-partial") onRunState?.("partial");
            onTerminal?.(wire.type); return;
          }
          if (wire.type === "run-failed") throw new AgentRunFailure(wire.payload, wire.run_id);
          if (wire.type === "research-progress") consumeProgress(wire.payload, onProgress);
          else if (wire.type === "run-recovering" || wire.type === "run-recovery-completed") {
            if (!Number.isInteger(wire.payload.attempt) || Number(wire.payload.attempt) < 1 || Number(wire.payload.attempt) > 2) {
              throw new Error("恢复状态事件无效。");
            }
            onRunState?.(wire.type === "run-recovering" ? "recovering" : "running");
          }
          else yield mapWireEvent(wire);
        }
        if (!terminal) throw new StreamInterruptedError("Agent 连接提前关闭，正在尝试重新连接。");
        return;
      }
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line.trim()) continue;
        const wire = parseWireEvent(line, { runId, sequence });
        runId ??= wire.run_id;
        sequence++;
        if (wire.type === "run-completed" || wire.type === "run-partial" || wire.type === "run-cancelled") {
          terminal = true;
          if (wire.type === "run-partial") onRunState?.("partial");
          onTerminal?.(wire.type); return;
        }
        if (wire.type === "run-failed") throw new AgentRunFailure(wire.payload, wire.run_id);
        if (wire.type === "research-progress") consumeProgress(wire.payload, onProgress);
        else if (wire.type === "run-recovering" || wire.type === "run-recovery-completed") {
          if (!Number.isInteger(wire.payload.attempt) || Number(wire.payload.attempt) < 1 || Number(wire.payload.attempt) > 2) {
            throw new Error("恢复状态事件无效。");
          }
          onRunState?.(wire.type === "run-recovering" ? "recovering" : "running");
        }
        else yield mapWireEvent(wire);
      }
    }
  } finally {
    try {
      await reader.cancel();
    } catch {
      // An aborted or failed fetch has already closed the reader.
    }
    reader.releaseLock();
  }
}

function consumeProgress(payload: Record<string, unknown>, callback?: (value: ResearchProgress) => void) {
  if (!["exploration", "synthesis"].includes(String(payload.stage)) ||
      !["read", "search", "assessment", "assessment-rejected", "dimension-added", "stopped"]
        .includes(String(payload.action))) {
    throw new Error("研究进度事件无效。");
  }
  const allowed = ["stage", "action", "dimension_id", "method", "source_count", "candidate_count",
    "coverage", "stop_reason", "outcome", "attempt"];
  if (Object.keys(payload).some((key) => !allowed.includes(key))) throw new Error("研究进度字段无效。");
  callback?.(payload as ResearchProgress);
}

function mapWireEvent(event: WireEvent): AgentEvent {
  const payload = event.payload;
  switch (event.type) {
    case "text-delta":
      if (typeof payload.item_id !== "string" || typeof payload.delta !== "string") break;
      return { type: "text-delta", item_id: payload.item_id, delta: payload.delta };
    case "tool-started":
      if (typeof payload.call_id !== "string" || typeof payload.name !== "string" ||
          !payload.args || typeof payload.args !== "object") break;
      return { type: "tool-call", call_id: payload.call_id, name: payload.name, args: payload.args as ToolArgs };
    case "tool-completed":
      if (typeof payload.call_id !== "string" || !payload.result || typeof payload.result !== "object") break;
      return { type: "tool-result", call_id: payload.call_id, result: payload.result as NoteSource };
    default:
      break;
  }
  throw new Error("Agent 返回了无效或未知事件。");
}

export async function* streamContent(stream: ReadableStream<Uint8Array<ArrayBuffer>>,
                                    onTerminal?: (type: AgentTerminalEvent) => void,
                                    onProgress?: (value: ResearchProgress) => void,
                                    parts = new Map<string, Part>(),
                                    onRunState?: (state: AgentRunState) => void) {
  for await (const event of readAgentEvents(stream, onTerminal, onProgress, onRunState)) {
    switch (event.type) {
      case "text-delta": {
        const id = `text:${event.item_id}`;
        if (event.item_id === "final-answer" && !parts.has(id)) {
          // 结构化最终答案替换临时过程文字，工具调用仍保留供展开查看。
          for (const [key, value] of parts) if (value.type === "text") parts.delete(key);
        }
        const previous = parts.get(id);
        const text = previous?.type === "text" ? previous.text : "";
        parts.set(id, { type: "text", text: text + event.delta });
        break;
      }
      case "tool-call":
        parts.set(`tool:${event.call_id}`, {
          type: "tool-call", toolCallId: event.call_id, toolName: event.name,
          args: event.args, argsText: JSON.stringify(event.args),
        });
        break;
      case "tool-result": {
        const id = `tool:${event.call_id}`;
        const call = parts.get(id);
        if (call?.type !== "tool-call") throw new Error("找不到工具结果对应的调用。");
        parts.set(id, { ...call, result: event.result });
        break;
      }
      case "run-completed":
      case "run-partial":
      case "run-cancelled":
        return;
      default:
        throw new Error("Agent 返回了未知事件。");
    }
    yield { content: [...parts.values()] };
  }
}

export const chatAdapter: ChatModelAdapter = {
  async *run({ messages, abortSignal }) {
    const user = messages.findLast((message) => message.role === "user");
    const prompt = user?.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");
    try {
      const response = await fetch("/api/agent/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
        signal: abortSignal,
      });
      if (!response.ok || !response.body) throw new Error(`Agent 请求失败（${response.status}）。`);
      yield* streamContent(response.body);
    } catch (error) {
      if (!abortSignal.aborted) throw error;
    }
  },
};

export function createSessionChatAdapter(options: {
  base: string; token: string;
  webEnabled?: boolean;
  transientInputs?: readonly { kind: "editor_current" | "editor_selection" | "pasted_text"; text: string }[];
  mentions?: readonly { node_id: string; kind: "page" | "folder" }[];
  editScope?: EditableAnchor["kind"] | "page_local" | "whole" | "create";
  researchDepth?: "ordinary" | "deep";
  isEditCurrent?: () => boolean;
  editableTargetPageId?: string | null;
  editableAnchor?: EditableAnchor | null;
  editingBlocked?: boolean;
  onTerminal?: (type: AgentTerminalEvent) => void;
  reviewPlan?: (preview: ResearchPreview, signal: AbortSignal) => Promise<PlanSelection>;
  onEditingPlan?: (plan: ResearchPlan | null) => void;
  onProgress?: (value: ResearchProgress) => void;
  onRunState?: (state: AgentRunState) => void;
  onRunId?: (runId: string) => void;
  onSubmissionId?: (submissionId: string) => void;
  onFailure?: (failure: AgentRunFailure) => void;
}): ChatModelAdapter {
  return {
    async *run({ messages, abortSignal }) {
      const user = messages.findLast((message) => message.role === "user");
      const prompt = user?.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");
      if (!prompt?.trim()) throw new Error("请输入消息内容。");
      if (options.editableTargetPageId && options.editingBlocked) {
        throw new Error("当前页面有未保存或仍在本机保存的草稿。请先保存，或在文档中加载最新版本后再执行 Editing。");
      }
      // 准备和准入使用同一份授权。准备期间若用户改变目标，旧句柄不能自动继续。
      const edit = {
        edit_scope: options.editScope,
        editable_target_page_id: options.editableTargetPageId ?? undefined,
        editable_anchor: options.editableAnchor ?? undefined,
      };
      options.onRunState?.("preparing");
      options.onEditingPlan?.(null);
      try {
        const prepare = async (preference?: "direct" | "plan") => {
          const response = await fetch(`/api/workspaces${options.base}/runs/research/prepare`, {
            method: "POST", signal: abortSignal,
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${options.token}` },
            body: JSON.stringify({ prompt, mentions: options.mentions ?? [],
              ...edit,
              ...(preference ? { preference } : {}) }),
          });
          if (!response.ok) {
            const data = await response.json() as { detail?: { message?: string } };
            throw new Error(data.detail?.message ?? `研究准备失败（${response.status}）。`);
          }
          return await response.json() as ResearchPreview;
        };
        let preview = await prepare(options.researchDepth === "deep" ? "plan" : undefined);
        let selection: PlanSelection = { action: "direct" };
        if (preview.auto_continue && preview.decision === "plan" && preview.plan) {
          options.onEditingPlan?.(preview.plan);
          selection = { action: "confirm", plan: preview.plan };
        }
        while (preview.decision !== "direct") {
          if (preview.auto_continue && preview.decision === "plan") break;
          if (!options.reviewPlan) throw new Error("请先确认研究计划。");
          selection = await options.reviewPlan(preview, abortSignal);
          if (preview.decision === "choose") {
            preview = await prepare(selection.action === "plan" ? "plan" : "direct");
            continue;
          }
          break;
        }
        if (options.editScope && options.isEditCurrent?.() === false) {
          throw new Error("编辑范围或目标已变化，请核对后重新发送。");
        }
        options.onRunState?.("preparing");
        const submissionId = crypto.randomUUID();
        options.onSubmissionId?.(submissionId);
        // 准入请求一旦发送便不能因 UI 中止而丢失 Run 身份；取消时等待响应后再按 Run 精确取消。
        const admission = fetch(`/api/workspaces${options.base}/runs/stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${options.token}` },
          body: JSON.stringify({
            submission_id: submissionId, prompt,
            plan_handle: preview.handle, plan_version: preview.version ?? 1,
            plan_action: selection.action === "plan" ? "confirm" : selection.action,
            ...(selection.plan ? { plan: selection.plan } : {}),
            mentions: options.mentions ?? [],
            ...edit,
            ...(options.webEnabled !== undefined ? { web_enabled: options.webEnabled } : {}),
            transient_inputs: options.transientInputs?.map(({ kind, text }) => ({ kind, text })) ?? [],
          }),
        });
        const cancelAdmitted = () => { void admission.then((admitted) => {
          const id = admitted.headers.get("X-Folio-Run-Id");
          if (id) return fetch(`/api/workspaces${options.base}/runs/${encodeURIComponent(id)}/cancel`, {
            method: "POST", headers: { Authorization: `Bearer ${options.token}` },
          });
        }).catch(() => undefined); };
        abortSignal.addEventListener("abort", cancelAdmitted, { once: true });
        if (abortSignal.aborted) cancelAdmitted();
        let response: Response;
        try { response = await admission; }
        finally { if (!abortSignal.aborted) abortSignal.removeEventListener("abort", cancelAdmitted); }
        if (abortSignal.aborted) {
          void response.body?.cancel();
          throw new DOMException("Cancelled", "AbortError");
        }
        if (!response.ok || !response.body) {
          let message = `Agent 请求失败（${response.status}）。`;
          try {
            const body = await response.json() as { detail?: { message?: unknown } };
            if (typeof body.detail?.message === "string") message = body.detail.message;
          } catch { /* retain the status-based message */ }
          throw new Error(message);
        }
        const runId = response.headers.get("X-Folio-Run-Id");
        if (runId) options.onRunId?.(runId);
        options.onRunState?.("running");
        let body = response.body;
        // 只复用本次运行已收到的片段；重连不会重放或重新授权旧资料。
        const receivedParts = new Map<string, Part>();
        for (let attempt = 0; ; attempt++) {
          try {
            yield* streamContent(body, (type) => {
              options.onRunState?.(type === "run-completed" ? "succeeded" : type === "run-partial" ? "partial" : "cancelled");
              options.onTerminal?.(type);
            }, options.onProgress, receivedParts, options.onRunState);
            break;
          } catch (error) {
            if (!(error instanceof StreamInterruptedError) || abortSignal.aborted || !runId || attempt >= 2) throw error;
            let resumed: Response;
            try {
              resumed = await fetch(`/api/workspaces${options.base}/runs/${encodeURIComponent(runId)}/events`, {
                headers: { Authorization: `Bearer ${options.token}` }, signal: abortSignal,
              });
            } catch (resumeError) {
              if (abortSignal.aborted) throw resumeError;
              throw new StreamInterruptedError("无法重新连接运行，请查看会话状态。");
            }
            if (!resumed.ok || !resumed.body) throw new StreamInterruptedError("无法重新连接运行，请查看会话状态。");
            body = resumed.body;
          }
        }
      } catch (error) {
        if (error instanceof AgentRunFailure) options.onFailure?.(error);
        options.onRunState?.(abortSignal.aborted ? "cancelling" : error instanceof StreamInterruptedError ? "running" : "failed");
        throw error;
      }
    },
  };
}
