import { describe, expect, it } from "vitest";
import { backlinkState, pageLinkDisplay, pageLinkOptions, unresolvedPageIds } from "./page-link-state";
import type { KnowledgeNode } from "./workspace-api";

const folder: KnowledgeNode = { kind: "folder", id: "folder", title: "资料", parent_id: null };
const target: KnowledgeNode = { kind: "page", id: "aaaaaaaa-1111-1111-1111-111111111111", title: "例会", parent_id: folder.id };
const duplicate = { ...target, id: "bbbbbbbb-1111-1111-1111-111111111111" };
const absentId = "cccccccc-1111-1111-1111-111111111111";
const nodes = new Map([folder, target, duplicate].map((node) => [node.id, node]));

describe("internal page links", () => {
  it("picks only Pages and disambiguates identical titles and paths by stable ID", () => {
    expect(pageLinkOptions(nodes, "资料")).toEqual([]);
    expect(pageLinkOptions(nodes, " 例会 ")).toEqual([
      { node: target, path: ["资料"], label: "例会 (aaaaaaaa)" },
      { node: duplicate, path: ["资料"], label: "例会 (bbbbbbbb)" },
    ]);
  });

  it("only batches distinct unresolved IDs from actual inline and table content", () => {
    const link = (pageId: string) => ({ type: "folioPageLink", props: { pageId } });
    const blocks = [{ content: [link(target.id), link("invalid")], children: [
      { content: { type: "tableContent", rows: [null, { cells: [[link(absentId)], { type: "tableCell", content: [link(absentId)] }] }] } },
    ] }];
    expect(unresolvedPageIds(blocks, nodes)).toEqual([absentId]);
  });

  it("renders renamed Pages immediately and distinguishes trash, missing and a recoverable request failure", () => {
    const resolve = (status: "trash" | "missing") => ({ page_id: absentId, status, title: null });
    expect(pageLinkDisplay("原名", { ...target, title: "新名" })).toEqual({ status: "active", label: "新名" });
    expect(pageLinkDisplay("原名", undefined, resolve("trash"))).toEqual({ status: "trash", label: "原名" });
    expect(pageLinkDisplay("原名", undefined, resolve("missing"))).toEqual({ status: "missing", label: "原名" });
    expect(pageLinkDisplay("原名", undefined, undefined, true).status).toBe("error");
    expect(pageLinkDisplay("原名").status).toBe("pending");
  });

  it("uses server backlink counts and hides stale results after an error", () => {
    const empty = { source_count: 0, sources: [] };
    const populated = { source_count: 1, sources: [{ page_id: target.id, title: target.title, path: ["资料"] }] };
    expect(backlinkState(undefined, false)).toBe("loading");
    expect(backlinkState(empty, false)).toBe("empty");
    expect(backlinkState(populated, false)).toBe("results");
    expect(backlinkState(populated, true)).toBe("error");
  });
});
