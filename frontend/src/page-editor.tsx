import { useCreateBlockNote } from "@blocknote/react";
import { BlockNoteView } from "@blocknote/shadcn";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Eye, History as HistoryIcon, Link2, Pencil, Save } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { discardLegacyDraft, legacyDraftIsPending, readLocalDrafts, removeUnchangedDraft, writeLocalDraft } from "./local-page-drafts";
import type { DraftMemory, LocalPageDraft } from "./local-page-drafts";
import { hasUnsavedChanges, openDraft, reducePageDraft } from "./page-draft";
import { captureEditableAnchor } from "./editing-anchor";
import type { EditableAnchor } from "./editing-anchor";
import { inspectRichContentCompatibility } from "./rich-content-contract";
import { restoreFeedback, revisionRestorePrompt } from "./page-history-state";
import { PageHistory } from "./page-history";
import { richContentExtensions } from "./editor-schema";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import { PAGE_LINK_TYPE } from "./page-link-state";
import type { PageLinkScope } from "./page-link-state";
import { PageLinkDocument, PageLinkPicker } from "./page-links";
import { RichDocumentPreview } from "./rich-document-preview";
import type { DocumentCitationResolution, KnowledgeNode, PageDocument } from "./workspace-api";
import { backlinksKey, isWorkspaceAccessDenied, pageHistoryKey, pageTargetsKey, WorkspaceRequestError, workspaceRequest, workspaceSearchKey } from "./workspace-api";

type LatestAction = { type: "recover"; record: LocalPageDraft } | { type: "discard" } | { type: "rebase" };

type PageEditorProps = {
  page: PageDocument;
  ownerId: string;
  links: PageLinkScope;
  onWorkState: (dirty: boolean, busy: boolean, storageVerified: boolean) => void;
  onTransientChange: (current: string, selected: string) => void;
  onEditableAnchorChange: (anchor: EditableAnchor | null) => void;
  draftMemory: DraftMemory;
  availability: "active" | "checking" | "trash" | "missing" | "unverified";
  recheckPage: () => Promise<void>;
  accessLost: () => void;
};

export function PageEditor(props: PageEditorProps) {
  const compatibility = inspectRichContentCompatibility(props.page.blocks);
  if (compatibility.unknownBlockTypes.length || compatibility.unknownInlineTypes.length) {
    return <section className="rich-content-compatibility-warning" role="alert">
      <h2>此页面包含当前版本尚未支持的旧内容</h2>
      <p>为了避免保存时丢失内容，页面已切换为只读数据视图。更新兼容扩展后即可继续编辑。</p>
      <pre>{JSON.stringify(props.page.blocks, null, 2)}</pre>
    </section>;
  }
  return <PageEditorSupported {...props} />;
}

