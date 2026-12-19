import {
  AssistantRuntimeProvider, AuiIf, ComposerPrimitive, ErrorPrimitive, MessagePrimitive,
  ThreadPrimitive, useLocalRuntime,
} from "@assistant-ui/react";
import type { ToolCallMessagePartProps } from "@assistant-ui/react";
import { ArrowUp, BookOpen, FileText, Sparkles, Square } from "lucide-react";
import { chatAdapter } from "./agent-stream";
import type { NoteSource } from "./agent-stream";

function ToolCard({ toolName, result, status }: ToolCallMessagePartProps) {
  const source = result as Partial<NoteSource> | undefined;
  const hasSource = typeof source?.title === "string" && typeof source.version === "number";
  return (
    <div className="tool-card" data-testid="note-tool">
      <BookOpen size={15} aria-hidden="true" />
      <div>
        <strong>{toolName === "read_sample_note" ? "读取示例笔记" : toolName}</strong>
        {hasSource ? (
          <a className="tool-source" href="#sample-note">{source.title} · v{source.version}</a>
        ) : <span className="tool-source">{status.type === "running" ? "读取中" : "未返回来源"}</span>}
      </div>
    </div>
  );
}

function UserMessage() {
  return <MessagePrimitive.Root className="user-message"><MessagePrimitive.Parts /></MessagePrimitive.Root>;
}

function AssistantMessage() {
  return (
    <MessagePrimitive.Root className="assistant-message">
      <MessagePrimitive.Parts components={{ tools: { Fallback: ToolCard } }} />
      <MessagePrimitive.Error>
        <ErrorPrimitive.Root className="error" role="alert"><ErrorPrimitive.Message /></ErrorPrimitive.Root>
      </MessagePrimitive.Error>
    </MessagePrimitive.Root>
  );
}

export function Chat({ title, mode }: { title?: string; mode?: "mock" | "openai" }) {
  const runtime = useLocalRuntime(chatAdapter);
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ThreadPrimitive.Root className="chat" aria-label="Agent">
        <header className="chat-header">
          <div className="chat-heading"><Sparkles size={17} aria-hidden="true" /><h2>Agent</h2></div>
          {mode && <span className="mode">{mode === "mock" ? "Mock 模型" : "OpenAI 模型"}</span>}
        </header>
        {title && <div className="chat-context"><span>可读取</span><a href="#sample-note"><FileText size={14} />{title}</a></div>}
        <ThreadPrimitive.Viewport className="chat-viewport">
          <AuiIf condition={(s) => s.thread.isEmpty}>
            <div className="chat-empty">
              <div className="chat-empty-icon"><Sparkles size={19} aria-hidden="true" /></div>
              <p>询问这篇笔记</p>
              <ThreadPrimitive.Suggestion className="button button-outline" prompt="请读取示例笔记，并告诉我第一段写了什么。" method="replace" autoSend>
                读取示例笔记
              </ThreadPrimitive.Suggestion>
            </div>
          </AuiIf>
          <ThreadPrimitive.Messages components={{ UserMessage, AssistantMessage }} />
        </ThreadPrimitive.Viewport>
        <ComposerPrimitive.Root className="composer">
          <ComposerPrimitive.Input aria-label="向 Agent 提问" placeholder="向 Agent 提问…" maxLength={4000} />
          <AuiIf condition={(s) => !s.thread.isRunning}>
            <ComposerPrimitive.Send className="icon-button" aria-label="发送"><ArrowUp size={17} /></ComposerPrimitive.Send>
          </AuiIf>
          <AuiIf condition={(s) => s.thread.isRunning}>
            <ComposerPrimitive.Cancel className="icon-button" aria-label="停止"><Square size={14} /></ComposerPrimitive.Cancel>
          </AuiIf>
        </ComposerPrimitive.Root>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}
