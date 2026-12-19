import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FilePlus, FileText, Folder, FolderInput, FolderPlus, LibraryBig, LogOut, MoreHorizontal, PanelLeftOpen, PanelRightOpen, PanelTop, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { CSSProperties, FormEvent, KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { PageEditor } from "./page-editor";
import type { EditableAnchor } from "./editing-anchor";
import type { DraftMemory } from "./local-page-drafts";
import { activeRecentPages, readRecentPages, recentPagesKey, recordRecentPage } from "./knowledge-navigation";
import { MarkdownExport } from "./markdown-export";
import { MarkdownImport } from "./markdown-import";
import { PageBacklinks } from "./page-links";
import { PageBreadcrumbs, RecentPages } from "./page-navigation";
import { QuickLocate } from "./quick-locate";
import { StructureDialog } from "./structure-dialog";
import { WorkspaceAgentPanel } from "./session-panel";
import { ancestorIds, reduceStructure } from "./tree-structure";
import type { StructureAction } from "./tree-structure";
import { backlinksKey, isWorkspaceAccessDenied, pageTargetsKey, WorkspaceRequestError, workspaceRequest, workspaceSearchKey, workspaceTagsKey } from "./workspace-api";
import type { KnowledgeNode, NodeKind, PageDocument, PageTarget, TrashPreview, WorkspaceSummary } from "./workspace-api";
import { PageTags, useWorkspaceTags, WorkspaceTagManager } from "./workspace-tags";
import { WorkspaceTrash } from "./workspace-trash";
import { WorkspaceArtifactHost } from "./workspace-artifact-host";
import type { WorkspaceArtifactRef } from "./workspace-view-state";

type NodeAction =
  | { type: "create"; kind: NodeKind; parent: KnowledgeNode | null }
  | { type: "rename"; node: KnowledgeNode };

type BranchProps = {
  byParent: Map<string | null, KnowledgeNode[]>;
  parentId: string | null;
  expanded: ReadonlySet<string>;
  selectedId: string | null;
  onToggle: (id: string) => void;
  onSelect: (id: string) => void;
};

function TreeBranch({ parentId, ...tree }: BranchProps) {
  const siblings = tree.byParent.get(parentId) ?? [];
  if (siblings.length === 0) return null;
  const titleCounts = new Map<string, number>();
  for (const node of siblings) titleCounts.set(node.title, (titleCounts.get(node.title) ?? 0) + 1);

  return (
    <ul className="knowledge-branch">
      {siblings.map((node) => {
        const hasChildren = tree.byParent.has(node.id);
        const open = tree.expanded.has(node.id);
        const selected = node.id === tree.selectedId;
        const Icon = node.kind === "folder" ? Folder : FileText;
        const duplicate = (titleCounts.get(node.title) ?? 0) > 1;
        return (
          <li key={node.id} data-node-id={node.id}>
            <div className={`knowledge-row${selected ? " is-selected" : ""}`}>
              {hasChildren ? (
                <button className="tree-toggle" type="button" aria-expanded={open}
                  aria-label={`${open ? "折叠" : "展开"} ${node.title}${duplicate ? ` (${node.id.slice(0, 8)})` : ""}`}
                  onClick={() => tree.onToggle(node.id)}>
                  {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                </button>
              ) : <span className="tree-toggle" aria-hidden="true" />}
              <button className="tree-node" type="button" aria-current={selected ? "true" : undefined}
                title={node.title} onClick={() => tree.onSelect(node.id)}>
                <Icon size={16} aria-hidden="true" />
                <span className="tree-node-title">{node.title}</span>
                {duplicate && <small>{node.id.slice(0, 8)}</small>}
              </button>
            </div>
            {open && <TreeBranch {...tree} parentId={node.id} />}
          </li>
        );
      })}
    </ul>
  );
}

export function KnowledgeWorkspace({ workspace, token, signOut, accessLost, draftMemory }: {
  workspace: WorkspaceSummary;
  token: string;
  signOut: () => void;
  accessLost: () => void;
  draftMemory: DraftMemory;
}) {
  const cache = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editableAnchor, setEditableAnchor] = useState<EditableAnchor | null>(null);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set());
  const [action, setAction] = useState<NodeAction | null>(null);
  const [title, setTitle] = useState("");
  const [structure, dispatchStructure] = useReducer(reduceStructure, null);
  const [showTrash, setShowTrash] = useState(false);
  const [agentPanelOpen, setAgentPanelOpen] = useState(true);
  const [workspaceArtifact, setWorkspaceArtifact] = useState<WorkspaceArtifactRef | null>(null);
  const [narrowViewport, setNarrowViewport] = useState(() => window.matchMedia("(max-width: 900px)").matches);
  const [mobileView, setMobileView] = useState<"workspace" | "agent">("workspace");
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [agentPanelWidth, setAgentPanelWidth] = useState(() => {
    const stored = Number(window.localStorage.getItem("folio.agent-panel-width"));
    return Number.isFinite(stored) && stored >= 320 && stored <= 560 ? stored : 420;
  });
  const resizeStart = useRef<{ x: number; width: number } | null>(null);
  const transientDraft = useRef({ current: "", selected: "" });
  const updateTransient = useCallback((current: string, selected: string) => {
    transientDraft.current = { current, selected };
  }, []);
  const recentKey = recentPagesKey(workspace.owner_id, workspace.id);
  const [recentIds, setRecentIds] = useState(() => readRecentPages(recentKey));
  const [navigationError, setNavigationError] = useState("");

  useEffect(() => { window.localStorage.setItem("folio.agent-panel-width", String(agentPanelWidth)); }, [agentPanelWidth]);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 900px)");
    const update = () => { setNarrowViewport(media.matches); if (!media.matches) setNavigationOpen(false); };
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  function resizeAgentPanel(event: ReactPointerEvent<HTMLDivElement>) {
    const start = resizeStart.current;
    if (!start) return;
    const max = Math.min(560, Math.floor(window.innerWidth * 0.46));
    setAgentPanelWidth(Math.max(320, Math.min(max, start.width + start.x - event.clientX)));
  }

  function adjustAgentPanel(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const delta = event.key === "ArrowLeft" ? 24 : -24;
      setAgentPanelWidth((width) => Math.max(320, Math.min(560, width + delta)));
    }
  }
  const navigation = useRef(0);
  const pageWork = useRef({ pageId: null as string | null, dirty: false, busy: false, storageVerified: true });
  const [pageWorkState, setPageWorkState] = useState(pageWork.current);
  const refreshPageAfterProposal = useCallback((pageId: string) => {
    void cache.invalidateQueries({ queryKey: ["workspaces", workspace.id, "pages", pageId] });
    void cache.invalidateQueries({ queryKey: ["workspaces", workspace.id, "nodes"] });
  }, [cache, workspace.id]);
  const route = `/${workspace.id}`;
  const tags = useWorkspaceTags({ workspaceId: workspace.id, token });
  const nodesKey = ["workspaces", workspace.id, "nodes"];
  const nodes = useQuery({
    queryKey: nodesKey,
    queryFn: ({ signal }) => workspaceRequest<KnowledgeNode[]>(token, `${route}/nodes`, { signal }),
    retry: false,
  });
  const byParent = useMemo(() => {
    const branches = new Map<string | null, KnowledgeNode[]>();
    for (const node of nodes.data ?? []) {
      const siblings = branches.get(node.parent_id);
      if (siblings) siblings.push(node);
      else branches.set(node.parent_id, [node]);
    }
    return branches;
  }, [nodes.data]);
  const byId = useMemo(() => new Map((nodes.data ?? []).map((node) => [node.id, node])), [nodes.data]);
  const selected = selectedId ? byId.get(selectedId) : undefined;
  const selectedPageKey = ["workspaces", workspace.id, "pages", selectedId];
  // Keep the mounted editor through a tree refresh so the last draft remains accessible.
  const pageId = selected?.kind === "page" || (!selected && cache.getQueryData<PageDocument>(selectedPageKey))
    ? selectedId : null;
  const reportPageWork = useCallback((dirty: boolean, busy: boolean, storageVerified: boolean) => {
    const work = { pageId, dirty, busy, storageVerified };
    const next = work;
    pageWork.current = work;
    setPageWorkState((current) => current.pageId === pageId && current.dirty === dirty && current.busy === busy && current.storageVerified === storageVerified
      ? current : next);
    if (dirty) setEditableAnchor(null);
  }, [pageId]);
  const canAcceptProposal = useCallback((_targetPageId: string) => {
    // Keep all Knowledge writes blocked while the editor has an unresolved draft, so the user
    // explicitly resolves local work before accepting any Agent-proposed change.
    if (pageWorkState.pageId !== pageId) return false;
    const work = pageWork.current;
    return work.pageId === pageId && !work.busy && !work.dirty && work.storageVerified;
  }, [pageId, pageWorkState.pageId]);
  useEffect(() => { setEditableAnchor(null); }, [pageId]);
  const page = useQuery({
    queryKey: ["workspaces", workspace.id, "pages", pageId],
    queryFn: ({ signal }) => workspaceRequest<PageDocument>(token, `${route}/pages/${pageId}`, { signal }),
    enabled: pageId !== null,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const mustVerifyPage = !!pageId && (!selected || (page.error instanceof WorkspaceRequestError && page.error.status === 404));
  const pageTarget = useQuery({
    queryKey: [...pageTargetsKey(workspace.id), "editing", pageId],
    queryFn: ({ signal }) => workspaceRequest<PageTarget[]>(token, `${route}/link-targets/resolve`, {
      method: "POST", body: JSON.stringify({ ids: [pageId] }), signal,
    }),
    enabled: mustVerifyPage,
    retry: false,
  });
  const scopeDenied = [nodes.error, mustVerifyPage ? pageTarget.error : null].some(
    (error) => isWorkspaceAccessDenied(error) || (error instanceof WorkspaceRequestError && error.status === 404),
  ) || isWorkspaceAccessDenied(page.error);
  useEffect(() => {
    if (scopeDenied) accessLost();
  }, [scopeDenied, accessLost]);
  const targetStatus = pageTarget.data?.[0]?.status;
  const availability = !mustVerifyPage ? "active" : pageTarget.isFetching || pageTarget.isPending ? "checking"
    : !pageTarget.isError && (targetStatus === "trash" || targetStatus === "missing") ? targetStatus : "unverified";
  const openedPageId = selected?.kind === "page" && page.isSuccess && !page.isFetching && !scopeDenied
    && availability === "active" && page.data.id === selected.id ? selected.id : null;
  useEffect(() => {
    if (!openedPageId) return;
    const recent = recordRecentPage([...new Set([...readRecentPages(recentKey), ...recentIds])], openedPageId);
    if (recent.join() === recentIds.join()) return;
    try {
      localStorage.setItem(recentKey, JSON.stringify(recent));
    } catch {
      // The current tab keeps its list if local storage is unavailable.
    }
    setRecentIds(recent);
  }, [openedPageId, recentIds, recentKey]);
  async function recheckPage() {
    await Promise.all([nodes.refetch(), page.refetch(), ...(mustVerifyPage ? [pageTarget.refetch()] : [])]);
  }
  const deletion = structure?.action.type === "delete" ? structure.action : null;
  const deletePreview = useQuery({
    queryKey: ["workspaces", workspace.id, "trash-preview", deletion?.node.id, deletion?.mode],
    queryFn: ({ signal }) => workspaceRequest<TrashPreview>(
      token, `${route}/nodes/${deletion?.node.id}/trash-preview?mode=${deletion?.mode}`, { signal },
    ),
    enabled: deletion !== null,
    retry: false,
    refetchOnWindowFocus: false,
  });
  function refreshPageRelationships() {
    void cache.invalidateQueries({ queryKey: backlinksKey(workspace.id) });
    void cache.invalidateQueries({ queryKey: pageTargetsKey(workspace.id) });
  }

  const mutation = useMutation({
    mutationFn: ({ current, value }: { current: NodeAction; value: string }) => {
      if (current.type === "rename") {
        return workspaceRequest<KnowledgeNode>(token, `${route}/nodes/${current.node.id}`, {
          method: "PATCH", body: JSON.stringify({ title: value }),
        });
      }
      return workspaceRequest<KnowledgeNode>(token, `${route}/nodes`, {
        method: "POST", body: JSON.stringify({ kind: current.kind, title: value, parent_id: current.parent?.id ?? null }),
      });
    },
    onSuccess: async (node, { current }) => {
      const parentId = node.parent_id;
      if (parentId) setExpanded((open) => new Set(open).add(parentId));
      void cache.invalidateQueries({ queryKey: workspaceSearchKey(workspace.id) });
      await Promise.all([
        cache.invalidateQueries({ queryKey: nodesKey }),
        cache.invalidateQueries({ queryKey: ["workspaces", workspace.id, "pages", node.id] }),
      ]);
      refreshPageRelationships();
      if (!(current.type === "rename" && selected?.kind === "folder" && node.id !== selectedId)
          && (node.id === selectedId || (!pageWork.current.dirty && !pageWork.current.busy))) setSelectedId(node.id);
      setAction(null);
    },
  });

  const structureMutation = useMutation({
    mutationFn: async ({ operation, confirmation }: { operation: StructureAction; confirmation?: string }) => {
      const path = `${route}/nodes/${operation.node.id}`;
      if (operation.type === "delete") {
        if (!confirmation) throw new Error("请先核对影响范围。");
        const query = new URLSearchParams({ mode: operation.mode, confirmation });
        await workspaceRequest(token, `${path}?${query}`, { method: "DELETE" });
        return null;
      }
      return workspaceRequest<KnowledgeNode>(token, path, {
        method: "PATCH", body: JSON.stringify({ parent_id: operation.parentId }),
      });
    },
    onSuccess: async (moved, { operation }) => {
      await cache.cancelQueries({ queryKey: nodesKey, exact: true });
      const nodeId = operation.node.id;
      if (moved) {
        setExpanded((open) => new Set([...open, ...ancestorIds(byId, moved.parent_id)]));
        cache.setQueryData<KnowledgeNode[]>(nodesKey, (current) => current?.map((node) => node.id === nodeId ? moved : node));
      } else {
        if (!pageWork.current.dirty || pageWork.current.storageVerified) {
          setSelectedId((current) => current === nodeId ? null : current);
        }
        await cache.invalidateQueries({ queryKey: ["workspaces", workspace.id, "trash"] });
      }
      await cache.invalidateQueries({ queryKey: nodesKey, exact: true });
      void cache.invalidateQueries({ queryKey: workspaceSearchKey(workspace.id) });
      refreshPageRelationships();
      dispatchStructure({ type: "success" });
    },
    onError: (error, { operation }) => {
      dispatchStructure({ type: "failure", message: error.message });
      if (operation.type === "delete" && error instanceof WorkspaceRequestError && error.status === 409) {
        void deletePreview.refetch();
      }
    },
  });

  function startStructure(operation: StructureAction) {
    setAction(null);
    dispatchStructure({ type: "open", action: operation });
  }

  function confirmStructure() {
    if (!structure || structureMutation.isPending) return;
    const operation = structure.action;
    if (operation.type === "move" && operation.parentId === operation.node.parent_id) return;
    if (operation.type === "delete" && pageWork.current.busy) {
      dispatchStructure({ type: "failure", message: "正文操作尚未完成，请稍后再删除。" });
      return;
    }
    if (operation.type === "delete" && (!deletePreview.data || deletePreview.isFetching || deletePreview.isError)) return;
    structureMutation.mutate({ operation, confirmation: deletePreview.data?.confirmation });
  }

  function toggle(id: string) {
    setExpanded((open) => {
      const next = new Set(open);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function startAction(next: NodeAction) {
    navigation.current++;
    mutation.reset();
    setShowTrash(false);
    setTitle(next.type === "rename" ? next.node.title : "");
    setAction(next);
  }

  function select(id: string | null) {
    if (mutation.isPending) return false;
    navigation.current++;
    if (id !== selectedId && !canLeavePage()) return false;
    setAction(null);
    setNavigationError("");
    setShowTrash(false);
    setSelectedId(id);
    setNavigationOpen(false);
    setMobileView("workspace");
    return true;
  }

  function openArtifact(artifact: WorkspaceArtifactRef) {
    setWorkspaceArtifact(artifact);
    if (narrowViewport) setMobileView("workspace");
  }

  async function navigateToNode(id: string, kind?: NodeKind, stillRequested = () => true) {
    const intent = ++navigation.current;
    const refreshed = await nodes.refetch({ throwOnError: true });
    if (navigation.current !== intent || !stillRequested()) return false;
    const index = new Map((refreshed.data ?? []).map((node) => [node.id, node]));
    const target = index.get(id);
    if (!target || (kind && target.kind !== kind)) {
      void cache.invalidateQueries({ queryKey: workspaceSearchKey(workspace.id) });
      refreshPageRelationships();
      throw new Error(kind === "page" ? "该页面已不可用。" : "该节点已不可用。");
    }
    if (!select(id)) return false;
    setExpanded((open) => new Set([...open, ...ancestorIds(index, target.parent_id),
      ...(target.kind === "folder" ? [id] : [])]));
    return true;
  }

  async function openPageById(id: string) {
    await navigateToNode(id, "page");
  }

  async function openPageFromArtifact(id: string) {
    if (await navigateToNode(id, "page")) setWorkspaceArtifact(null);
  }

  async function openPageDraftCreated(id: string) {
    await cache.invalidateQueries({ queryKey: nodesKey });
    try {
      await openPageById(id);
    } catch (error) {
      setNavigationError(error instanceof Error ? error.message : "页面已创建，但当前无法打开。");
    }
  }

  function navigateFromPath(id: string | null, kind?: NodeKind) {
    setNavigationError("");
    if (id === null) {
      select(null);
      return;
    }
    const opened = navigateToNode(id, kind);
    const intent = navigation.current;
    void opened.catch((error: unknown) => {
      if (navigation.current === intent) setNavigationError(error instanceof Error ? error.message : "无法打开此位置。");
    });
  }

  function canLeavePage() {
    if (pageWork.current.busy) return false;
    return !pageWork.current.dirty || window.confirm("当前页面有未保存的正文。确认离开吗？");
  }

  function openTrash() {
    if (mutation.isPending || !canLeavePage()) return;
    navigation.current++;
    setAction(null);
    setSelectedId(null);
    setShowTrash(true);
    setNavigationOpen(false);
    setMobileView("workspace");
  }

  function selectRestored(node: KnowledgeNode) {
    navigation.current++;
    const refreshed = cache.getQueryData<KnowledgeNode[]>(nodesKey) ?? [];
    const index = new Map(refreshed.map((item) => [item.id, item]));
    setExpanded((open) => new Set([...open, node.id, ...ancestorIds(index, node.parent_id)]));
    setShowTrash(false);
    setSelectedId(node.id);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (action && title.trim() && !mutation.isPending) mutation.mutate({ current: action, value: title.trim() });
  }

  const actionTitle = action?.type === "rename" ? "重命名" : `新建${action?.parent ? "子" : ""}${action?.kind === "folder" ? "文件夹" : "页面"}`;
  const links = { workspaceId: workspace.id, token, byId, openPage: openPageById };

  if (scopeDenied) return <p role="status">正在重新验证工作空间访问…</p>;

  return (
    <div className={`workspace workspace-home tree-workspace${agentPanelOpen ? " has-agent-panel" : " agent-panel-collapsed"}${narrowViewport ? " narrow-viewport" : ""}${narrowViewport && mobileView === "agent" ? " mobile-view-agent" : " mobile-view-workspace"}${navigationOpen ? " navigation-drawer-open" : ""}`}
      style={{ "--agent-panel-width": `${agentPanelWidth}px` } as CSSProperties}>
      {narrowViewport && navigationOpen && <button className="workspace-navigation-scrim" type="button"
        aria-label="关闭导航" onClick={() => setNavigationOpen(false)} />}
      <aside className="sidebar" aria-label="知识库导航">
        <div className="brand"><span className="brand-mark"><LibraryBig size={19} aria-hidden="true" /></span>Folio</div>
        <div className="workspace-label workspace-name" aria-label={`当前工作空间：${workspace.name}`}>
          <PanelTop size={15} aria-hidden="true" /><span>{workspace.name}</span>
        </div>
        <QuickLocate byId={byId} root={workspace.name} workspaceId={workspace.id} token={token} tags={tags.data ?? []}
          loading={nodes.isFetching} error={nodes.isError ? nodes.error.message : undefined} refresh={() => void nodes.refetch()}
          navigate={(id, stillOpen) => navigateToNode(id, undefined, stillOpen)} />
        <div className="tree-actions">
          <button className="sidebar-action" title="新建文件夹" aria-label="新建文件夹" disabled={mutation.isPending} onClick={() => startAction({ type: "create", kind: "folder", parent: null })}><FolderPlus size={16} aria-hidden="true" /><span>文件夹</span></button>
          <button className="sidebar-action" title="新建页面" aria-label="新建页面" disabled={mutation.isPending} onClick={() => startAction({ type: "create", kind: "page", parent: null })}><FilePlus size={16} aria-hidden="true" /><span>页面</span></button>
          <button className="sidebar-action" title="回收站" aria-label="回收站" disabled={mutation.isPending} aria-pressed={showTrash}
            onClick={openTrash}><Trash2 size={16} aria-hidden="true" /><span>回收站</span></button>
        </div>
        <WorkspaceTagManager workspaceId={workspace.id} token={token} tags={tags} />
        <RecentPages byId={byId} pages={activeRecentPages(recentIds, byId)} root={workspace.name}
          navigate={(id) => navigateFromPath(id, "page")} />
        <nav aria-label="知识库" className="knowledge-tree">
          <h2>知识库</h2>
          {nodes.isPending && <p role="status">正在加载知识树…</p>}
          {nodes.isError && (
            <div>
              <p className="error" role="alert">{nodes.error.message}</p>
              <button className="button button-outline" onClick={() => void nodes.refetch()}>重试</button>
            </div>
          )}
          <TreeBranch byParent={byParent} parentId={null} expanded={expanded} selectedId={selectedId} onToggle={toggle} onSelect={select} />
        </nav>
      </aside>
      <main className="main workspace-main">
        <div className="editor-toolbar workspace-home-toolbar knowledge-toolbar">
          {narrowViewport && <button className="workspace-mobile-nav-toggle" type="button" aria-expanded={navigationOpen}
            aria-label={navigationOpen ? "关闭导航" : "打开导航"} onClick={() => setNavigationOpen((open) => !open)}>
            <PanelLeftOpen size={17} aria-hidden="true" /><span>导航</span>
          </button>}
          <div className="document-location">{workspaceArtifact ? "工作区产物" : selected?.kind === "page" ? null : selected?.kind === "folder" ? "文件夹" : showTrash ? "回收站" : "个人知识库"}</div>
          <div className="workspace-toolbar-actions">
            {narrowViewport && <button className="workspace-mobile-agent-toggle" type="button"
              onClick={() => setMobileView("agent")}>Agent</button>}
            {!agentPanelOpen && <button className="icon-button agent-panel-toggle" type="button" aria-expanded={false}
              aria-controls="workspace-agent-panel" aria-label="打开 Agent" title="打开 Agent" onClick={() => setAgentPanelOpen(true)}>
              <PanelRightOpen size={17} aria-hidden="true" />
            </button>}
            <details className="workspace-more-menu" onClick={(event) => {
              if ((event.target as HTMLElement).closest('[role="menuitem"]')) event.currentTarget.open = false;
            }}>
              <summary className="icon-button" aria-label="更多工作区操作" title="更多操作"><MoreHorizontal size={18} aria-hidden="true" /></summary>
              <div className="workspace-more-menu-content" role="menu">
                <div className="workspace-menu-heading">工作区</div>
                <MarkdownExport workspaceId={workspace.id} token={token} />
                <MarkdownImport workspaceId={workspace.id} token={token} nodes={byId} onApplied={async () => {
                  refreshPageRelationships();
                  await Promise.all([nodesKey, workspaceSearchKey(workspace.id), workspaceTagsKey(workspace.id)].map(
                    (queryKey) => cache.invalidateQueries({ queryKey }),
                  ));
                }} />
                {selected && !workspaceArtifact && <>
                  <div className="workspace-menu-heading">当前节点</div>
                  <button role="menuitem" onClick={() => startAction({ type: "rename", node: selected })}>重命名</button>
                  {selected.kind === "folder" && <button role="menuitem" onClick={() => startAction({ type: "create", kind: "folder", parent: selected })}>新建子文件夹</button>}
                  <button role="menuitem" onClick={() => startAction({ type: "create", kind: "page", parent: selected })}>新建子页面</button>
                  <button role="menuitem" onClick={() => startStructure({ type: "move", node: selected, parentId: selected.parent_id })}><FolderInput size={15} />移动</button>
                  <button role="menuitem" onClick={() => startStructure({ type: "delete", node: selected, mode: "keep-children" })}><Trash2 size={15} />移入回收站</button>
                </>}
                <div className="workspace-menu-heading">账户</div>
                <button role="menuitem" disabled={mutation.isPending} onClick={() => { if (canLeavePage()) signOut(); }}><LogOut size={15} />退出工作空间</button>
              </div>
            </details>
          </div>
        </div>
        <div className="workspace-document-view" hidden={workspaceArtifact !== null}>
        <article className="document">
          {navigationError && <p className="error" role="alert">{navigationError}</p>}
          {selected?.kind === "page" && !showTrash && availability === "active" &&
            <PageBreadcrumbs byId={byId} page={selected} root={workspace.name} navigate={navigateFromPath} />}
          <div className="document-heading-row">
            <h1>{showTrash ? "回收站" : selected?.title ?? workspace.name}</h1>
            {page.data && availability === "active" && !showTrash && <details className="page-options">
              <summary className="icon-button" aria-label="页面选项" title="页面选项"><MoreHorizontal size={18} aria-hidden="true" /></summary>
              <div className="page-options-popover">
                <section className="page-options-section"><PageTags key={`tags/${page.data.id}`} pageId={page.data.id} workspaceId={workspace.id} token={token} tags={tags} /></section>
                <section className="page-options-section"><h2>导出</h2><MarkdownExport key={`export/${page.data.id}`} workspaceId={workspace.id} token={token} pageId={page.data.id} /></section>
                <details className="page-options-section page-backlinks"><summary>反向链接</summary>
                  <PageBacklinks key={`backlinks/${page.data.id}`} pageId={page.data.id} scope={links} />
                </details>
              </div>
            </details>}
          </div>
          {showTrash && <WorkspaceTrash workspaceId={workspace.id} token={token}
            close={() => setShowTrash(false)} selectRestored={selectRestored} onTreeChange={refreshPageRelationships} />}
          {action && (
            <form className="node-form" onSubmit={submit} aria-label={actionTitle}>
              <h2>{actionTitle}</h2>
              {action.type === "create" && action.parent && <p>父节点 {action.parent.title}</p>}
              <label htmlFor="node-title">名称</label>
              <input id="node-title" autoFocus required maxLength={120} value={title} disabled={mutation.isPending}
                onChange={(event) => setTitle(event.target.value)} />
              {mutation.error && <p className="error" role="alert">{mutation.error.message}</p>}
              <div className="entry-actions">
                <button className="button button-primary" disabled={!title.trim() || mutation.isPending}>{action.type === "rename" ? "保存名称" : "创建"}</button>
                <button className="button button-outline" type="button" disabled={mutation.isPending} onClick={() => setAction(null)}>取消</button>
              </div>
            </form>
          )}
          {pageId && (
            <>
              {page.isPending && <p role="status">正在打开页面…</p>}
              {page.isError && (availability === "active" || !page.data) && (
                <div className="history-feedback">
                  <p className="error" role="alert">{page.error.message}</p>
                  <button className="button button-outline" disabled={page.isFetching} onClick={() => void recheckPage()}>重试打开页面</button>
                </div>
              )}
              {page.data && (
                <>
                  <PageEditor key={page.data.id} page={page.data} ownerId={workspace.owner_id} links={links}
                    onWorkState={reportPageWork} onTransientChange={updateTransient} onEditableAnchorChange={setEditableAnchor}
                    draftMemory={draftMemory} availability={availability}
                    recheckPage={recheckPage} accessLost={accessLost} />
                </>
              )}
            </>
          )}
          {!showTrash && !selected && !pageId && nodes.data && <section className="empty-document">
            <span className="empty-document-mark"><LibraryBig size={21} aria-hidden="true" /></span>
            <h2>{nodes.data.length === 0 ? "从一页开始，慢慢建成你的知识库" : "选择一篇文档继续阅读"}</h2>
            <p>{nodes.data.length === 0 ? "记录想法、整理资料，Folio 会为你保留清晰的脉络。" : "从左侧目录打开文档，或使用搜索快速定位。"}</p>
            {nodes.data.length === 0 && <div className="empty-document-actions">
              <button className="button button-primary" onClick={() => startAction({ type: "create", kind: "page", parent: null })}><FilePlus size={16} />新建页面</button>
            </div>}
            <small>提示：按 <kbd>Ctrl K</kbd> 搜索标题与正文</small>
          </section>}
          {selected?.kind === "folder" && !showTrash && <section className="folder-contents" aria-label="文件夹内容">
            <div className="folder-contents-header"><span>文件夹内容</span><div>
              <button type="button" onClick={() => startAction({ type: "create", kind: "folder", parent: selected })}><FolderPlus size={15} />新建文件夹</button>
              <button type="button" onClick={() => startAction({ type: "create", kind: "page", parent: selected })}><FilePlus size={15} />新建页面</button>
            </div></div>
            {(byParent.get(selected.id) ?? []).length === 0 ? <p className="folder-contents-empty">此文件夹为空。</p> :
              <ul>{(byParent.get(selected.id) ?? []).map((node) => <li key={node.id}>
                <button type="button" className="folder-item-open" onClick={() => select(node.id)}>
                  {node.kind === "folder" ? <Folder size={16} /> : <FileText size={16} />}<span>{node.title}</span>
                </button>
                <details className="folder-item-menu"><summary aria-label={`${node.title}的操作`}><MoreHorizontal size={17} /></summary>
                  <div role="menu"><button role="menuitem" onClick={() => startAction({ type: "rename", node })}>重命名</button>
                    <button role="menuitem" onClick={() => startStructure({ type: "move", node, parentId: node.parent_id })}>移动</button>
                    <button role="menuitem" onClick={() => startStructure({ type: "delete", node, mode: "keep-children" })}>移入回收站</button></div>
                </details>
              </li>)}</ul>}
          </section>}
        </article>
        </div>
        {workspaceArtifact && <WorkspaceArtifactHost key={`${workspaceArtifact.kind}-${"sessionId" in workspaceArtifact ? workspaceArtifact.sessionId : ""}-${"turnId" in workspaceArtifact ? workspaceArtifact.turnId : ""}-${"proposalId" in workspaceArtifact ? workspaceArtifact.proposalId : ""}-${"draftId" in workspaceArtifact ? workspaceArtifact.draftId : ""}-${"planId" in workspaceArtifact ? workspaceArtifact.planId : ""}-${"pageId" in workspaceArtifact ? workspaceArtifact.pageId : ""}`}
          artifact={workspaceArtifact} workspaceId={workspace.id} token={token} nodes={nodes.data ?? []}
          canAcceptProposal={canAcceptProposal} onProposalApplied={refreshPageAfterProposal}
          onPageDraftCreated={openPageDraftCreated} onKnowledgeChanged={() => cache.invalidateQueries({ queryKey: nodesKey })}
          onOpenPage={(id) => { void openPageFromArtifact(id); }} onClose={() => setWorkspaceArtifact(null)} />}
      </main>
      {agentPanelOpen && <div className="agent-resize-handle" role="separator" aria-label="调整 Agent 面板宽度"
        aria-orientation="vertical" aria-valuemin={320} aria-valuemax={560} aria-valuenow={agentPanelWidth} tabIndex={0}
        onPointerDown={(event) => { resizeStart.current = { x: event.clientX, width: agentPanelWidth }; event.currentTarget.setPointerCapture(event.pointerId); }}
        onPointerMove={resizeAgentPanel} onPointerUp={() => { resizeStart.current = null; }} onPointerCancel={() => { resizeStart.current = null; }}
        onKeyDown={adjustAgentPanel} />}
      <aside id="workspace-agent-panel" className="agent-panel-slot" aria-label="Agent 工作区面板"
        hidden={!agentPanelOpen || narrowViewport && mobileView !== "agent"}>
        <WorkspaceAgentPanel workspaceId={workspace.id} token={token} nodes={nodes.data ?? []}
          onOpenArtifact={openArtifact}
          editableTargetPageId={pageId}
          editableAnchor={editableAnchor}
          editingBlocked={Boolean(pageId) && (pageWorkState.pageId !== pageId || pageWorkState.dirty || pageWorkState.busy || !pageWorkState.storageVerified)}
          collapseLabel={narrowViewport ? "返回知识库" : "收起 Agent 面板"}
          onCollapse={() => narrowViewport ? setMobileView("workspace") : setAgentPanelOpen(false)} />
      </aside>
      {structure && (
        <StructureDialog action={structure.action} byId={byId} pending={structureMutation.isPending} error={structure.error}
          preview={deletePreview.data} previewPending={deletePreview.isFetching} previewError={deletePreview.error?.message}
          hasChildren={byParent.has(structure.action.node.id) || !!deletePreview.data?.promoted_count || (deletePreview.data?.node_count ?? 0) > 1}
          dirty={!!deletion && pageWork.current.dirty}
          choose={(parentId) => dispatchStructure({ type: "target", parentId })}
          chooseMode={(mode) => dispatchStructure({ type: "mode", mode })}
          retryPreview={() => void deletePreview.refetch()}
          cancel={() => dispatchStructure({ type: "cancel" })} confirm={confirmStructure} />
      )}
    </div>
  );
}
