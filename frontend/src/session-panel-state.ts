import type { SessionMode, SessionSearchOverride } from "./workspace-api";

export function defaultSessionSearchPolicy(mode: SessionMode): {
  scope_mode: NonNullable<SessionSearchOverride["scope_mode"]>;
  keyword_enabled: boolean;
  semantic_enabled: boolean;
} {
  return { scope_mode: "workspace", keyword_enabled: true, semantic_enabled: mode !== "editing" };
}

export function sessionMessageText(message: { content: string | null; retention_state: "retained" | "source_bound" | "omitted" }) {
  if (message.content !== null) return message.content;
  return message.retention_state === "omitted"
    ? "此内容未按保留策略保存。"
    : "来源当前不可用，内容已隐藏。";
}

export function sessionModelHistoryLabel(state: "available" | "omitted" | "corrupt" | "incompatible") {
  return state === "available" ? "可读取" : state === "omitted" ? "已省略"
    : state === "corrupt" ? "数据校验失败" : "版本不兼容";
}

export function curatorCoverageUnknown(message: { mode_id?: string; role: string; content: string | null;
  curator_coverage?: Record<string, number> | null }) {
  return message.mode_id === "curator" && message.role === "assistant" && message.content !== null
    && !message.curator_coverage;
}