function PageEditorSupported({ page, ownerId, links, onWorkState, onTransientChange, onEditableAnchorChange,
  draftMemory, availability, recheckPage, accessLost }: PageEditorProps) {
  const { token, workspaceId } = links;
  const cache = useQueryClient();
  const key = ["workspaces", workspaceId, "pages", page.id];
  const path = `/${workspaceId}/pages/${page.id}`;
  const scope = { ownerId, workspaceId, pageId: page.id };
  const [writerId] = useState(() => crypto.randomUUID());
  const [recoveries, setRecoveries] = useState<LocalPageDraft[]>([]);
  const [recoveryError, setRecoveryError] = useState("");
  const [seed, setSeed] = useState(page);
  const [draft, setDraft] = useState(() => openDraft(page.version));
  const currentDraft = useRef(draft);
  const transientFrame = useRef<number | null>(null);
  const storageWrite = useRef(0);
  const recoveryRead = useRef(0);
  const [storageError, setStorageError] = useState(false);
  const [storagePending, setStoragePending] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [restoreNeedsRefresh, setRestoreNeedsRefresh] = useState(false);
  const [refreshingRestoreBase, setRefreshingRestoreBase] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [copyMessage, setCopyMessage] = useState("");
  const [citationPreview, setCitationPreview] = useState<{ loading: boolean; value?: DocumentCitationResolution } | null>(null);
  const dirty = hasUnsavedChanges(draft);
  const editor = useCreateBlockNote({
    schema: workspaceNoteSchema,
    extensions: richContentExtensions,
    initialContent: seed.blocks,
    domAttributes: { editor: { "aria-label": "页面正文" } },
  }, [seed]);
  const openCitation = useCallback((citationId: string) => {
    setCitationPreview({ loading: true });
    void workspaceRequest<DocumentCitationResolution>(token,
      `/${workspaceId}/pages/${page.id}/revisions/${page.version}/citations/${citationId}`)
      .then((value) => setCitationPreview({ loading: false, value }))
      .catch(() => setCitationPreview({
        loading: false,
        value: { status: "unavailable", citation_id: citationId, sources: [] },
      }));
  }, [token, workspaceId, page.id, page.version]);

  const queueTransientUpdate = useCallback(() => {
    if (transientFrame.current !== null) cancelAnimationFrame(transientFrame.current);
    // BlockNote 的 Markdown 转换会通过自定义 toExternalHTML 渲染 React 节点。
    // 在编辑器挂载 effect 或 ProseMirror 回调内同步执行会嵌套 React flushSync。
    // 合并到下一帧读取最新文档，既避开生命周期调用栈，也避免快速输入时发出过期内容。
    transientFrame.current = requestAnimationFrame(() => {
      transientFrame.current = null;
      onTransientChange(editor.blocksToMarkdownLossy(), editor.getSelectedText());
    });
  }, [editor, onTransientChange]);

  useEffect(() => {
    let capture = 0;
    const update = () => {
      const sequence = ++capture;
      queueTransientUpdate();
      if (hasUnsavedChanges(currentDraft.current)) {
        onEditableAnchorChange(null);
        return;
      }
      // 阅读态的默认插入点来自 BlockNote 初始化，不能代表用户选择了续写。
      void captureEditableAnchor(editor, page.id, page.version).catch(() => null).then(anchor => {
        if (capture !== sequence || hasUnsavedChanges(currentDraft.current)) return;
        onEditableAnchorChange(!isEditing && anchor?.kind === "cursor" ? null : anchor);
      });
    };
    update();
    const unsubscribe = editor.onSelectionChange(update);
    return () => {
      capture++;
      unsubscribe();
      if (transientFrame.current !== null) cancelAnimationFrame(transientFrame.current);
      transientFrame.current = null;
      onTransientChange("", "");
      onEditableAnchorChange(null);
    };
  }, [editor, onTransientChange, onEditableAnchorChange, queueTransientUpdate, page.id, page.version, isEditing]);

  const dispatch = useCallback((action: Parameters<typeof reducePageDraft>[1]) => {
    const next = reducePageDraft(currentDraft.current, action);
    currentDraft.current = next;
    setDraft(next);
    return next;
  }, []);

  const refreshRecoveries = useCallback(async () => {
    const intent = ++recoveryRead.current;
    const drafts = await readLocalDrafts({ ownerId, workspaceId, pageId: page.id }, draftMemory);
    if (intent === recoveryRead.current) setRecoveries(drafts.filter(({ id }) => id !== writerId));
  }, [ownerId, workspaceId, page.id, draftMemory, writerId]);

  useEffect(() => {
    if (availability !== "active") return;
    void refreshRecoveries();
    return () => { recoveryRead.current++; };
  }, [availability, refreshRecoveries]);

  async function persist(next: typeof draft, blocks: WorkspaceBlocks) {
    const intent = ++storageWrite.current;
    const pending = writeLocalDraft(scope, writerId, hasUnsavedChanges(next) ? { baseVersion: next.baseVersion, blocks } : null,
      draftMemory);
    setStoragePending(true);
    const stored = await pending;
    if (intent === storageWrite.current) {
      setStoragePending(false);
      setStorageError(!stored);
    }
    return stored;
  }

  async function cachePage(document: PageDocument) {
    await cache.cancelQueries({ queryKey: key, exact: true });
    cache.setQueryData(key, document);
  }

  function invalidateSavedContent() {
    void cache.invalidateQueries({ queryKey: workspaceSearchKey(workspaceId) });
    void cache.invalidateQueries({ queryKey: pageHistoryKey(workspaceId, page.id) });
    void cache.invalidateQueries({ queryKey: backlinksKey(workspaceId) });
  }

  function handleAvailabilityError(error: Error) {
    if (isWorkspaceAccessDenied(error)) {
      accessLost();
    } else if (error instanceof WorkspaceRequestError && error.status === 404) {
      void cache.invalidateQueries({ queryKey: ["workspaces", workspaceId, "nodes"], exact: true });
      void cache.invalidateQueries({ queryKey: key, exact: true });
      void cache.invalidateQueries({ queryKey: pageTargetsKey(workspaceId) });
    }
  }

  const save = useMutation({
    mutationFn: ({ blocks, version }: { blocks: WorkspaceBlocks; version: number; changeCount: number }) => (
      workspaceRequest<PageDocument>(token, path, { method: "PUT", body: JSON.stringify({ blocks, version }) })
    ),
    onSuccess: async (saved, submitted) => {
      await cachePage(saved);
      const next = dispatch({ type: "saved", version: saved.version, changeCount: submitted.changeCount });
      await persist(next, editor.document);
      invalidateSavedContent();
    },
    onError: (error) => {
      if (error instanceof WorkspaceRequestError && error.status === 409) dispatch({ type: "conflict" });
      handleAvailabilityError(error);
    },
  });
  const loadLatest = useMutation({
    mutationFn: async (action: LatestAction) => {
      const latest = await workspaceRequest<PageDocument>(token, path);
      if (action.type === "recover") {
        const drafts = await readLocalDrafts(scope, draftMemory);
        if (!drafts.some(({ id, stamp }) => id === action.record.id && stamp === action.record.stamp)) {
          await refreshRecoveries();
          throw new Error("这份本机草稿已变化，请重新选择。");
        }
      }
      return latest;
    },
    onSuccess: async (latest, action) => {
      await cachePage(latest);
      if (action.type === "recover") {
        const { record } = action;
        setSeed({ ...latest, blocks: record.blocks });
        const next = dispatch({ type: "recover", version: record.baseVersion, latest: latest.version });
        if (await persist(next, record.blocks) && !legacyDraftIsPending(scope, record)) {
          if (!await removeUnchangedDraft(scope, record, draftMemory)) {
            setRecoveryError("内容已恢复。原草稿记录暂时无法清理。");
          }
        }
        await refreshRecoveries();
      } else if (action.type === "rebase") {
        await persist(dispatch({ type: "rebase", version: latest.version }), editor.document);
      } else {
        setSeed(latest);
        await persist(dispatch({ type: "load", version: latest.version }), latest.blocks);
      }
      save.reset();
      setCopyMessage("");
    },
    onError: handleAvailabilityError,
  });
  async function refreshRestoreBase() {
    setRefreshingRestoreBase(true);
    try {
      const latest = await workspaceRequest<PageDocument>(token, path);
      await cachePage(latest);
      setRestoreNeedsRefresh(false);
    } catch (error) {
      if (error instanceof Error) handleAvailabilityError(error);
    } finally {
      setRefreshingRestoreBase(false);
    }
  }

  const restore = useMutation({
    mutationFn: ({ revision, version }: { revision: number; version: number }) => workspaceRequest<PageDocument>(
      token, `${path}/revisions/${revision}/restore`, { method: "POST", body: JSON.stringify({ version }) },
    ),
    onSuccess: async (restored) => {
      await cachePage(restored);
      setSeed(restored);
      await persist(dispatch({ type: "load", version: restored.version }), restored.blocks);
      save.reset();
      setCopyMessage("");
      invalidateSavedContent();
    },
    onError: async (error) => {
      handleAvailabilityError(error);
      if (error instanceof WorkspaceRequestError && error.status === 409) {
        if (hasUnsavedChanges(currentDraft.current)) dispatch({ type: "conflict" });
        setRestoreNeedsRefresh(true);
        void cache.invalidateQueries({ queryKey: pageHistoryKey(workspaceId, page.id) });
        await refreshRestoreBase();
      }
    },
  });
  const busy = save.isPending || loadLatest.isPending || restore.isPending || refreshingRestoreBase;

  useEffect(() => {
    onWorkState(dirty, busy, !storageError && !storagePending);
    return () => onWorkState(false, false, true);
  }, [busy, dirty, onWorkState, storageError, storagePending]);

  useEffect(() => {
    if (busy || page.version <= draft.baseVersion) return;
    if (dirty) {
      if (!draft.conflict) dispatch({ type: "conflict" });
      return;
    }
    setSeed(page);
    dispatch({ type: "load", version: page.version });
  }, [busy, dirty, dispatch, draft.baseVersion, draft.conflict, page]);

  useEffect(() => {
    if (!dirty) return;
    function confirmLeaving(event: BeforeUnloadEvent) {
      event.preventDefault();
    }
    window.addEventListener("beforeunload", confirmLeaving);
    return () => window.removeEventListener("beforeunload", confirmLeaving);
  }, [dirty]);

  function saveBody() {
    const current = currentDraft.current;
    save.mutate({ blocks: editor.document, version: current.baseVersion, changeCount: current.changeCount });
  }

  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(JSON.stringify(editor.document, null, 2));
      setCopyMessage("草稿 JSON 已复制。");
    } catch {
      setCopyMessage("无法访问剪贴板。你可以在编辑器里选中并复制正文。");
    }
  }

  function replaceDraft() {
    if (window.confirm("加载最新版本会丢弃编辑器中的未保存草稿。继续吗？")) loadLatest.mutate({ type: "discard" });
  }

  function recoverDraft(record: LocalPageDraft) {
    if (dirty && !window.confirm("恢复这份草稿会替换编辑器中未保存的内容。继续吗？")) return;
    setRecoveryError("");
    loadLatest.mutate({ type: "recover", record });
  }

  async function discardRecovery(record: LocalPageDraft) {
    if (!window.confirm("丢弃这份本机草稿？")) return;
    const removed = await removeUnchangedDraft(scope, record, draftMemory);
    const pendingLegacy = legacyDraftIsPending(scope, record);
    const legacyRemoved = !pendingLegacy || discardLegacyDraft(scope, record);
    setRecoveryError(legacyRemoved && (removed || pendingLegacy) ? "" : "暂时无法清理这份本机草稿。");
    await refreshRecoveries();
  }

  function restoreRevision(revision: number) {
    if (restoreNeedsRefresh || busy) return;
    if (window.confirm(revisionRestorePrompt(revision, hasUnsavedChanges(currentDraft.current)))) {
      restore.mutate({ revision, version: page.version });
    }
  }

  function insertPageLink(target: KnowledgeNode) {
    editor.insertInlineContent([
      { type: PAGE_LINK_TYPE, props: { pageId: target.id, titleSnapshot: target.title } }, " ",
    ], { updateSelection: true });
    setPickerOpen(false);
  }

  const knownUnavailable = availability === "trash" || availability === "missing";
  const active = availability === "active";
  return (
    <section className="page-editor" aria-label="正文" data-edit-mode={isEditing ? "edit" : "read"}>
      {!active && <div className="page-recovery" aria-label="页面可用状态">
        <p role="status">{{
          checking: "正在检查页面状态…",
          trash: "页面已移入回收站。",
          missing: "该页面已不存在。",
          unverified: "暂时无法确认页面状态。",
        }[availability]}</p>
        {dirty && <p>{storageError ? "最新草稿仅保留在当前标签页，请先复制或重试本机保存。"
          : storagePending ? "正在保存到本机…" : "未保存的草稿已保留。"}</p>}
        <div className="history-feedback">
          <button className="button button-outline" disabled={availability === "checking" || busy}
            onClick={() => void recheckPage()}>重新检查页面</button>
          {dirty && knownUnavailable && <button className="button button-outline" onClick={() => void copyDraft()}>复制草稿 JSON</button>}
          {dirty && storageError && <button className="button button-outline"
            onClick={() => void persist(currentDraft.current, editor.document)}>重试保存本机草稿</button>}
        </div>
        {knownUnavailable && copyMessage && <p role="status">{copyMessage}</p>}
      </div>}
      <div hidden={!active}>
      <div className={`page-editor-controls ${isEditing ? "is-editing" : "is-reading"}`}>
        <div className={isEditing || dirty || busy ? "page-save-status" : "sr-only"} role="status" aria-live="polite">
          <span>正文版本 {page.version}</span>
          <span>{save.isPending ? "正在保存…" : dirty ? "有未保存的修改" : "已保存"}</span>
          {dirty && !storageError && <span>{storagePending ? "草稿正在保存到本机…" : "草稿已保存在本机"}</span>}
        </div>
        <div className="page-control-actions">
          <button type="button" className={`button ${isEditing ? "button-outline" : "button-primary"}`}
            aria-label={isEditing ? "完成阅读" : "编辑页面"} aria-pressed={isEditing} title={isEditing ? "完成阅读" : "编辑页面"}
            onClick={() => setIsEditing((editing) => !editing)}>
            {isEditing ? <Eye size={15} aria-hidden="true" /> : <Pencil size={15} aria-hidden="true" />}
            {isEditing ? "完成阅读" : "编辑"}
          </button>
          {isEditing && <button type="button" className="button button-outline page-insert-link"
            aria-label="插入页面链接" disabled={busy} onMouseDown={(event) => event.preventDefault()} onClick={() => setPickerOpen(true)}>
            <Link2 size={15} aria-hidden="true" /><span>插入链接</span>
          </button>}
          {dirty && <button type="button" className="button button-outline" aria-label="放弃草稿并加载最新版本"
            disabled={busy || storagePending} onClick={replaceDraft}>放弃草稿并加载最新版本</button>}
          <button type="button" className="icon-button page-history-toggle" aria-label="历史版本" title="历史版本"
            aria-expanded={historyOpen} onClick={() => { restore.reset(); setHistoryOpen(!historyOpen); }} disabled={restore.isPending}>
            <HistoryIcon size={16} aria-hidden="true" />
          </button>
          {isEditing && <button aria-label="保存正文" className="button button-primary page-save-button" onClick={saveBody} disabled={!dirty || busy || draft.conflict}>
            <Save size={15} aria-hidden="true" /><span>保存</span>
          </button>}
        </div>
      </div>
      {recoveries.length > 0 && (
        <section className="page-recovery" aria-label="本机草稿">
          <h3>发现本机草稿</h3>
          {recoveries.map((record) => (
            <div className="page-recovery-row" key={record.id}>
              <span>基于版本 {record.baseVersion} · {new Date(record.updatedAt).toLocaleString()}
                {record.baseVersion !== page.version && " · 与已保存版本不同"}</span>
              <button className="button button-outline" onClick={() => recoverDraft(record)} disabled={busy}>恢复草稿</button>
              <button className="button button-outline" onClick={() => void discardRecovery(record)} disabled={busy}>丢弃草稿</button>
            </div>
          ))}
        </section>
      )}
      {draft.conflict && (
        <div className="page-conflict">
          <p role="alert">其他会话已保存更新。当前草稿仍在编辑器中。</p>
          <div className="entry-actions">
            <button className="button button-outline" onClick={() => void copyDraft()}>复制草稿 JSON</button>
            <button className="button button-outline" onClick={replaceDraft} disabled={busy}>加载最新版本</button>
            <button className="button button-outline" disabled={busy} onClick={() => {
              if (window.confirm("让当前草稿以服务器最新版本为基准？请先核对内容。确认后仍需手动保存。")) loadLatest.mutate({ type: "rebase" });
            }}>采用最新基准</button>
          </div>
          {copyMessage && <p role="status">{copyMessage}</p>}
        </div>
      )}
      {!draft.conflict && save.isError && <p className="error" role="alert">{save.error.message}</p>}
      {loadLatest.isError && <p className="error" role="alert">{loadLatest.error.message}</p>}
      {recoveryError && <p className="error" role="alert">{recoveryError}</p>}
      {storageError && <div className="history-feedback">
        <p className="error" role="alert">无法更新本机草稿。请先保存或复制当前内容。</p>
        {dirty && !draft.conflict && <button className="button button-outline" onClick={() => void copyDraft()}>复制草稿 JSON</button>}
        {dirty && <button className="button button-outline" disabled={storagePending}
          onClick={() => void persist(currentDraft.current, editor.document)}>重试保存本机草稿</button>}
        {!draft.conflict && copyMessage && <p role="status">{copyMessage}</p>}
      </div>}
      {active && historyOpen && <PageHistory page={page} links={links} onRestore={restoreRevision}
        restoreError={restoreFeedback(restore.error?.message, restore.error instanceof WorkspaceRequestError && restore.error.status === 409)}
        retryCurrent={restoreNeedsRefresh ? () => void refreshRestoreBase() : undefined}
        restoring={restore.isPending} busy={busy} onSelect={restore.reset} />}
      </div>
      <div hidden={!active && !(dirty && knownUnavailable)} onClick={(event) => {
        if (!(event.target instanceof HTMLElement)) return;
        const citation = event.target.closest<HTMLElement>("[data-document-citation-id]");
        if (citation?.dataset.documentCitationId) openCitation(citation.dataset.documentCitationId);
      }}>
      <PageLinkDocument scope={links} blocks={editor.document}>
        <BlockNoteView editor={editor} theme="light" editable={active && isEditing && !loadLatest.isPending && !restore.isPending}
          onChange={() => {
            persist(dispatch({ type: "edit" }), editor.document);
            queueTransientUpdate();
            onEditableAnchorChange(null);
          }} />
      </PageLinkDocument>
      </div>
      {citationPreview && <div className="folio-citation-overlay" role="presentation" onMouseDown={(event) => {
        if (event.target === event.currentTarget) setCitationPreview(null);
      }}>
        <section className="folio-citation-dialog" role="dialog" aria-modal="true" aria-label="引用来源">
          <header><h3>引用来源</h3><button type="button" className="icon-button" aria-label="关闭引用详情"
            onClick={() => setCitationPreview(null)}>×</button></header>
          {citationPreview.loading && <p role="status">正在核验来源权限…</p>}
          {!citationPreview.loading && citationPreview.value?.status === "unavailable" &&
            <p role="status">此来源已不可用或当前账户无权访问。</p>}
          {!citationPreview.loading && citationPreview.value?.status === "available" &&
            <div className="folio-citation-sources">{citationPreview.value.sources.map((source) => <article key={source.source_id}>
              {source.status === "unavailable" ? <p role="status">此来源已不可用或当前账户无权访问。</p> : <>
                <h4>{source.title ?? "知识库来源"}</h4>
                {source.revision_number && <p className="muted">历史版本 {source.revision_number}</p>}
                {source.path.length > 0 && <p className="muted">{source.path.join(" / ")}</p>}
                {source.source_url && <p><a href={source.source_url} target="_blank" rel="noreferrer">打开来源网页</a></p>}
                {source.excerpt && <blockquote>{source.excerpt}</blockquote>}
                {source.spans.map((span, index) => span.text && <blockquote key={`${source.source_id}-${index}`}>{span.text}</blockquote>)}
                {source.blocks.length > 0 && <RichDocumentPreview label="被引用的历史正文" blocks={source.blocks} />}
                {source.source_kind === "external" && <button type="button" className="button button-outline"
                  onClick={() => {
                    if (!window.confirm("删除此外部来源？引用将保留位置，但不再展示来源内容。")) return;
                    void workspaceRequest<void>(token,
                      `/${workspaceId}/pages/${page.id}/revisions/${page.version}/citations/${citationPreview.value?.citation_id}/sources/${source.source_id}`,
                      { method: "DELETE" })
                      .then(() => setCitationPreview({ loading: false, value: {
                        status: "unavailable", citation_id: citationPreview.value?.citation_id ?? "", sources: [],
                      } }))
                      .catch(() => setCitationPreview(null));
                  }}>删除此来源</button>}
              </>}
            </article>)}</div>}
        </section>
      </div>}
      {active && isEditing && pickerOpen && <PageLinkPicker scope={links} insert={insertPageLink} cancel={() => setPickerOpen(false)} />}
    </section>
  );
}
