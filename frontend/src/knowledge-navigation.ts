import { ancestorIds } from "./tree-structure";
import type { KnowledgeNode } from "./workspace-api";

export function knowledgeAncestors(byId: ReadonlyMap<string, KnowledgeNode>, node: KnowledgeNode) {
  const ids = ancestorIds(byId, node.parent_id);
  ids.delete(node.id);
  return Array.from(ids, (id) => byId.get(id)).filter((item) => item !== undefined).reverse();
}

export function knowledgePath(byId: ReadonlyMap<string, KnowledgeNode>, node: KnowledgeNode, root: string) {
  return [root, ...knowledgeAncestors(byId, node).map(({ title }) => title)].join(" / ");
}

export function titleMatches(byId: ReadonlyMap<string, KnowledgeNode>, query: string, root: string) {
  const term = query.trim().toLowerCase();
  if (!term) return [];
  const matches = [];
  for (const node of byId.values()) {
    const title = node.title.toLowerCase();
    if (title.includes(term)) {
      matches.push({ node, path: knowledgePath(byId, node, root), prefix: title.startsWith(term) });
    }
  }
  return matches.sort((a, b) => Number(b.prefix) - Number(a.prefix)
    || a.path.localeCompare(b.path, "zh-CN") || a.node.title.localeCompare(b.node.title, "zh-CN")
    || a.node.id.localeCompare(b.node.id));
}

export const locatorResultLimit = 50;

const recentLimit = 10;

export function recentPagesKey(ownerId: string, workspaceId: string) {
  return "folio.recent-pages.v1/" + JSON.stringify([ownerId, workspaceId]);
}

export function readRecentPages(key: string, storage?: Pick<Storage, "getItem">): string[] {
  try {
    const value: unknown = JSON.parse((storage ?? window.localStorage).getItem(key) ?? "[]");
    return Array.isArray(value)
      ? [...new Set(value.filter((id): id is string => typeof id === "string" && !!id))].slice(0, recentLimit)
      : [];
  } catch {
    return [];
  }
}

export function recordRecentPage(ids: readonly string[], id: string) {
  return [id, ...ids.filter((previous) => previous !== id)].slice(0, recentLimit);
}

export function activeRecentPages(ids: readonly string[], byId: ReadonlyMap<string, KnowledgeNode>) {
  return ids.map((id) => byId.get(id)).filter((node): node is KnowledgeNode => node?.kind === "page");
}
