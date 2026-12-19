import { describe, expect, it } from "vitest";
import { ancestorIds, moveTargets, reduceStructure } from "./tree-structure";
import type { KnowledgeNode } from "./workspace-api";

const source: KnowledgeNode = { id: "source", parent_id: null, kind: "folder", title: "资料" };
const nested: KnowledgeNode = { id: "nested", parent_id: source.id, kind: "folder", title: "子文件夹" };
const page: KnowledgeNode = { id: "page", parent_id: nested.id, kind: "page", title: "版本页" };
const first: KnowledgeNode = { id: "11111111-first", parent_id: null, kind: "folder", title: "目标" };
const second: KnowledgeNode = { id: "22222222-second", parent_id: null, kind: "folder", title: "目标" };
const section: KnowledgeNode = { id: "section", parent_id: second.id, kind: "page", title: "章节" };
const byId = new Map([source, nested, page, first, second, section].map((node) => [node.id, node]));

describe("knowledge tree structure", () => {
  it("offers valid target paths and distinguishes duplicate names by node ID", () => {
    expect(moveTargets(source, byId)).toEqual([
      { id: first.id, label: "目标 (11111111)" },
      { id: second.id, label: "目标 (22222222)" },
    ]);
    expect(moveTargets(page, byId)).toContainEqual({ id: section.id, label: "目标 / 章节" });
    expect([...ancestorIds(byId, page.id)]).toEqual([page.id, nested.id, source.id]);
    expect([...ancestorIds(byId, null)]).toEqual([]);
  });

  it("keeps the move destination on failure and resets the dialog on success", () => {
    const opened = reduceStructure(null, { type: "open", action: { type: "move", node: page, parentId: nested.id } });
    const choosingRoot = reduceStructure(opened, { type: "target", parentId: null });
    const failed = reduceStructure(choosingRoot, { type: "failure", message: "目标已失效" });
    expect(failed).toEqual({ action: { type: "move", node: page, parentId: null }, error: "目标已失效" });
    expect(reduceStructure(failed, { type: "target", parentId: second.id })).toEqual({
      action: { type: "move", node: page, parentId: second.id }, error: null,
    });
    expect(reduceStructure(choosingRoot, { type: "success" })).toBeNull();
  });

  it("opens a deletion confirmation, keeps it on failure and clears it on cancel or success", () => {
    const confirmation = reduceStructure(null, {
      type: "open", action: { type: "delete", node: page, mode: "keep-children" },
    });
    const failed = reduceStructure(confirmation, { type: "failure", message: "范围已变化" });
    expect(failed).toEqual({ action: { type: "delete", node: page, mode: "keep-children" }, error: "范围已变化" });
    expect(reduceStructure(failed, { type: "mode", mode: "subtree" })).toEqual({
      action: { type: "delete", node: page, mode: "subtree" }, error: null,
    });
    expect(reduceStructure(failed, { type: "cancel" })).toBeNull();
    expect(reduceStructure(confirmation, { type: "success" })).toBeNull();
  });
});
