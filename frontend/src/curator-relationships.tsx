import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Link2, Network, Tag } from "lucide-react";
import { useState } from "react";
import { workspaceRequest } from "./workspace-api";

type MapPage = { page_id: string; revision_id: string; title: string; path: string[]; tags: string[] };
type RelationshipMap = {
  pages: MapPage[];
  stored_links: { source_page_id: string; target_page_id: string; relation: "stored_page_link" }[];
  unavailable_links: { source_page_id: string; count: number }[];
  shared_tags: { tag_id: string; tag_name: string; page_ids: string[] }[];
  page_limit: number;
  link_limit: number;
  partial: boolean;
};

export type CuratorRecommendationView = {
  recommendation_id: string; kind: string; summary: string; suggested_value: string | null;
  sources: { page_id: string; revision_id: string; revision_number: number }[];
};

export function parseCuratorRecommendation(value: unknown): CuratorRecommendationView | null {
  if (!value || typeof value !== "object") return null;
  const item = value as Record<string, unknown>;
  const kinds = ["topic_cluster", "similar_pages", "suggested_tag", "suggested_folder",
    "suggested_link", "coverage_gap", "conflicting_content"];
  if (typeof item.recommendation_id !== "string" || !kinds.includes(String(item.kind)) ||
      typeof item.summary !== "string" || !Array.isArray(item.sources)) return null;
  const sources = item.sources;
  if (!sources.every((raw) => {
    if (!raw || typeof raw !== "object") return false;
    const source = raw as Record<string, unknown>;
    return typeof source.page_id === "string" && typeof source.revision_id === "string" &&
      Number.isInteger(source.revision_number);
  })) return null;
  return { recommendation_id: item.recommendation_id, kind: String(item.kind), summary: item.summary,
    suggested_value: typeof item.suggested_value === "string" ? item.suggested_value : null,
    sources: sources as CuratorRecommendationView["sources"] };
}

export function parseCuratorComparison(value: unknown) {
  if (!value || typeof value !== "object" || !Array.isArray((value as Record<string, unknown>).pages)) return null;
  const pages = (value as { pages: unknown[] }).pages;
  if (!pages.every((raw) => {
    if (!raw || typeof raw !== "object") return false;
    const page = raw as Record<string, unknown>;
    return typeof page.page_id === "string" && typeof page.revision_id === "string" &&
      Number.isInteger(page.revision_number) && typeof page.excerpt === "string" &&
      Array.isArray(page.path) && page.path.every((part) => typeof part === "string");
  })) return null;
  return pages as { page_id: string; revision_id: string; revision_number: number;
    excerpt: string; path: string[] }[];
}

export function CuratorRelationshipMap({ workspaceId, token, onOpenPage, initiallyOpen = false }: {
  workspaceId: string; token: string; onOpenPage: (pageId: string) => void;
  initiallyOpen?: boolean;
}) {
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState(initiallyOpen);
  const query = useQuery({
    queryKey: ["workspaces", workspaceId, "curator-relationships"],
    queryFn: ({ signal }) => workspaceRequest<RelationshipMap>(token,
      `/${workspaceId}/curator/relationships`, { signal }),
    retry: false, enabled: open,
  });
  const pageNames = new Map((query.data?.pages ?? []).map((page) => [page.page_id, page]));
  const needle = filter.trim().toLocaleLowerCase();
  const visiblePages = (query.data?.pages ?? []).filter((page) =>
    `${page.title} ${page.path.join(" / ")} ${page.tags.join(" ")}`.toLocaleLowerCase().includes(needle));
  const visibleIds = new Set(visiblePages.map((page) => page.page_id));
  const links = (query.data?.stored_links ?? []).filter((edge) =>
    visibleIds.has(edge.source_page_id) || visibleIds.has(edge.target_page_id));
  const groups = (query.data?.shared_tags ?? []).map((group) => ({
    ...group, page_ids: group.page_ids.filter((id) => visibleIds.has(id)),
  })).filter((group) => group.page_ids.length > 1);

  return <details className="curator-relationship-map" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary><Network size={14} aria-hidden="true" />知识关系地图</summary>
    <div className="curator-map-content">
      <label>筛选页面<input aria-label="筛选知识关系页面" value={filter}
        onChange={(event) => setFilter(event.target.value)} placeholder="标题、路径或标签" /></label>
      {query.isPending && <p role="status">正在读取已保存的页面关系…</p>}
      {query.isError && <p className="error" role="alert">知识关系暂时无法读取。<button type="button" onClick={() => void query.refetch()}>重试</button></p>}
      {query.data && <>
        <p className="curator-map-legend">显示已保存的页面链接和共享标签；模型建议会单独标记为推断。</p>
        {query.data.partial && <p role="status">当前地图受单次浏览上限约束，显示部分页面或链接。</p>}
        <section aria-label="页面列表">
          <h4>页面 · {visiblePages.length}</h4>
          {!visiblePages.length && <p>没有匹配的页面。</p>}
          <ul>{visiblePages.map((page) => <li key={page.page_id}>
            <button type="button" onClick={() => onOpenPage(page.page_id)} aria-label={`打开 ${page.path.join(" / ") || page.title}`}>
              <span>{page.title}</span><small>{page.path.join(" / ")}</small><ArrowUpRight size={12} />
            </button>
            {!!page.tags.length && <small className="curator-map-tags"><Tag size={11} />{page.tags.join(" · ")}</small>}
          </li>)}</ul>
        </section>
        <section aria-label="已保存的页面链接">
          <h4><Link2 size={13} />已保存链接 · {links.length}</h4>
          {!links.length && <p>筛选范围内没有已保存的页面链接。</p>}
          <ul>{links.map((edge) => <li key={`${edge.source_page_id}-${edge.target_page_id}`}>
            <button type="button" onClick={() => onOpenPage(edge.source_page_id)}>{pageNames.get(edge.source_page_id)?.title ?? "页面"}</button>
            <span aria-hidden="true">→</span>
            <button type="button" onClick={() => onOpenPage(edge.target_page_id)}>{pageNames.get(edge.target_page_id)?.title ?? "页面"}</button>
          </li>)}</ul>
        </section>
        {!!query.data.unavailable_links.length && <section aria-label="不可用的页面链接">
          <h4><Link2 size={13} />不可用的链接目标</h4>
          <ul>{query.data.unavailable_links.filter((item) => visibleIds.has(item.source_page_id)).map((item) =>
            <li key={item.source_page_id}>
              <button type="button" onClick={() => onOpenPage(item.source_page_id)}>
                {pageNames.get(item.source_page_id)?.title ?? "页面"}
              </button>
              <span>{item.count} 个链接目标当前不可用</span>
            </li>)}</ul>
        </section>}
        <section aria-label="共享标签关系">
          <h4><Tag size={13} />共享标签 · {groups.length}</h4>
          {!groups.length && <p>筛选范围内没有被多篇页面共享的标签。</p>}
          <ul>{groups.map((group) => <li key={group.tag_id}>
            <strong>{group.tag_name}</strong>
            <span>{group.page_ids.map((id) => <button type="button" key={id}
              onClick={() => onOpenPage(id)}>{pageNames.get(id)?.title ?? "页面"}</button>)}</span>
          </li>)}</ul>
        </section>
      </>}
    </div>
  </details>;
}
