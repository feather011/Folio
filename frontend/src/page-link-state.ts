import { ancestorIds } from "./tree-structure";
import type { BacklinkList, KnowledgeNode, PageTarget } from "./workspace-api";

export const PAGE_LINK_TYPE = "folioPageLink";
const pageIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u;

export type PageLinkScope = {
  workspaceId: string;
  token: string;
  byId: ReadonlyMap<string, KnowledgeNode>;
  openPage: (id: string) => Promise<void>;
};

export function pageLinkOptions(byId: ReadonlyMap<string, KnowledgeNode>, keyword: string) {
  const search = keyword.trim().normalize("NFC").toLocaleLowerCase();
  const counts = new Map<string, number>();
  const pages = [];
  for (const node of byId.values()) {
    if (node.kind !== "page") continue;
    const path = Array.from(ancestorIds(byId, node.parent_id), (id) => byId.get(id)?.title ?? id).reverse();
    const key = JSON.stringify([...path, node.title]);
    counts.set(key, (counts.get(key) ?? 0) + 1);
    pages.push({ node, path, key });
  }
  return pages.filter(({ node }) => node.title.normalize("NFC").toLocaleLowerCase().includes(search))
    .map(({ node, path, key }) => ({
      node,
      path,
      label: (counts.get(key) ?? 0) > 1 ? `${node.title} (${node.id.slice(0, 8)})` : node.title,
    }))
    .sort((left, right) => left.label.localeCompare(right.label, "zh-CN") || left.node.id.localeCompare(right.node.id));
}

export function unresolvedPageIds(
  blocks: readonly unknown[],
  byId: ReadonlyMap<string, KnowledgeNode>,
) {
  const ids = new Set<string>();
  const content = (value: unknown) => {
    if (Array.isArray(value)) {
      value.forEach(content);
      return;
    }
    if (typeof value !== "object" || value === null || !("type" in value)) return;
    if (value.type === PAGE_LINK_TYPE && "props" in value && value.props && typeof value.props === "object"
      && "pageId" in value.props && typeof value.props.pageId === "string" && pageIdPattern.test(value.props.pageId)) {
      const id = value.props.pageId;
      if (byId.get(id)?.kind !== "page") ids.add(id);
    } else if (value.type === "tableContent" && "rows" in value && Array.isArray(value.rows)) {
      for (const row of value.rows) {
        if (typeof row === "object" && row !== null && "cells" in row) content(row.cells);
      }
    } else if (value.type === "tableCell" && "content" in value) {
      content(value.content);
    }
  };
  function visit(block: unknown) {
    if (typeof block !== "object" || block === null) return;
    if ("content" in block) content(block.content);
    if ("children" in block && Array.isArray(block.children)) block.children.forEach(visit);
  }
  blocks.forEach(visit);
  return Array.from(ids).sort();
}

export function backlinkState(backlinks: BacklinkList | undefined, failed: boolean) {
  if (failed) return "error";
  if (!backlinks) return "loading";
  return backlinks.source_count ? "results" : "empty";
}

export function pageLinkDisplay(
  titleSnapshot: string, node?: KnowledgeNode, resolved?: PageTarget, resolutionFailed = false,
) {
  if (node?.kind === "page") return { status: "active", label: node.title } as const;
  if (resolved?.status === "active" && resolved.title) return { status: "active", label: resolved.title } as const;
  if (resolved?.status === "trash") return { status: "trash", label: titleSnapshot } as const;
  if (resolved?.status === "missing") return { status: "missing", label: titleSnapshot } as const;
  return { status: resolutionFailed ? "error" : "pending", label: titleSnapshot } as const;
}
