import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Check, FilePlus2, X } from "lucide-react";
import { RichDocumentPreview } from "./rich-document-preview";
import type { EditingPageDraftCreateResult, EditingPageDraftSummary, EditingPageDraftView, KnowledgeNode } from "./workspace-api";
import { workspaceRequest } from "./workspace-api";

export function EditingPageDraftReview({ token, base, workspaceId, drafts, nodes, onCreated, initialDraftId = null }: {
  token: string; base: string; workspaceId: string; drafts: EditingPageDraftSummary[];
  nodes: KnowledgeNode[]; onCreated: (pageId: string) => void; initialDraftId?: string | null;
}) {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(initialDraftId);
  const [title, setTitle] = useState("");
  const [folderId, setFolderId] = useState("");
  const requestRef = useRef<{ key: string; id: string } | null>(null);
  const sessionId = base.split("/").at(-1);
  const listKey = ["workspaces", workspaceId, "sessions", sessionId, "document-drafts"];
  useEffect(() => {
    if (selectedId && !drafts.some((item) => item.id === selectedId)) setSelectedId(null);
    if (!selectedId && drafts.length) setSelectedId(drafts[0].id);
  }, [selectedId, drafts]);
  const detail = useQuery({
    queryKey: [...listKey, selectedId],
    queryFn: ({ signal }) => workspaceRequest<EditingPageDraftView>(token, base + "/document-drafts/" + selectedId, { signal }),
    enabled: selectedId !== null, retry: false,
  });
  useEffect(() => {
    if (!detail.data || detail.data.summary.id !== selectedId) return;
    setTitle(detail.data.summary.title ?? "");
  }, [detail.data?.summary.id, selectedId]);
  const cancel = useMutation({
    mutationFn: (id: string) => workspaceRequest<EditingPageDraftSummary>(token, base + "/document-drafts/" + id, { method: "DELETE" }),
    onSuccess: async () => {
      setSelectedId(null);
      await queryClient.invalidateQueries({ queryKey: listKey });
    },
  });
  const create = useMutation({
    mutationFn: () => {
      if (!selectedId || !title.trim() || !detail.data) throw new Error("请先预览并填写页面标题。");
      const key = JSON.stringify([selectedId, title.trim(), folderId || null]);
      if (requestRef.current?.key !== key) requestRef.current = { key, id: crypto.randomUUID() };
      return workspaceRequest<EditingPageDraftCreateResult>(token, base + "/document-drafts/" + selectedId + "/create", {
        method: "POST", body: JSON.stringify({
          request_id: requestRef.current.id, title: title.trim(),
          destination_folder_id: folderId || null,
        }),
      });
    },
    onSuccess: async (result) => {
      requestRef.current = null;
      await queryClient.invalidateQueries({ queryKey: listKey });
      await queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "nodes"] });
      onCreated(result.page_id);
    },
  });
  if (!drafts.length) return null;
  const folderNodes = nodes.filter((node) => node.kind === "folder");
  return <section className="editing-page-draft-review" aria-label="待确认的新页面">
    <header><FilePlus2 size={15} aria-hidden="true" /><strong>新页面草稿</strong><span>{drafts.length}</span></header>
    <div className="editing-page-draft-list">
      {drafts.map((draft) => <button key={draft.id} type="button" aria-pressed={selectedId === draft.id}
        onClick={() => { setSelectedId(draft.id); setFolderId(""); create.reset(); cancel.reset(); }}>
        {draft.title ?? "未命名草稿"}
      </button>)}
    </div>
    {selectedId && <>
      {detail.isPending && <p role="status">正在恢复草稿预览…</p>}
      {detail.isError && <p className="error" role="alert">草稿或其来源已不可用，不能预览或创建。</p>}
      {detail.data && detail.data.summary.status === "pending" && <>
        <p className="editing-page-draft-meta">预览 · {detail.data.source_count} 个来源 · 7 天后过期</p>
        <label>页面标题<input aria-label="新页面标题" maxLength={120} value={title}
          onChange={(event) => setTitle(event.target.value)} /></label>
        <label>保存到文件夹<select aria-label="新页面目标文件夹" value={folderId}
          onChange={(event) => setFolderId(event.target.value)}>
          <option value="">Workspace 根目录</option>
          {folderNodes.map((node) => <option key={node.id} value={node.id}>{node.title}</option>)}
        </select></label>
        <div className="editing-page-draft-preview"><RichDocumentPreview label="新页面草稿预览" blocks={detail.data.blocks} /></div>
        {(detail.error || create.error || cancel.error) && <p className="error" role="alert">
          {(detail.error ?? create.error ?? cancel.error)?.message}
        </p>}
        <footer>
          <button type="button" className="button button-quiet" disabled={cancel.isPending || create.isPending}
            onClick={() => {
              if (window.confirm("取消此草稿并清除候选正文？知识库不会新增页面。")) cancel.mutate(selectedId);
            }}><X size={14} />取消草稿</button>
          <button type="button" className="button button-primary" disabled={!title.trim() || create.isPending || cancel.isPending}
            onClick={() => create.mutate()}><Check size={14} />确认创建</button>
        </footer>
      </>}
    </>}
    {create.data && <p role="status">页面已创建。<button type="button" onClick={() => onCreated(create.data!.page_id)}>打开页面</button></p>}
  </section>;
}
