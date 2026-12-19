import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { WorkspaceDialog } from "./structure-dialog";
import { PageLinkContext } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import { backlinkState, pageLinkOptions, unresolvedPageIds } from "./page-link-state";
import type { PageLinkScope } from "./page-link-state";
import { backlinksKey, pageTargetsKey, workspaceRequest } from "./workspace-api";
import type { BacklinkList, KnowledgeNode, PageTarget } from "./workspace-api";

export function PageLinkDocument({ scope, blocks, children }: {
  scope: PageLinkScope;
  blocks: WorkspaceBlocks;
  children: ReactNode;
}) {
  const ids = unresolvedPageIds(blocks, scope.byId);
  const targets = useQuery({
    queryKey: [...pageTargetsKey(scope.workspaceId), ids],
    queryFn: async ({ signal }) => {
      const results: PageTarget[] = [];
      for (let offset = 0; offset < ids.length; offset += 100) {
        const items = await workspaceRequest<PageTarget[]>(scope.token, `/${scope.workspaceId}/link-targets/resolve`, {
          method: "POST", body: JSON.stringify({ ids: ids.slice(offset, offset + 100) }), signal,
        });
        results.push(...items);
      }
      return results;
    },
    enabled: ids.length > 0,
    retry: false,
  });
  const resolved = useMemo(() => new Map((targets.isError ? [] : targets.data ?? []).map((target) => [target.page_id, target])),
    [targets.data, targets.isError]);
  return <PageLinkContext.Provider value={{ scope, resolved, failed: targets.isError }}>
    {targets.isError && <div className="tag-actions">
      <p role="alert" className="error">暂时无法确认页面链接状态。</p>
      <button type="button" className="button button-outline" onClick={() => void targets.refetch()}>重试链接</button>
    </div>}
    {children}
  </PageLinkContext.Provider>;
}

export function PageLinkPicker({ scope, cancel, insert }: {
  scope: PageLinkScope;
  cancel: () => void;
  insert: (page: KnowledgeNode) => void;
}) {
  const [query, setQuery] = useState("");
  const choices = pageLinkOptions(scope.byId, query);
  return <WorkspaceDialog title="插入页面链接" pending={false} cancel={cancel} confirm={() => {
    if (choices.length === 1) insert(choices[0].node);
  }}>
    <div id="structure-description" className="page-link-picker">
      <label htmlFor="page-link-target">搜索目标页面</label>
      <input autoFocus id="page-link-target" type="search" value={query} onChange={(event) => setQuery(event.target.value)} />
      {choices.length === 0 && <p role="status">没有匹配的页面。</p>}
      {choices.length > 0 && <ul className="workspace-search-results" aria-label="页面链接目标">
        {choices.map(({ node, label, path }) => <li key={node.id}>
          <button type="button" className="workspace-search-result" aria-label={`链接到 ${label}`}
            onClick={() => insert(node)}>
            <strong>{label}</strong><span>{path.join(" / ") || "Workspace 根目录"}</span>
          </button>
        </li>)}
      </ul>}
    </div>
    <div className="entry-actions">
      <button type="button" className="button button-outline" onClick={cancel}>取消</button>
    </div>
  </WorkspaceDialog>;
}

export function PageBacklinks({ scope, pageId }: { scope: PageLinkScope; pageId: string }) {
  const [openError, setOpenError] = useState("");
  const backlinks = useQuery({
    queryKey: [...backlinksKey(scope.workspaceId), pageId],
    queryFn: ({ signal }) => workspaceRequest<BacklinkList>(scope.token, `/${scope.workspaceId}/pages/${pageId}/backlinks`, { signal }),
    retry: false,
  });
  const state = backlinkState(backlinks.data, backlinks.isError);
  return <section className="page-backlinks" aria-label="反向引用">
    <h2>反向引用{backlinks.data && state !== "error" ? `（${backlinks.data.source_count}）` : ""}</h2>
    {state === "loading" && <p role="status">正在读取反向引用…</p>}
    {state === "error" && <div className="tag-actions"><p role="alert" className="error">{backlinks.error?.message}</p>
      <button type="button" className="button button-outline" onClick={() => void backlinks.refetch()}>重试反向引用</button></div>}
    {openError && <p role="alert" className="error">{openError}</p>}
    {state === "empty" && <p>暂无反向引用。</p>}
    {state === "results" && <ul className="workspace-search-results" aria-label="来源页面">
      {backlinks.data?.sources.map(({ page_id, title, path }) => <li key={page_id}>
        <button type="button" className="workspace-search-result" aria-label={`打开引用来源 ${title}`} onClick={() => {
          setOpenError("");
          void scope.openPage(page_id).catch((error: Error) => setOpenError(error.message));
        }}>
          <strong>{title}</strong><span>{path.join(" / ") || "Workspace 根目录"}</span>
        </button>
      </li>)}
    </ul>}
  </section>;
}
