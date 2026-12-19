import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { CitationIdentity, CitationResolution } from "./workspace-api";
import { workspaceRequest } from "./workspace-api";
import { layoutCitations } from "./citation-layout";
import { RichMarkdown } from "./rich-markdown";
import { RichDocumentPreview } from "./rich-document-preview";

type EvidenceSpan = CitationResolution["evidence"][number]["spans"][number];

export function groupCitationSpans(spans: EvidenceSpan[]) {
  const groups: { last: EvidenceSpan; text: string[] }[] = [];
  for (const span of spans) {
    const previous = groups.at(-1);
    const last = previous?.last;
    const sameBlock = last?.block_id === span.block_id;
    const sameField = JSON.stringify(last?.text_path) === JSON.stringify(span.text_path);
    const previousField = last?.text_path.reduce<unknown>((node, key) =>
      node && typeof node === "object" ? (node as Record<string | number, unknown>)[key] : undefined,
      last.block);
    const neighboringFields = last?.text_path.length === 3 && span.text_path.length === 3 &&
      last.text_path[0] === "content" && span.text_path[0] === "content" &&
      last.text_path[2] === "text" && span.text_path[2] === "text" &&
      typeof last.text_path[1] === "number" && span.text_path[1] === last.text_path[1] + 1 &&
      typeof previousField === "string" && last.end_cp === Array.from(previousField).length && span.start_cp === 0;
    if (previous && last && sameBlock && last.text !== null && span.text !== null &&
        ((sameField && last.end_cp !== null && last.end_cp === span.start_cp) || neighboringFields)) {
      previous.text.push(span.text);
      previous.last = span;
    } else {
      groups.push({ last: span, text: [span.text ?? `区块 ${span.block_id}`] });
    }
  }
  return groups.map((group) => group.text.join(""));
}

export function CitedMessage({ content, citations, token, base }: {
  content: string; citations: CitationIdentity[]; token: string; base: string;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const actions: Record<string, () => void> = {};
  let markdown = "";
  layoutCitations(content, citations).forEach((segment) => {
    if (segment.kind === "text") markdown += segment.text;
    else {
      actions[String(segment.number)] = () => setSelected(segment.citationId);
      markdown += `[[${segment.number}]](https://folio-citation.invalid/${segment.number})`;
    }
  });
  return <>
    <div className="session-message-content"><RichMarkdown content={markdown} citations={actions} /></div>
    {selected && createPortal(<CitationDetails key={selected} citationId={selected} token={token} base={base} close={() => setSelected(null)} />, document.body)}
  </>;
}

function CitationDetails({ citationId, token, base, close }: {
  citationId: string; token: string; base: string; close: () => void;
}) {
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [right, setRight] = useState(16);
  const floating = useRef<HTMLElement>(null);
  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    const panel = document.getElementById("workspace-agent-panel");
    const update = () => {
      const bounds = panel?.getBoundingClientRect();
      setRight(bounds && bounds.width > 0 && bounds.left >= 360 ? window.innerWidth - bounds.left + 12 : 16);
    };
    update();
    const observer = new ResizeObserver(update);
    if (panel) observer.observe(panel);
    window.addEventListener("resize", update);
    const popup = floating.current!;
    const onToggle = (event: Event) => {
      if ((event as ToggleEvent).newState === "closed") closeRef.current();
    };
    popup.addEventListener("toggle", onToggle);
    popup.showPopover();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", update);
      popup.removeEventListener("toggle", onToggle);
    };
  }, []);
  const query = useQuery({ queryKey: ["citation", citationId], retry: false, refetchOnMount: "always",
    queryFn: ({ signal }) => workspaceRequest<CitationResolution>(token, `${base}/citations/${citationId}`, { signal }) });
  const queryClient = useQueryClient();
  const removeSource = useMutation({
    mutationFn: (sourceId: string) => workspaceRequest<void>(token, `${base}/external-sources/${sourceId}`, {
      method: "DELETE",
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["citation", citationId] }),
  });
  return <section ref={floating} popover="auto" className="citation-details citation-floating" role="dialog"
    aria-label="引用来源详情" style={{ right, width: `min(460px, calc(100vw - ${right + 16}px))` }}>
    <header><strong>来源详情</strong><button type="button" className="button button-outline" onClick={close}>关闭</button></header>
    {(query.isPending || query.isFetching) && <p role="status">正在核验来源权限…</p>}
    {query.isError && !query.isFetching && <p className="error" role="status">来源当前不可用或无权访问，正文已隐藏。</p>}
    {!query.isFetching && query.data?.status === "unavailable" && <p className="muted" role="status">来源已回收、删除或撤权，无法读取。</p>}
    {!query.isFetching && !query.isError && query.data?.status === "available" && query.data.evidence.map((item) => <article key={item.id}>
      <strong>{item.title}</strong><small>{item.path.join(" / ")} · Revision {item.revision_number}</small>
      <p className="citation-scope-note">{item.granularity === "page" ? "整页来源。请核对正文是否支持对应结论。" : "引用原文。以下保留原段落边界，请核对是否支持对应结论。"}</p>
      {item.spans.length > 0 && <blockquote className="citation-spans">{groupCitationSpans(item.spans).map((text, index) =>
        <p key={index}>{text}</p>)}</blockquote>}
      {item.granularity === "page" && (item.blocks.length
        ? <RichDocumentPreview label={`${item.title}的引用版本`} blocks={item.blocks} />
        : <p className="muted">此版本没有正文。</p>)}
    </article>)}
    {!query.isFetching && !query.isError && query.data?.status === "available" && query.data.external_sources.map((item) => <article key={item.id}>
      <strong>{item.title}</strong>
      <small>{item.provider} · {new Date(item.fetched_at).toLocaleString()}</small>
      <a href={item.url} target="_blank" rel="noreferrer">打开原始网页</a>
      {item.excerpts.map((excerpt, index) => <blockquote key={`${item.id}-${index}`}>{excerpt.quote}</blockquote>)}
      {removeSource.isError && <p className="error" role="status">删除失败，请重试。</p>}
      {pendingDelete === item.id ? <div className="citation-source-confirm" role="group" aria-label="确认删除来源">
        <span>删除后将清除来源链接和摘录，历史引用仍保留为不可用标记。</span>
        <button type="button" className="button button-outline" disabled={removeSource.isPending}
          onClick={() => setPendingDelete(null)}>取消</button>
        <button type="button" className="button button-danger" disabled={removeSource.isPending}
          onClick={() => removeSource.mutate(item.id)}>
          {removeSource.isPending ? "正在删除…" : "确认删除"}
        </button>
      </div> : <button type="button" className="button button-outline" disabled={removeSource.isPending}
        onClick={() => setPendingDelete(item.id)}>删除此来源</button>}
    </article>)}
  </section>;
}
