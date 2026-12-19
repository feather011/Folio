import { FileText, Folder, Search, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { locatorResultLimit, titleMatches } from "./knowledge-navigation";
import { searchParams } from "./search-state";
import { workspaceRequest, workspaceSearchKey } from "./workspace-api";
import type { KnowledgeNode, PageSearchResult, WorkspaceTag } from "./workspace-api";

export function QuickLocate({ byId, root, loading, error, refresh, navigate, workspaceId, token, tags }: {
  byId: ReadonlyMap<string, KnowledgeNode>;
  root: string;
  loading: boolean;
  error: string | undefined;
  refresh: () => void;
  navigate: (id: string, stillOpen: () => boolean) => Promise<boolean>;
  workspaceId: string;
  token: string;
  tags: readonly WorkspaceTag[];
}) {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const [settledTerm, setSettledTerm] = useState("");
  const [tagId, setTagId] = useState("");
  const [index, setIndex] = useState(0);
  const [selectionError, setSelectionError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const invocation = useRef(0);
  const selection = useRef<number | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const id = useId();
  const matches = useMemo(() => open && !error && !loading && !tagId
    ? titleMatches(byId, term, root) : [], [open, error, loading, byId, term, root, tagId]);
  const keyword = term.trim();
  const validTagId = tags.some((tag) => tag.id === tagId) ? tagId : "";
  useEffect(() => {
    const timer = window.setTimeout(() => setSettledTerm(keyword), 250);
    return () => window.clearTimeout(timer);
  }, [keyword]);
  const bodySearch = useQuery({
    queryKey: [...workspaceSearchKey(workspaceId), keyword, validTagId],
    queryFn: ({ signal }) => workspaceRequest<PageSearchResult[]>(
      token, `/${workspaceId}/search?${searchParams(keyword, validTagId)}`, { signal },
    ),
    enabled: open && !error && !loading && keyword === settledTerm && Boolean(keyword || validTagId),
    retry: false,
  });
  const results = useMemo(() => {
    const merged = new Map<string, { node: KnowledgeNode; path: string; excerpt?: string; source: "title" | "body" }>();
    for (const match of matches) merged.set(match.node.id, { ...match, source: "title" });
    for (const page of bodySearch.data ?? []) {
      const node = byId.get(page.page_id);
      if (node?.kind === "page") merged.set(node.id, { node, path: page.path.join(" / ") || root,
        excerpt: page.excerpt, source: "body" });
    }
    return [...merged.values()].slice(0, locatorResultLimit);
  }, [matches, bodySearch.data, byId, root]);
  const active = Math.min(index, results.length - 1);
  const activeId = active >= 0 ? `${id}-result-${active}` : undefined;

  function openLocator() {
    returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : button.current;
    invocation.current++;
    setTerm("");
    setSettledTerm("");
    setTagId("");
    setIndex(0);
    setSelectionError("");
    setOpen(true);
    refresh();
  }

  function close() {
    invocation.current++;
    selection.current = null;
    setOpen(false);
  }

  useEffect(() => {
    function shortcut(event: globalThis.KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || event.shiftKey
          || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
      if (document.querySelector("dialog[open]") || (event.target instanceof Element && event.target.closest(".bn-editor"))) return;
      event.preventDefault();
      openLocator();
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  });

  useEffect(() => {
    if (!open) return;
    const element = dialog.current;
    element?.showModal();
    input.current?.focus();
    return () => {
      element?.close();
      if (returnFocus.current?.isConnected) returnFocus.current.focus();
    };
  }, [open]);

  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  async function choose(node: KnowledgeNode) {
    if (selection.current !== null) return;
    const current = invocation.current;
    selection.current = current;
    setSelectionError("");
    try {
      if (await navigate(node.id, () => invocation.current === current) && invocation.current === current) close();
    } catch (reason) {
      if (invocation.current === current) setSelectionError(reason instanceof Error ? reason.message : "无法打开此位置。");
    } finally {
      if (selection.current === current) selection.current = null;
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || !results.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const direction = event.key === "ArrowDown" ? 1 : -1;
      setIndex((active + direction + results.length) % results.length);
    } else if (event.key === "Enter" && !loading && active >= 0) {
      event.preventDefault();
      void choose(results[active].node);
    }
  }

  return (
    <>
      <button ref={button} className="global-search-trigger" type="button" onClick={openLocator}
        aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k">
        <Search size={15} aria-hidden="true" /><span>搜索知识库</span><kbd>Ctrl K</kbd>
      </button>
      {open && (
        <dialog ref={dialog} className="structure-dialog quick-locate global-search-dialog" aria-labelledby={id}
          onCancel={(event) => { event.preventDefault(); close(); }}>
          <h2 id={id} className="sr-only">快速定位</h2>
          <header className="global-search-header">
            <Search size={18} aria-hidden="true" />
          <input ref={input} id={`${id}-query`} role="combobox" value={term} maxLength={120}
            autoComplete="off" placeholder="搜索标题、正文和路径…" aria-label="搜索知识库"
            aria-autocomplete="list" aria-expanded={!!results.length}
            aria-controls={results.length ? `${id}-list` : undefined} aria-activedescendant={activeId}
            onChange={(event) => { setTerm(event.target.value); setIndex(0); setSelectionError(""); }}
            onKeyDown={onKeyDown} />
            <button type="button" className="icon-button" aria-label="关闭搜索" onClick={close}><X size={16} /></button>
          </header>
          {tags.length > 0 && <div className="global-search-filters"><label htmlFor={`${id}-tag`}>标签</label>
            <select id={`${id}-tag`} aria-label="按标签筛选" value={validTagId}
              onChange={(event) => { setTagId(event.target.value); setIndex(0); }}>
              <option value="">全部标签</option>{tags.map((tag) => <option key={tag.id} value={tag.id}>{tag.name}</option>)}
            </select>
          </div>}
          <div className="global-search-results">
          {loading && <p role="status">正在核对知识树…</p>}
          {error && <div className="history-feedback">
            <p className="error" role="alert">{error}</p>
            <button type="button" className="button button-outline" onClick={refresh}>重试定位</button>
          </div>}
          {selectionError && <p className="error" role="alert">{selectionError}</p>}
          {keyword && (keyword !== settledTerm || bodySearch.isPending) && <p role="status">正在搜索正文…</p>}
          {!loading && !error && !keyword && !validTagId && <p className="global-search-hint">搜索文件夹、页面标题和正文内容</p>}
          {!loading && !error && (keyword || validTagId) && results.length === 0 && !bodySearch.isPending &&
            <p role="status">没有匹配的页面或文件夹。</p>}
          {bodySearch.isError && <div className="history-feedback">
            <p role="alert" className="error">正文搜索暂时不可用：{bodySearch.error.message}</p>
            <button type="button" className="button button-outline" disabled={bodySearch.isFetching}
              onClick={() => void bodySearch.refetch()}>重试搜索</button>
          </div>}
          {results.length >= locatorResultLimit && <p role="status">显示前 {locatorResultLimit} 条，输入更多文字可缩小范围。</p>}
          {results.length > 0 && (
            <ul id={`${id}-list`} className="locator-results" role="listbox" aria-label="标题定位结果">
              {results.map(({ node, path, excerpt, source }, i) => {
                const Icon = node.kind === "folder" ? Folder : FileText;
                return <li key={node.id} id={`${id}-result-${i}`} role="option"
                  aria-selected={i === active} aria-disabled={loading}
                  onMouseMove={() => setIndex(i)} onClick={() => { if (!loading) void choose(node); }}>
                  <Icon size={16} aria-hidden="true" />
                  <span><strong>{node.title}</strong>
                    <small>{node.kind === "folder" ? "文件夹" : source === "body" ? "正文匹配" : "页面标题"} · {path}</small>
                    {excerpt && <small className="global-search-excerpt">{excerpt}</small>}</span>
                </li>;
              })}
            </ul>
          )}
          </div>
          <footer className="global-search-footer"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>↵</kbd> 打开</span><span><kbd>Esc</kbd> 关闭</span></footer>
        </dialog>
      )}
    </>
  );
}
