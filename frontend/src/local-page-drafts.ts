import { openDB } from "idb";
import type { DBSchema, IDBPDatabase } from "idb";
import type { WorkspaceBlocks } from "./page-link-schema";

export type DraftScope = { ownerId: string; workspaceId: string; pageId: string };
type DraftBody = { baseVersion: number; blocks: WorkspaceBlocks };
export type LocalPageDraft = DraftBody & { id: string; stamp: string; updatedAt: number };
type StoredDraft = LocalPageDraft & { key: string; scope: string };
type PendingDraft = { record: StoredDraft | null };
export type DraftMemory = Map<string, PendingDraft>;
type DraftStorage = Pick<Storage, "length" | "key" | "getItem" | "setItem" | "removeItem">;
type LegacyDraft = { key: string; raw: string; draft: StoredDraft };

interface DraftDatabase extends DBSchema {
  drafts: { key: string; value: StoredDraft; indexes: { "by-scope": string } };
  migrations: { key: string; value: boolean };
}

let connection: Promise<IDBPDatabase<DraftDatabase>> | undefined;
const writes = new Map<string, Promise<boolean>>();

function database() {
  if (!connection) {
    let timedOut = false;
    const opened = openDB<DraftDatabase>("folio-page-drafts", 1, {
      upgrade(db) {
        db.createObjectStore("drafts", { keyPath: "key" }).createIndex("by-scope", "scope");
        db.createObjectStore("migrations");
      },
      blocking(_current, _next, event) {
        (event.target as IDBDatabase).close();
        connection = undefined;
      },
      terminated() {
        connection = undefined;
      },
    });
    connection = new Promise<IDBPDatabase<DraftDatabase>>((resolve, reject) => {
      const timer = setTimeout(() => {
        timedOut = true;
        reject(new Error("本机草稿数据库暂不可用。"));
      }, 2000);
      void opened.then((db) => {
        clearTimeout(timer);
        if (timedOut) db.close();
        else resolve(db);
      }, (error: unknown) => {
        clearTimeout(timer);
        reject(error);
      });
    }).catch((error: unknown) => {
      connection = undefined;
      throw error;
    });
  }
  return connection;
}

function draftPrefix({ ownerId, workspaceId, pageId }: DraftScope) {
  return "folio.page-draft.v1/" + [ownerId, workspaceId, pageId].map(encodeURIComponent).join("/") + "/";
}

function parseDraft(raw: string | null): LocalPageDraft | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw);
    if (typeof value?.id !== "string" || typeof value.stamp !== "string"
      || !Number.isSafeInteger(value.baseVersion) || value.baseVersion < 1
      || !Number.isFinite(value.updatedAt) || !Array.isArray(value.blocks) || !value.blocks.length
      || value.blocks.some((block: unknown) => !block || typeof block !== "object"
        || !("type" in block) || typeof block.type !== "string")) return null;
    return value;
  } catch {
    return null;
  }
}

function storedDraft(prefix: string, draft: LocalPageDraft): StoredDraft {
  return { ...draft, scope: prefix, key: prefix + encodeURIComponent(draft.id) };
}

function legacyDrafts(prefix: string, store?: DraftStorage) {
  const drafts: LegacyDraft[] = [];
  try {
    store ??= window.localStorage;
    for (let index = 0; index < store.length; index++) {
      const key = store.key(index);
      if (!key?.startsWith(prefix)) continue;
      const raw = store.getItem(key);
      const draft = parseDraft(raw);
      if (raw && draft && key === prefix + encodeURIComponent(draft.id)) {
        const id = `legacy:${JSON.stringify([draft.id, draft.stamp])}`;
        drafts.push({ key, raw, draft: storedDraft(prefix, { ...draft, id }) });
      }
    }
  } catch {
    // Recovery can still use IndexedDB and the current tab's memory.
  }
  return drafts;
}

function clearLegacy(legacy: LegacyDraft, store: DraftStorage = window.localStorage) {
  if (store.getItem(legacy.key) === legacy.raw) store.removeItem(legacy.key);
}

function sameDraft(actual: StoredDraft | undefined, expected: StoredDraft) {
  return !!actual && actual.key === expected.key && actual.scope === expected.scope
    && actual.id === expected.id && actual.stamp === expected.stamp && actual.updatedAt === expected.updatedAt
    && actual.baseVersion === expected.baseVersion && JSON.stringify(actual.blocks) === JSON.stringify(expected.blocks);
}

