import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Folder } from "lucide-react";
import { useState } from "react";
import { WorkspaceDialog } from "./structure-dialog";
import { WorkspaceRequestError, workspaceRequest, workspaceSearchKey } from "./workspace-api";
import type { KnowledgeNode, TrashEntry, TrashPreview } from "./workspace-api";

export function WorkspaceTrash({ workspaceId, token, close, selectRestored, onTreeChange }: {
  workspaceId: string;
  token: string;
  close: () => void;
  selectRestored: (node: KnowledgeNode) => void;
  onTreeChange: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const cache = useQueryClient();
  const key = ["workspaces", workspaceId, "trash"];
  const route = `/${workspaceId}/trash`;
  const entries = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => workspaceRequest<TrashEntry[]>(token, route, { signal }),
    retry: false,
  });
  const preview = useQuery({
    queryKey: [...key, "empty-preview"],
    queryFn: ({ signal }) => workspaceRequest<TrashPreview>(token, `${route}/empty-preview`, { signal }),
    enabled: confirming,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const restore = useMutation({
    mutationFn: (id: string) => workspaceRequest<KnowledgeNode>(token, `${route}/${id}/restore`, { method: "POST" }),
    onSuccess: async () => {
      void cache.invalidateQueries({ queryKey: workspaceSearchKey(workspaceId) });
      await Promise.all([
        cache.invalidateQueries({ queryKey: key, exact: true }),
        cache.invalidateQueries({ queryKey: ["workspaces", workspaceId, "nodes"], exact: true }),
      ]);
      onTreeChange();
    },
  });
  const empty = useMutation({
    mutationFn: (confirmation: string) => workspaceRequest<void>(token, `${route}/empty`, {
      method: "POST", body: JSON.stringify({ confirmation }),
    }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: key, exact: true });
      onTreeChange();
      setConfirming(false);
    },
    onError: (error) => {
      if (error instanceof WorkspaceRequestError && error.status === 409) {
        void entries.refetch();
        void preview.refetch();
      }
    },
  });
  const canEmpty = !!preview.data?.node_count && !preview.isFetching && !preview.isError && !empty.isPending;
  const titleCounts = new Map<string, number>();
  for (const entry of entries.data ?? []) titleCounts.set(entry.title, (titleCounts.get(entry.title) ?? 0) + 1);

  return (
    <section className="trash-view" aria-label="回收站条目">
      <div className="entry-actions trash-toolbar">
        <button className="button button-outline" onClick={close}>返回知识库</button>
        <button className="button button-outline" disabled={!entries.data?.length || restore.isPending}
          onClick={() => { empty.reset(); setConfirming(true); }}>清空回收站</button>
      </div>
      {entries.isPending && <p role="status">正在加载回收站…</p>}
      {entries.isError && (
        <div>
          <p role="alert" className="error">{entries.error.message}</p>
          <button className="button button-outline" onClick={() => void entries.refetch()}>重试</button>
        </div>
      )}
      {restore.isError && <p role="alert" className="error">{restore.error.message}</p>}
      {entries.data?.length === 0 && <p>回收站是空的。</p>}
      {!!entries.data?.length && (
        <ul className="trash-list">
          {entries.data.map((entry) => {
            const Icon = entry.kind === "folder" ? Folder : FileText;
            const title = (titleCounts.get(entry.title) ?? 0) > 1
              ? `${entry.title} (${entry.node_id.slice(0, 8)})` : entry.title;
            return (
              <li key={entry.id}>
                <Icon size={19} aria-hidden="true" />
                <div className="trash-item-label">
                  <strong>{title}</strong>
                  <span>{entry.kind === "folder" ? "文件夹" : "页面"} · {entry.node_count} 个节点 · {
                    new Date(entry.deleted_at).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" })
                  }</span>
                </div>
                <button className="button button-outline" disabled={restore.isPending}
                  aria-label={`恢复 ${title}`}
                  onClick={() => restore.mutate(entry.id, { onSuccess: selectRestored })}>恢复</button>
              </li>
            );
          })}
        </ul>
      )}
      {confirming && (
        <WorkspaceDialog title="清空回收站" pending={empty.isPending} cancel={() => setConfirming(false)}
          confirm={() => { if (canEmpty && preview.data) empty.mutate(preview.data.confirmation); }}>
          <div id="structure-description">
            {preview.isFetching && <p role="status">正在核对影响范围…</p>}
            {preview.data && !preview.isFetching && !preview.isError && (
              <p>将永久删除 {preview.data.node_count} 个节点，其中 {preview.data.page_count} 个页面及其所有正文历史。此操作无法恢复。</p>
            )}
          </div>
          {preview.isError && (
            <div>
              <p role="alert" className="error">{preview.error.message}</p>
              <button type="button" className="button button-outline" onClick={() => void preview.refetch()}>重新核对</button>
            </div>
          )}
          {empty.isError && <p role="alert" className="error">{empty.error.message}</p>}
          <div className="entry-actions">
            <button type="button" className="button button-outline" disabled={empty.isPending}
              onClick={() => setConfirming(false)}>取消</button>
            <button type="submit" className="button button-danger" disabled={!canEmpty}>确认永久清空</button>
          </div>
        </WorkspaceDialog>
      )}
    </section>
  );
}
