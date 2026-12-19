import { describe, expect, it } from "vitest";
import { fileSelection, importCounts, mustRefreshPreview } from "./markdown-import";
import { WorkspaceRequestError } from "./workspace-api";

describe("Markdown import", () => {
  it("distinguishes one ZIP from a batch of UTF-8 Markdown files", () => {
    expect(fileSelection([]).kind).toBe("error");
    expect(fileSelection([{ name: "archive.ZIP", size: 12 }]).kind).toBe("zip");
    expect(fileSelection([{ name: "a.md", size: 10 }, { name: "b.markdown", size: 10 }]).kind).toBe("markdown");
    expect(fileSelection([{ name: "a.zip", size: 10 }, { name: "a.md", size: 10 }]).kind).toBe("error");
    expect(fileSelection([{ name: "huge.md", size: 1024 * 1024 + 1 }]).kind).toBe("error");
  });

  it("renders authoritative preview and result counts consistently", () => {
    expect(importCounts({
      folders: 2, pages: 3, tags: 1, skipped: 4, renamed: 1, items: [], warnings: [], destination_title: "根",
    })).toBe("文件夹 2 · 页面 3 · 标签 1 · 跳过 4 · 改名 1");
  });

  it("requires a fresh preview for conflicts or expiration, while allowing transient retries", () => {
    for (const status of [404, 409, 410]) expect(mustRefreshPreview(new WorkspaceRequestError("状态变化", status))).toBe(true);
    expect(mustRefreshPreview(new WorkspaceRequestError("暂时离线", 503))).toBe(false);
    expect(mustRefreshPreview(new Error("Network unavailable"))).toBe(false);
  });
});
