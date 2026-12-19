import { describe, expect, it } from "vitest";
import { activeRecentPages, knowledgeAncestors, knowledgePath, locatorResultLimit, readRecentPages, recentPagesKey, recordRecentPage, titleMatches } from "./knowledge-navigation";
import type { KnowledgeNode } from "./workspace-api";

function node(id: string, title: string, parent_id: string | null = null, kind: KnowledgeNode["kind"] = "page"): KnowledgeNode {
  return { id, title, parent_id, kind };
}

function tree(...nodes: KnowledgeNode[]) {
  return new Map(nodes.map((item) => [item.id, item]));
}

describe("knowledge navigation", () => {
  it("matches titles literally, distinguishes types and includes all ancestors", () => {
    const folder = node("a", "计划", null, "folder");
    const parent = node("b", "计划 Book", folder.id);
    const page = node("c", "计划 Book", parent.id);
    const byId = tree(page, parent, folder);
    expect(titleMatches(byId, " 计划 ", "工作区").map(({ node: { id } }) => id)).toEqual(["a", "b", "c"]);
    expect(titleMatches(byId, "BOOK", "工作区").map(({ node: { id }, path }) => ({ id, path }))).toEqual([
      { id: "b", path: "工作区 / 计划" }, { id: "c", path: "工作区 / 计划 / 计划 Book" },
    ]);
    for (const query of ["", "  ", "正文独有词", "[.*]"]) expect(titleMatches(byId, query, "工作区")).toEqual([]);
  });

  it("prefers prefixes and breaks identical labels by node ID", () => {
    const byId = tree(node("z", "other Plan"), node("b", "Plan"), node("a", "Plan"));
    expect(titleMatches(byId, "plan", "工作区").map(({ node: { id } }) => id)).toEqual(["a", "b", "z"]);
    expect(locatorResultLimit).toBe(50);
  });

  it("handles missing parents and cycles without repeating a node", () => {
    const a = node("a", "A", "b");
    const b = node("b", "B", "a");
    expect(knowledgeAncestors(tree(a, b), a)).toEqual([b]);
    expect(knowledgePath(tree(a), a, "根")).toBe("根");
  });

  it("stores scoped recent page IDs in order and derives labels from the active tree", () => {
    const key = recentPagesKey("owner", "workspace");
    expect(key).not.toBe(recentPagesKey("other", "workspace"));
    expect(key).not.toBe(recentPagesKey("owner", "other"));
    const storage = { getItem: (requested: string) => requested === key ? '["a","b","a","f",null,"trash"]' : null };
    const ids = readRecentPages(key, storage);
    expect(ids).toEqual(["a", "b", "f", "trash"]);
    expect(recordRecentPage(ids, "b")).toEqual(["b", "a", "f", "trash"]);
    expect(recordRecentPage(Array.from({ length: 10 }, (_, i) => String(i)), "new")).toHaveLength(10);
    const a = node("a", "Renamed");
    expect(activeRecentPages(ids, tree(a, node("f", "Folder", null, "folder")))).toEqual([a]);
    expect(readRecentPages(key, { getItem: () => "broken" })).toEqual([]);
  });
});
