import { describe, expect, it } from "vitest";
import { historyRequestState, restoreFeedback, revisionRestorePrompt, selectedRevision } from "./page-history-state";

describe("page history", () => {
  const revisions = [
    { version: 3, created_at: "2026-11-24T08:30:00Z" },
    { version: 2, created_at: "2026-11-24T07:00:00Z" },
    { version: 1, created_at: "2026-11-24T06:00:00Z" },
  ];

  it("shows the newest revision by default and keeps the selected historical entry after a restore", () => {
    expect(selectedRevision(revisions)?.version).toBe(3);
    expect(selectedRevision(revisions, 2)).toBe(revisions[1]);
    const restored = [{ version: 4, created_at: "2026-11-24T09:00:00Z" }, ...revisions];
    expect(selectedRevision(restored, 2)).toBe(revisions[1]);
    expect(selectedRevision([], 2)).toBeUndefined();
  });

  it("shows request failures even if a stale preview previously loaded", () => {
    expect(historyRequestState({ isPending: true, isError: false })).toBe("loading");
    expect(historyRequestState({ isPending: false, isError: false, data: revisions })).toBe("ready");
    expect(historyRequestState({ isPending: false, isError: true, data: revisions[0] })).toBe("error");
    expect(historyRequestState({ isPending: false, isError: false })).toBe("empty");
  });

  it("warns about discarding unsaved work only when a historical restore succeeds", () => {
    expect(revisionRestorePrompt(2, false)).toBe("将历史版本 2 恢复为新版本？");
    expect(revisionRestorePrompt(2, true)).toBe("将历史版本 2 恢复为新版本？恢复成功后会丢弃编辑器中未保存的内容。");
  });

  it("prompts to review and confirm again after a server conflict", () => {
    expect(restoreFeedback("当前正文版本已变化。", true)).toContain("再确认是否恢复");
    expect(restoreFeedback("读取失败。", false)).toBe("读取失败。");
    expect(restoreFeedback(undefined, false)).toBeUndefined();
  });
});
