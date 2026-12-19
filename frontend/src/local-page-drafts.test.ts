import "fake-indexeddb/auto";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { NoteBlocks } from "./editor-schema";
import { readLocalDrafts, removeUnchangedDraft, writeLocalDraft } from "./local-page-drafts";
import type { DraftMemory } from "./local-page-drafts";
import { hasUnsavedChanges, openDraft, reducePageDraft } from "./page-draft";

function storage() {
  const values = new Map<string, string>();
  return {
    get length() { return values.size; },
    key: (index: number) => Array.from(values.keys())[index] ?? null,
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
    removeItem: (key: string) => { values.delete(key); },
  };
}

function newScope() {
  return { ownerId: "owner", workspaceId: "workspace", pageId: crypto.randomUUID() };
}
const body = (text: string): NoteBlocks => [{
  id: "root", type: "paragraph", props: { backgroundColor: "default", textColor: "default", textAlignment: "left" }, children: [],
  content: [{ type: "text", text, styles: {} }],
}];

afterEach(() => vi.restoreAllMocks());

describe("browser drafts", () => {
  it("retains the latest scoped draft when the write transaction aborts", async () => {
    const scope = newScope();
    const memory: DraftMemory = new Map();
    const put = IDBObjectStore.prototype.put;
    expect(await writeLocalDraft(scope, "tab", { baseVersion: 2, blocks: body("已落盘") }, memory)).toBe(true);
    const failure = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(function (this: IDBObjectStore, value, key) {
      const request = put.call(this, value, key);
      this.transaction.abort();
      return request;
    });
    const latest = { baseVersion: 2, blocks: body("最后一次输入") };
    expect(await writeLocalDraft(scope, "tab", latest, memory)).toBe(false);
    expect(await readLocalDrafts(scope, memory)).toMatchObject([latest]);
    expect(await readLocalDrafts(scope, new Map())).toMatchObject([{ blocks: body("已落盘") }]);
    for (const field of ["ownerId", "workspaceId", "pageId"] as const) {
      expect(await readLocalDrafts({ ...scope, [field]: "other" }, memory)).toEqual([]);
    }
    failure.mockRestore();
    expect(await writeLocalDraft(scope, "tab", latest, memory)).toBe(true);
    expect(memory.size).toBe(0);
    expect(await readLocalDrafts(scope, new Map())).toMatchObject([latest]);
  });

  it("persists formatted blocks across reads and isolates each part of the page identity", async () => {
    const scope = newScope();
    const blocks = body("保存中的页面草稿");
    expect(await writeLocalDraft(scope, "tab", { baseVersion: 4, blocks }, new Map())).toBe(true);
    expect(await readLocalDrafts(scope, new Map())).toMatchObject([{ id: "tab", baseVersion: 4, blocks }]);
    for (const field of ["ownerId", "workspaceId", "pageId"] as const) {
      expect(await readLocalDrafts({ ...scope, [field]: "a-different-value" }, new Map())).toEqual([]);
    }
  });

  it("keeps failed or later edits and clears only the successful writer's entry", async () => {
    const scope = newScope();
    const memory: DraftMemory = new Map();
    const submitted = reducePageDraft(openDraft(1), { type: "edit" });
    await writeLocalDraft(scope, "first", { baseVersion: submitted.baseVersion, blocks: body("已提交") }, memory);
    await writeLocalDraft(scope, "second", { baseVersion: 1, blocks: body("另一标签页") }, memory);
    const failed = reducePageDraft(submitted, { type: "conflict" });
    expect(hasUnsavedChanges(failed)).toBe(true);
    expect((await readLocalDrafts(scope, memory)).find(({ id }) => id === "first")?.blocks).toEqual(body("已提交"));

    const continued = reducePageDraft(submitted, { type: "edit" });
    const saved = reducePageDraft(continued, { type: "saved", version: 2, changeCount: submitted.changeCount });
    expect(hasUnsavedChanges(saved)).toBe(true);
    await writeLocalDraft(scope, "first", { baseVersion: saved.baseVersion, blocks: body("随后输入") }, memory);
    expect((await readLocalDrafts(scope, memory)).find(({ id }) => id === "first")).toMatchObject({
      blocks: body("随后输入"), baseVersion: 2,
    });
    expect(await writeLocalDraft(scope, "first", null, memory)).toBe(true);
    expect(await readLocalDrafts(scope, memory)).toMatchObject([{ id: "second", blocks: body("另一标签页") }]);
  });

  it("does not clear a recovery record replaced by another editor after it was read", async () => {
    const scope = newScope();
    const memory: DraftMemory = new Map();
    await writeLocalDraft(scope, "tab", { baseVersion: 2, blocks: body("旧草稿") }, memory);
    const [original] = await readLocalDrafts(scope, memory);
    await writeLocalDraft(scope, "tab", { baseVersion: 2, blocks: body("更新的草稿") }, new Map());
    expect(await removeUnchangedDraft(scope, original, memory)).toBe(true);
    const [latest] = await readLocalDrafts(scope, memory);
    expect(latest.blocks).toEqual(body("更新的草稿"));
    expect(await removeUnchangedDraft(scope, latest, memory)).toBe(true);
    expect(await readLocalDrafts(scope, memory)).toEqual([]);
  });

  it("serializes writes and does not let an earlier save cleanup remove newer input", async () => {
    const scope = newScope();
    const memory: DraftMemory = new Map();
    const a = writeLocalDraft(scope, "writer", { baseVersion: 1, blocks: body("早期") }, memory);
    const b = writeLocalDraft(scope, "writer", null, memory);
    const c = writeLocalDraft(scope, "writer", { baseVersion: 2, blocks: body("最后一次") }, memory);
    await Promise.all([a, b, c]);
    expect(await readLocalDrafts(scope, new Map())).toMatchObject([{ baseVersion: 2, blocks: body("最后一次") }]);
    expect(memory.size).toBe(0);
  });

  it("ignores damaged legacy records and migrates a source once even across concurrent readers", async () => {
    const scope = newScope();
    const store = storage();
    const prefix = `folio.page-draft.v1/owner/workspace/${scope.pageId}/`;
    const key = prefix + "working";
    const record = { id: "working", stamp: "origin", baseVersion: 1, updatedAt: 2, blocks: body("有效记录") };
    store.setItem(prefix + "broken", "{");
    store.setItem(key, JSON.stringify(record));
    store.setItem("other-feature", "keep");
    expect(await readLocalDrafts({ ...scope, ownerId: "other" }, new Map(), store)).toEqual([]);
    const [first, second] = await Promise.all([readLocalDrafts(scope, new Map(), store), readLocalDrafts(scope, new Map(), store)]);
    expect(first).toEqual(second);
    expect(first).toMatchObject([{ baseVersion: 1, blocks: record.blocks }]);
    expect(store.getItem(key)).toBeNull();
    expect(await removeUnchangedDraft(scope, first[0], new Map())).toBe(true);
    store.setItem(key, JSON.stringify(record));
    expect(await readLocalDrafts(scope, new Map(), store)).toEqual([]);
    expect(store.getItem(prefix + "broken")).toBe("{");
    expect(store.getItem("other-feature")).toBe("keep");
  });

  it("keeps a legacy draft if its migrated content does not verify, and permits retry", async () => {
    const scope = newScope();
    const store = storage();
    const key = `folio.page-draft.v1/owner/workspace/${scope.pageId}/legacy`;
    const record = { id: "legacy", stamp: "origin", baseVersion: 1, updatedAt: 2, blocks: body("原内容") };
    const raw = JSON.stringify(record);
    store.setItem(key, raw);
    const put = IDBObjectStore.prototype.put;
    const tamper = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(function (this: IDBObjectStore, value, index) {
      return put.call(this, this.name === "drafts" ? { ...value, blocks: body("不同") } : value, index);
    });
    expect(await readLocalDrafts(scope, new Map(), store)).toMatchObject([{ blocks: record.blocks }]);
    expect(store.getItem(key)).toBe(raw);
    tamper.mockRestore();
    expect(await readLocalDrafts(scope, new Map(), store)).toMatchObject([{ blocks: record.blocks }]);
    expect(store.getItem(key)).toBeNull();
  });
});
