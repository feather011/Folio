import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, X } from "lucide-react";
import { CurationPlanReview } from "./curation-plan-review";
import { CuratorRelationshipMap } from "./curator-relationships";
import { EditingPageDraftReview } from "./editing-page-draft";
import { ProposalReviewPanel } from "./proposal-review";
import { ResearchSave } from "./research-save";
import { CitedMessage } from "./session-evidence";
import { RichMarkdown } from "./rich-markdown";
import type { WorkspaceArtifactRef } from "./workspace-view-state";
import type { CitationIdentity, EditingPageDraftSummary, KnowledgeNode, PageDocument, SessionHistory } from "./workspace-api";
import { workspaceRequest } from "./workspace-api";
import { RichDocumentPreview } from "./rich-document-preview";

type Props = {
  artifact: WorkspaceArtifactRef;
  workspaceId: string;
  token: string;
  nodes: KnowledgeNode[];
  canAcceptProposal: (pageId: string) => boolean;
  onProposalApplied: (pageId: string) => void;
  onPageDraftCreated: (pageId: string) => void;
  onKnowledgeChanged: () => Promise<unknown>;
  onOpenPage: (pageId: string) => void;
  onClose: () => void;
};

const titles: Record<WorkspaceArtifactRef["kind"], string> = {
  "research-report": "研究报告", proposal: "修改提案", "editing-draft": "新页面草稿",
  "curation-plan": "知识整理方案", "relationship-map": "知识关系地图", "page-preview": "资料预览",
};

export function WorkspaceArtifactHost(props: Props) {
  const { artifact, workspaceId, token } = props;
  const isResearch = artifact.kind === "research-report";
  const isDraft = artifact.kind === "editing-draft";
  const isPagePreview = artifact.kind === "page-preview";
  const sessionId = "sessionId" in artifact ? artifact.sessionId : null;
  const detailKey = ["workspaces", workspaceId, "sessions", sessionId, "history"] as const;
  const history = useQuery({
    queryKey: detailKey,
    queryFn: ({ signal }) => workspaceRequest<SessionHistory>(token,
      `/${workspaceId}/sessions/${sessionId}/history`, { signal }),
    enabled: isResearch && Boolean(sessionId), retry: false,
  });
  const drafts = useQuery({
    queryKey: ["workspaces", workspaceId, "sessions", sessionId, "document-drafts"],
    queryFn: ({ signal }) => workspaceRequest<EditingPageDraftSummary[]>(token,
      `/${workspaceId}/sessions/${sessionId}/document-drafts`, { signal }),
    enabled: isDraft && Boolean(sessionId), retry: false,
  });
  const page = useQuery({
    queryKey: ["workspaces", workspaceId, "pages", isPagePreview ? artifact.pageId : null],
    queryFn: ({ signal }) => workspaceRequest<PageDocument>(token,
      `/${workspaceId}/pages/${(artifact as Extract<WorkspaceArtifactRef, { kind: "page-preview" }>).pageId}`, { signal }),
    enabled: isPagePreview, retry: false,
  });
  const report = isResearch ? history.data?.messages.find((message) =>
    message.turn_id === artifact.turnId && message.role === "assistant") : undefined;
  const citationBase = sessionId ? `/${workspaceId}/sessions/${sessionId}` : "";

  return <section className="workspace-artifact-host" aria-label="工作区产物" data-artifact-kind={artifact.kind}>
    <header className="workspace-artifact-header">
      <div><small>工作区产物</small><h1>{titles[artifact.kind]}</h1></div>
      <button type="button" className="icon-button" aria-label="关闭产物" onClick={props.onClose}>
        <X size={17} aria-hidden="true" />
      </button>
    </header>
    <div className="workspace-artifact-content">
      {artifact.kind === "research-report" && <>
        {history.isPending && <p role="status">正在重新读取已保存的研究报告…</p>}
        {history.isError && <div role="status" className="workspace-artifact-unavailable">报告当前不可用或无权访问。<button onClick={() => void history.refetch()}>重试</button></div>}
        {history.data && !report && <p role="status" className="workspace-artifact-unavailable">报告当前不可用或无权访问。</p>}
        {report && report.content !== null && <>
          <article className="workspace-research-report">
            {report.citations.length
              ? <CitedMessage content={report.content} citations={report.citations} token={token} base={citationBase} />
              : <RichMarkdown content={report.content} />}
          </article>
          <ResearchSave base={citationBase} token={token} turnId={report.turn_id} reportText={report.content}
            citations={report.citations as CitationIdentity[]} nodes={props.nodes}
            onComplete={async () => { await history.refetch(); await props.onKnowledgeChanged(); }} />
        </>}
      </>}
      {artifact.kind === "proposal" && sessionId && <ProposalReviewPanel key={artifact.proposalId}
        token={token} base={`/${workspaceId}/sessions/${sessionId}`} workspaceId={workspaceId} sessionId={sessionId}
        initialSelectedId={artifact.proposalId} canAccept={props.canAcceptProposal} onApplied={props.onProposalApplied} />}
      {artifact.kind === "editing-draft" && sessionId && <>
        {drafts.isPending && <p role="status">正在读取新页面草稿…</p>}
        {drafts.isError && <p role="alert" className="error">新页面草稿加载失败。<button onClick={() => void drafts.refetch()}>重试</button></p>}
        {drafts.data && <EditingPageDraftReview key={artifact.draftId} token={token}
          base={`/${workspaceId}/sessions/${sessionId}`} workspaceId={workspaceId}
          drafts={drafts.data} nodes={props.nodes} initialDraftId={artifact.draftId} onCreated={props.onPageDraftCreated} />}
      </>}
      {artifact.kind === "curation-plan" && sessionId && <CurationPlanReview token={token} workspaceId={workspaceId}
        sessionId={sessionId} initialPlanId={artifact.planId} onOpenTarget={props.onOpenPage}
        onApplied={props.onKnowledgeChanged} />}
      {artifact.kind === "relationship-map" && <CuratorRelationshipMap workspaceId={workspaceId} token={token}
        initiallyOpen onOpenPage={props.onOpenPage} />}
      {artifact.kind === "page-preview" && <>
        {page.isPending && <p role="status">正在重新核验资料权限…</p>}
        {page.isError && <p role="status" className="workspace-artifact-unavailable">资料当前不可用或无权访问。</p>}
        {page.data && <>
          <h2 className="workspace-page-preview-title">{page.data.title}</h2>
          <div className="workspace-page-preview-meta">正文版本 {page.data.version}</div>
          <RichDocumentPreview label="资料预览" blocks={page.data.blocks} />
          <button type="button" className="button button-primary" onClick={() => props.onOpenPage(page.data!.id)}>
            在文档区打开
          </button>
        </>}
      </>}
    </div>
    <footer className="workspace-artifact-footer">
      <button type="button" className="button button-quiet" onClick={props.onClose}><ArrowLeft size={14} />返回工作区</button>
    </footer>
  </section>;
}
