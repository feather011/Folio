import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { ProposalReview as ProposalReviewValue, ProposalSummary } from "./workspace-api";
import { workspaceRequest } from "./workspace-api";
import { proposalActions } from "./proposal-review-state";
import { compareProposalDocuments, formatProposalValue } from "./proposal-diff";
import { RichDocumentPreview } from "./rich-document-preview";

const statusText = { pending: "待审核", accepted: "已接受", rejected: "已拒绝" } as const;

export function ProposalArtifactLaunchers({ token, base, workspaceId, sessionId, labelFor, onOpen }: {
  token: string; base: string; workspaceId: string; sessionId: string;
  labelFor: (pageId: string) => string; onOpen: (proposalId: string) => void;
}) {
  const list = useQuery({ queryKey: ["workspaces", workspaceId, "sessions", sessionId, "proposals"], retry: false,
    queryFn: ({ signal }) => workspaceRequest<ProposalSummary[]>(token, `${base}/proposals`, { signal }) });
  if (!list.data?.length) return null;
  return <section className="agent-artifact-launchers" aria-label="会话产物">
    {list.data.map((item) => <button type="button" key={item.id} data-artifact-proposal-id={item.id} onClick={() => onOpen(item.id)}>
      <span>查看提案 · {labelFor(item.target_page_id)}</span>
      <small>{statusText[item.status]}{item.content_cleared_at ? " · 候选已清除" : ""}</small>
    </button>)}
  </section>;
}

