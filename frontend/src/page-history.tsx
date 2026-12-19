import { useCreateBlockNote } from "@blocknote/react";
import { BlockNoteView } from "@blocknote/shadcn";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { historyRequestState, selectedRevision } from "./page-history-state";
import { richContentExtensions } from "./editor-schema";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import type { PageLinkScope } from "./page-link-state";
import { PageLinkDocument } from "./page-links";
import { pageHistoryKey, workspaceRequest } from "./workspace-api";
import type { PageDocument, PageRevision, PageRevisionSummary } from "./workspace-api";

function RevisionBody({ label, blocks, links }: { label: string; blocks: WorkspaceBlocks; links: PageLinkScope }) {
  const editor = useCreateBlockNote({
    schema: workspaceNoteSchema,
    extensions: richContentExtensions,
    initialContent: blocks,
    domAttributes: { editor: { "aria-label": label, "aria-readonly": "true" } },
  }, [blocks, label]);
  return (
    <section className="revision-body" aria-label={label}>
      <h4>{label}</h4>
      <PageLinkDocument scope={links} blocks={blocks}>
        <BlockNoteView editor={editor} theme="light" editable={false} />
      </PageLinkDocument>
    </section>
  );
}

export function PageHistory({
  page, links, busy, onSelect, onRestore, restoring, restoreError, retryCurrent,
}: {
  page: PageDocument;
  links: PageLinkScope;
  busy: boolean;
  onSelect: () => void;
  onRestore: (revision: number) => void;
  restoring: boolean;
  restoreError?: string;
  retryCurrent?: () => void;
}) {
  const { token, workspaceId } = links;
  const [requested, setRequested] = useState<number>();
  const [compare, setCompare] = useState(false);
  const key = pageHistoryKey(workspaceId, page.id);
  const path = `/${workspaceId}/pages/${page.id}/revisions`;
  const revisions = useQuery({
    queryKey: [...key, "list"],
    queryFn: ({ signal }) => workspaceRequest<PageRevisionSummary[]>(token, path, { signal }),
  });
  const selected = selectedRevision(revisions.data ?? [], requested);
  const revision = useQuery({
    queryKey: [...key, selected?.version],
    queryFn: ({ signal }) => workspaceRequest<PageRevision>(token, `${path}/${selected?.version}`, { signal }),
    enabled: !!selected,
  });
  const listState = historyRequestState(revisions);
  const revisionState = historyRequestState(revision);
  const snapshot = revisionState === "ready" ? revision.data : undefined;

  return (
    <section className="page-history" aria-label="历史版本">
      <h3>历史版本</h3>
      {listState === "loading" && <p role="status">正在读取历史版本…</p>}
      {listState === "error" && <div className="history-feedback">
        <p className="error" role="alert">{revisions.error?.message}</p>
        <button className="button button-outline" onClick={() => void revisions.refetch()}>重试列表</button>
      </div>}
      {listState === "ready" && !selected && <p>暂无历史版本。</p>}
      {listState === "ready" && selected && (
        <>
          <ul className="revision-list" aria-label="版本列表">
            {revisions.data?.map(({ version, created_at }) => (
              <li key={version}>
                <button className="button button-outline" aria-pressed={version === selected.version}
                  onClick={() => { setRequested(version); onSelect(); }} disabled={restoring}>
                  <span>版本 {version}</span>
                  <time dateTime={created_at}>{new Date(created_at).toLocaleString()}</time>
                  {version === page.version && <small>当前版本</small>}
                </button>
              </li>
            ))}
          </ul>
          <div className="history-feedback">
            <label><input type="checkbox" checked={compare} onChange={(event) => setCompare(event.target.checked)} /> 对比当前版本</label>
            <button className="button button-outline" onClick={() => snapshot && onRestore(snapshot.version)}
              disabled={!snapshot || busy || !!retryCurrent}>
              {restoring ? "正在恢复…" : "恢复为新版本"}
            </button>
          </div>
          {restoreError && <p className="error" role="alert">{restoreError}</p>}
          {retryCurrent && <button className="button button-outline" disabled={busy} onClick={retryCurrent}>重新读取当前版本</button>}
          {revisionState === "loading" && <p role="status">正在读取快照…</p>}
          {revisionState === "error" && <div className="history-feedback">
            <p className="error" role="alert">{revision.error?.message}</p>
            <button className="button button-outline" onClick={() => void revision.refetch()}>重试预览</button>
          </div>}
          {snapshot && <div className={compare ? "revision-compare" : undefined}>
            <RevisionBody label={`历史版本 ${snapshot.version}`} blocks={snapshot.blocks} links={links} />
            {compare && <RevisionBody label={`当前已保存版本 ${page.version}`} blocks={page.blocks} links={links} />}
          </div>}
        </>
      )}
    </section>
  );
}
