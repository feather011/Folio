import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { searchParams, searchState } from "./search-state";
import { workspaceRequest, workspaceSearchKey } from "./workspace-api";
import type { PageSearchResult, WorkspaceTag } from "./workspace-api";

export function WorkspaceSearch({ workspaceId, token, tags, openPage }: {
  workspaceId: string;
  token: string;
  tags: readonly WorkspaceTag[];
  openPage: (id: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [settled, setSettled] = useState("");
  const [pickedTag, setPickedTag] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [opening, setOpening] = useState(false);
  const [openError, setOpenError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const id = useId();
  const keyword = input.trim();
  const tagId = tags.some(({ id: candidate }) => candidate === pickedTag) ? pickedTag : "";
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(keyword), 220);
    return () => window.clearTimeout(timer);
  }, [keyword]);

  const result = useQuery({
    queryKey: [...workspaceSearchKey(workspaceId), keyword, tagId],
    queryFn: ({ signal }) => workspaceRequest<PageSearchResult[]>(
      token, `/${workspaceId}/search?${searchParams(keyword, tagId)}`, { signal },
    ),
    enabled: open && Boolean(keyword || tagId) && keyword === settled,
    retry: false,
  });
  const state = searchState(keyword, settled, result.isError, result.data?.length, tagId);
  const titleCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const page of result.data ?? []) {
      const key = JSON.stringify([...page.path, page.title]);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [result.data]);
  const rows = result.data ?? [];
  const activeId = open && rows.length ? `${id}-result-${activeIndex % rows.length}` : undefined;

  function showSearch() {
    setOpenError("");
    setActiveIndex(0);
    setOpen(true);
  }

  function closeSearch() {
    setOpen(false);
    setOpenError("");
    setInput("");
    setPickedTag("");
  }

  useEffect(() => {
    function shortcut(event: globalThis.KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || event.shiftKey
          || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
      if (document.querySelector("dialog[open]") || (event.target instanceof Element && event.target.closest(".bn-editor"))) return;
      event.preventDefault();
      showSearch();
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  });

  useEffect(() => {
    if (!open) return;
    const element = dialog.current;
    element?.showModal();
    searchInput.current?.focus();
    return () => {
      element?.close();
      if (trigger.current?.isConnected) trigger.current.focus();
    };
  }, [open]);

  useEffect(() => {
    setActiveIndex(0);
  }, [keyword, tagId]);

  async function selectPage(page: PageSearchResult) {
    if (opening) return;
    setOpening(true);
    setOpenError("");
    try {
      await openPage(page.page_id);
      closeSearch();
    } catch (error) {
      setOpenError(error instanceof Error ? error.message : "暂时无法打开页面。");
    } finally {
      setOpening(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeSearch();
    } else if (rows.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      setActiveIndex((index) => (index + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length);
    } else if (rows.length && event.key === "Enter" && state === "results") {
      event.preventDefault();
      void selectPage(rows[activeIndex % rows.length]);
    }
  }

  return (
    <div className="workspace-search" aria-label="知识库搜索">
      <button ref={trigger} type="button" className="global-search-trigger" aria-label="快速定位，搜索标题和正文"
        aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k" onClick={showSearch}>
        <Search size={15} aria-hidden="true" />
        <span>搜索知识库</span>
        <kbd>Ctrl K</kbd>
      </button>
      {open && <dialog ref={dialog} className="structure-dialog global-search-dialog" aria-labelledby={`${id}-title`}
        onCancel={(event) => { event.preventDefault(); closeSearch(); }}>
        <header className="global-search-header">
          <Search size={18} aria-hidden="true" />
          <input ref={searchInput} id={`${id}-input`} type="search" value={input} maxLength={120}
            placeholder="搜索标题、正文和路径…" aria-label="搜索知识库" aria-controls={`${id}-results`}
            aria-activedescendant={activeId} onKeyDown={onKeyDown}
            onChange={(event) => { setInput(event.target.value); setOpenError(""); }} />
          <button type="button" className="icon-button" aria-label="关闭搜索" onClick={closeSearch}><X size={16} /></button>
        </header>
        {tags.length > 0 && <div className="global-search-filters">
          <label htmlFor={`${id}-tag`}>标签</label>
          <select id={`${id}-tag`} aria-label="按标签筛选" value={tagId}
            onChange={(event) => { setPickedTag(event.target.value); setOpenError(""); }}>
            <option value="">全部标签</option>
            {tags.map(({ id: tag, name }) => <option key={tag} value={tag}>{name}</option>)}
          </select>
        </div>}
        <div className="global-search-results" id={`${id}-results`}>
          {!keyword && !tagId && <p className="global-search-hint">搜索页面标题、正文内容或所在路径</p>}
          {state === "loading" && <p role="status">正在搜索…</p>}
          {state === "empty" && <p role="status">没有匹配的页面。</p>}
          {state === "error" && <div className="workspace-search-error">
            <p role="alert" className="error">{result.error?.message}</p>
            <button type="button" className="button button-outline" onClick={() => void result.refetch()}
              disabled={result.isFetching}>重试搜索</button>
          </div>}
          {openError && <p role="alert" className="error">{openError}</p>}
          {state === "results" && <ul className="workspace-search-results" aria-label="搜索结果">
            {rows.map((page, index) => {
              const duplicate = (titleCounts.get(JSON.stringify([...page.path, page.title])) ?? 0) > 1;
              const title = duplicate ? `${page.title} · ${page.page_id.slice(0, 6)}` : page.title;
              return <li key={page.page_id} id={`${id}-result-${index}`} aria-selected={index === activeIndex}>
                <button type="button" className="workspace-search-result" disabled={opening}
                  aria-label={`打开页面 ${title}`} onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => void selectPage(page)}>
                  <strong>{title}</strong>
                  <span className="workspace-search-excerpt">{page.excerpt}</span>
                  <span>{page.path.length ? page.path.join(" / ") : "Workspace 根目录"}</span>
                </button>
              </li>;
            })}
          </ul>}
        </div>
        <footer className="global-search-footer"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>↵</kbd> 打开</span><span><kbd>Esc</kbd> 关闭</span></footer>
      </dialog>}
    </div>
  );
}