export function ProposalReviewPanel({ token, base, workspaceId, sessionId, canAccept, onApplied,
  hideWhenEmpty = false, initialSelectedId = null }: {
  token: string; base: string; workspaceId: string; sessionId: string;
  canAccept: (targetPageId: string) => boolean; onApplied: (pageId: string) => void;
  hideWhenEmpty?: boolean; initialSelectedId?: string | null;
}) {
  const cache = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(initialSelectedId);
  const listKey = ["workspaces", workspaceId, "sessions", sessionId, "proposals"] as const;
  const list = useQuery({ queryKey: listKey, retry: false,
    queryFn: ({ signal }) => workspaceRequest<ProposalSummary[]>(token, `${base}/proposals`, { signal }) });
  const selectedSummary = list.data?.find((item) => item.id === selectedId);
  const detail = useQuery({ queryKey: ["proposal", selectedId], enabled: selectedId !== null && !selectedSummary?.content_cleared_at, retry: false,
    queryFn: ({ signal }) => workspaceRequest<ProposalReviewValue>(token, `${base}/proposals/${selectedId}`, { signal }) });
  const accept = useMutation({ mutationFn: async () => {
    if (!detail.data) throw new Error("请先打开一条提案。");
    if (!canAccept(detail.data.proposal.target_page_id)) throw new Error("请先保存提案目标页面，或在页面中选择“加载最新版本”并确认放弃草稿。");
    return workspaceRequest<ProposalSummary>(token, `${base}/proposals/${detail.data.proposal.id}/accept`, {
      method: "POST", body: JSON.stringify({ expected_status_version: detail.data.proposal.status_version }),
    });
  }, onSuccess: async (updated) => {
    cache.setQueryData<ProposalSummary[]>(listKey, (current) => current?.map((item) => item.id === updated.id ? updated : item));
    if (selectedId) cache.removeQueries({ queryKey: ["proposal", selectedId], exact: true });
    await cache.invalidateQueries({ queryKey: listKey });
    onApplied(updated.target_page_id);
  } });
  const reject = useMutation({ mutationFn: async () => {
    if (!detail.data) throw new Error("请先打开一条提案。");
    return workspaceRequest<ProposalSummary>(token, `${base}/proposals/${detail.data.proposal.id}/reject`, {
      method: "POST", body: JSON.stringify({ expected_status_version: detail.data.proposal.status_version }),
    });
  }, onSuccess: async (updated) => {
    cache.setQueryData<ProposalSummary[]>(listKey, (current) => current?.map((item) => item.id === updated.id ? updated : item));
    if (selectedId) cache.removeQueries({ queryKey: ["proposal", selectedId], exact: true });
    await cache.invalidateQueries({ queryKey: listKey });
  } });
  const error = list.error ?? detail.error ?? accept.error ?? reject.error;
  const targetPageCanAccept = detail.data ? canAccept(detail.data.proposal.target_page_id) : false;
  const actions = detail.data ? proposalActions(detail.data.proposal, true, detail.data.base_is_current, targetPageCanAccept) : null;
  if (hideWhenEmpty && !list.isPending && !list.isError && !list.data?.length) return null;
  return <section className="proposal-review" aria-label="知识修改提案">
    <h4>知识修改提案</h4>
    {list.isPending && <p role="status">正在读取提案…</p>}
    {list.isError && <div><p className="error" role="alert">{list.error.message}</p>
      <button className="button button-outline" onClick={() => void list.refetch()}>重试</button></div>}
    {!list.isPending && !list.isError && !list.data?.length && <p className="muted">此会话没有已保留的修改提案。</p>}
    {!!list.data?.length && <div className="proposal-layout">
      <nav aria-label="提案列表">{list.data.map((item) => <button key={item.id}
        className={`proposal-list-item${selectedId === item.id ? " is-selected" : ""}`}
        onClick={() => setSelectedId(item.id)}>
        <span>{item.target_page_id}</span><small>{statusText[item.status]}{item.content_cleared_at ? " · 内容已清除" : ""}</small>
      </button>)}</nav>
      <div className="proposal-detail">
        {!selectedId && <p className="muted">选择提案查看来源和变更。</p>}
        {selectedSummary?.content_cleared_at && <p role="status">
          {selectedSummary.status === "accepted" ? "提案已应用" : selectedSummary.status === "rejected" ? "提案已拒绝" : "候选内容已清除"}；候选副本已清除。
        </p>}
        {detail.isPending && selectedId && !selectedSummary?.content_cleared_at && <p role="status">正在重新核验来源权限…</p>}
        {detail.isError && !selectedSummary?.content_cleared_at && <p className="error" role="status">{detail.error.message} 候选正文保持隐藏。</p>}
        {detail.data && !detail.isError && !selectedSummary?.content_cleared_at && <>
          {(() => {
            const changes = compareProposalDocuments(detail.data.base_blocks, detail.data.candidate_blocks);
            const labels = { added: "新增", removed: "移除", changed: "修改", moved: "移动" } as const;
            return <section className="proposal-change-list" aria-label="结构化正文差异">
              <h5>正文差异 · {changes.length} 处</h5>
              {!changes.length && <p className="muted">候选正文与基础版本相同。</p>}
              <ol>{changes.map((change, index) => <li key={`${change.path}-${index}`}>
                <strong>{labels[change.kind]} · {change.path}</strong>
                {change.kind !== "added" && <pre>{formatProposalValue(change.before)}</pre>}
                {change.kind !== "removed" && <pre>{formatProposalValue(change.after)}</pre>}
              </li>)}</ol>
            </section>;
          })()}
          <p>目标 Page · Revision {detail.data.proposal.base_revision_id.slice(0, 8)} 起草</p>
          {!detail.data.base_is_current && <p className="error" role="status">目标正文已更新。此提案保留供参考，但不能应用。</p>}
          {detail.data.proposal.status === "pending" && detail.data.base_is_current && !targetPageCanAccept &&
            <p role="status">提案目标页面有尚未处理的草稿或保存操作。请先保存；如确认放弃草稿，请在页面中使用“加载最新版本”。</p>}
          <div className="proposal-diff" aria-label="基础正文与候选正文对照">
            <section><h5>基础正文</h5><RichDocumentPreview label="提案基础正文" blocks={detail.data.base_blocks} /></section>
            <section><h5>候选正文</h5><RichDocumentPreview label="提案候选正文" blocks={detail.data.candidate_blocks} /></section>
          </div>
          {detail.data.rationale && <p>修改理由：{detail.data.rationale}</p>}
          {detail.data.candidate_document_citations.length > 0 && <section className="proposal-document-citations" aria-label="正文引用来源">
            <h5>正文引用</h5>
            {detail.data.candidate_document_citations.map((citation, index) => <article key={citation.citation_id}>
              <strong>[{index + 1}]</strong>
              {citation.sources.map((source) => <div key={source.source_id}>
                {source.source_kind === "external" ? <>
                  <a href={source.source_url ?? undefined} target="_blank" rel="noreferrer">{source.title ?? "外部来源"}</a>
                  {source.excerpt && <blockquote>{source.excerpt}</blockquote>}
                </> : <span>Folio Page · {source.page_id} · Revision {source.revision_id?.slice(0, 8)}</span>}
              </div>)}
            </article>)}
          </section>}
          <p className="muted">接受会通过 Knowledge 保存事务创建新的不可变正文 Revision。</p>
          {detail.data.proposal.status === "pending" && <div className="entry-actions">
            <button className="button button-primary" disabled={accept.isPending || !actions?.canAccept}
              onClick={() => accept.mutate()}>接受整份提案</button>
            <button className="button button-outline" disabled={reject.isPending}
              onClick={() => { if (window.confirm("拒绝并清除这份候选正文？")) reject.mutate(); }}>拒绝提案</button>
          </div>}
          {detail.data.proposal.status === "accepted" && <p role="status">提案已应用；候选副本已清除。</p>}
          {detail.data.proposal.status === "rejected" && <p role="status">提案已拒绝；候选副本已清除。</p>}
        </>}
      </div>
    </div>}
    {error && !list.isError && !detail.isError && <p className="error" role="alert">{error.message}</p>}
  </section>;
}
