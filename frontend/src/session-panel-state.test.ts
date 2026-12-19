import { describe, expect, it } from "vitest";
import { curatorCoverageUnknown, defaultSessionSearchPolicy, sessionMessageText, sessionModelHistoryLabel } from "./session-panel-state";

describe("Session panel presentation state", () => {
  it("uses the reviewed mode defaults and lets explicit settings remain distinct", () => {
    expect(defaultSessionSearchPolicy("research")).toEqual({
      scope_mode: "workspace", keyword_enabled: true, semantic_enabled: true,
    });
    expect(defaultSessionSearchPolicy("editing")).toEqual({
      scope_mode: "workspace", keyword_enabled: true, semantic_enabled: false,
    });
    expect(defaultSessionSearchPolicy("curator").semantic_enabled).toBe(true);
  });

  it("never substitutes unavailable or policy-omitted message content", () => {
    expect(sessionMessageText({ content: "retained", retention_state: "retained" })).toBe("retained");
    expect(sessionMessageText({ content: null, retention_state: "omitted" })).toBe("此内容未按保留策略保存。");
    expect(sessionMessageText({ content: null, retention_state: "source_bound" })).toBe("来源当前不可用，内容已隐藏。");
  });

  it("renders model-history availability independently of the business transcript", () => {
    const states: ("available" | "omitted" | "corrupt" | "incompatible")[] = [
      "available", "omitted", "corrupt", "incompatible",
    ];
    expect(states.map(sessionModelHistoryLabel)).toEqual([
      "可读取", "已省略", "数据校验失败", "版本不兼容",
    ]);
  });

  it("marks old Curator messages without a coverage receipt as unknown", () => {
    expect(curatorCoverageUnknown({ mode_id: "curator", role: "assistant", content: "旧结果" })).toBe(true);
    expect(curatorCoverageUnknown({ mode_id: "curator", role: "assistant", content: "结果", curator_coverage: { curator_coverage_version: 1 } })).toBe(false);
    expect(curatorCoverageUnknown({ mode_id: "research", role: "assistant", content: "旧结果" })).toBe(false);
  });
});