async function migrateLegacy(db: IDBPDatabase<DraftDatabase>, { draft }: LegacyDraft) {
  const transaction = db.transaction(["drafts", "migrations"], "readwrite");
  const receipts = transaction.objectStore("migrations");
  const done = transaction.done;
  try {
    const verified = await receipts.get(draft.key);
    if (verified !== true) {
      await Promise.all([
        transaction.objectStore("drafts").put(draft),
        receipts.put(false, draft.key),
      ]);
    }
    await done;
    if (verified === true) return true;
    if (!sameDraft(await db.get("drafts", draft.key), draft)) return false;
    await db.put("migrations", true, draft.key);
    return true;
  } catch (error) {
    await done.catch(() => undefined);
    throw error;
  }
}

export async function readLocalDrafts(scope: DraftScope, memory: DraftMemory, legacyStore?: DraftStorage) {
  const prefix = draftPrefix(scope);
  const drafts = new Map<string, StoredDraft>();
  const legacy = legacyDrafts(prefix, legacyStore);
  const fallback = new Set(legacy);
  try {
    const db = await database();
    for (const source of legacy) {
      try {
        if (await migrateLegacy(db, source)) {
          fallback.delete(source);
          clearLegacy(source, legacyStore);
        }
      } catch {
        // Keep an unverified legacy copy discoverable.
      }
    }
    for (const draft of await db.getAllFromIndex("drafts", "by-scope", prefix)) drafts.set(draft.key, draft);
  } catch {
    // Local storage and memory can still provide recoverable drafts.
  }
  for (const { draft } of fallback) drafts.set(draft.key, draft);
  for (const [key, { record }] of memory) {
    if (!key.startsWith(prefix)) continue;
    if (record) drafts.set(key, record);
    else drafts.delete(key);
  }
  return [...drafts.values()].sort((left, right) => right.updatedAt - left.updatedAt || left.id.localeCompare(right.id));
}

function enqueue(key: string, write: () => Promise<boolean>) {
  const pending = (writes.get(key) ?? Promise.resolve()).then(write, write);
  writes.set(key, pending);
  void pending.then(() => { if (writes.get(key) === pending) writes.delete(key); });
  return pending;
}

export function writeLocalDraft(scope: DraftScope, id: string, body: DraftBody | null, memory: DraftMemory) {
  const prefix = draftPrefix(scope);
  const key = prefix + encodeURIComponent(id);
  const record = body ? storedDraft(prefix, { ...structuredClone(body), id, stamp: crypto.randomUUID(), updatedAt: Date.now() }) : null;
  const pending = { record };
  memory.set(key, pending);
  return enqueue(key, async () => {
    if (memory.get(key) !== pending) return false;
    try {
      const db = await database();
      const transaction = db.transaction("drafts", "readwrite");
      await Promise.all([record ? transaction.store.put(record) : transaction.store.delete(key), transaction.done]);
      const verified = await db.get("drafts", key);
      if (record ? sameDraft(verified, record) : verified === undefined) {
        if (memory.get(key) === pending) memory.delete(key);
        return true;
      }
    } catch {
      // The tab retains the latest input until a write is verified.
    }
    return false;
  });
}

export function removeUnchangedDraft(scope: DraftScope, draft: LocalPageDraft, memory: DraftMemory) {
  const prefix = draftPrefix(scope);
  const key = prefix + encodeURIComponent(draft.id);
  return enqueue(key, async () => {
    const pending = memory.get(key);
    if (pending && pending.record?.stamp !== draft.stamp) return true;
    try {
      const db = await database();
      const transaction = db.transaction("drafts", "readwrite");
      const done = transaction.done;
      try {
        const stored = await transaction.store.get(key);
        if (stored?.stamp === draft.stamp && memory.get(key) === pending) await transaction.store.delete(key);
        await done;
      } catch (error) {
        await done.catch(() => undefined);
        throw error;
      }
      if (memory.get(key) === pending) memory.delete(key);
      return true;
    } catch {
      return false;
    }
  });
}

export function legacyDraftIsPending(scope: DraftScope, draft: LocalPageDraft) {
  return legacyDrafts(draftPrefix(scope)).some((source) => source.draft.id === draft.id);
}

export function discardLegacyDraft(scope: DraftScope, draft: LocalPageDraft) {
  try {
    const source = legacyDrafts(draftPrefix(scope)).find(({ draft: candidate }) => candidate.id === draft.id);
    if (source) clearLegacy(source);
    return true;
  } catch {
    return false;
  }
}
