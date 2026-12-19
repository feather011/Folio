import { useMemo, useState } from "react";
import type { CitationIdentity, CitationResolution, KnowledgeNode } from "./workspace-api";

type ExternalLink = { id: string; title: string; url: string };

export function ResearchSave({ base, token, turnId, reportText, citations, nodes, onComplete }: {
  base: string; token: string; turnId: string; reportText: string; citations: CitationIdentity[];
  nodes: KnowledgeNode[]; onComplete: () => void | Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("研究报告");
  const [destination, setDestination] = useState("root");
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [sources, setSources] = useState<ExternalLink[]>([]);
  const [sourcesLoaded, setSourcesLoaded] = useState(false);
  const [loadingSources, setLoadingSources] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const folders = useMemo(() => nodes.filter((node) => node.kind === "folder"), [nodes]);

  const openPreview = async () => {
    setOpen(true); setMessage(""); setLoadingSources(true);
    try {
      const resolutions = await Promise.all(citations.map(async (citation) => {
        const response = await fetch(`/api/workspaces${base}/citations/${citation.citation_id}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) throw new Error("来源当前不可用，不能安全保存报告。");
        return await response.json() as CitationResolution;
      }));
      if (resolutions.some((value) => value.status !== "available")) {
        throw new Error("有引用来源已不可用，不能安全保存报告。");
      }
      const byId = new Map<string, ExternalLink>();
      for (const resolution of resolutions) for (const source of resolution.external_sources) {
        byId.set(source.id, { id: source.id, title: source.title, url: source.url });
      }
      setSources([...byId.values()]); setSourcesLoaded(true);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "无法预览来源。");
      setSourcesLoaded(false);
    } finally { setLoadingSources(false); }
  };

  const save = async () => {
    setBusy(true); setMessage("");
    try {
      const response = await fetch(`/api/workspaces${base}/research-reports`, {
        method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: requestId, turn_id: turnId, title,
          destination_folder_id: destination === "root" ? null : destination }),
      });
      if (!response.ok) {
        const error = await response.json() as { detail?: { message?: string } };
        throw new Error(error.detail?.message ?? `保存失败（${response.status}）。`);
      }
      const result = await response.json() as { page_id: string; title: string; idempotent_replay: boolean };
      setMessage(result.idempotent_replay ? "报告已保存，已返回原页面。" : "报告已保存为独立页面。");
      setOpen(false); await onComplete();
    } catch (error) { setMessage(error instanceof Error ? error.message : "无法保存研究报告。"); }
    finally { setBusy(false); }
  };

  const changed = (action: () => void) => { action(); setRequestId(crypto.randomUUID()); };
  return <div className="research-save">
    <button className="button button-outline" disabled={busy} onClick={() => void openPreview()}>保存为笔记</button>
    {open && <section className="research-report-preview" role="dialog" aria-modal="true" aria-label="预览并保存研究报告">
      <header><h3>保存研究报告</h3><button type="button" className="button button-quiet"
        onClick={() => setOpen(false)} disabled={busy}>关闭</button></header>
      <label>页面标题<input aria-label="研究报告标题" value={title} maxLength={120} disabled={busy}
        onChange={(event) => changed(() => setTitle(event.target.value))} /></label>
      <label>保存位置<select aria-label="研究报告保存位置" value={destination} disabled={busy}
        onChange={(event) => changed(() => setDestination(event.target.value))}>
        <option value="root">Workspace 根目录</option>
        {folders.map((folder) => <option value={folder.id} key={folder.id}>{folder.title}</option>)}
      </select></label>
      <div className="research-report-preview-body" aria-label="研究报告正文预览"><pre>{reportText}</pre></div>
      <section aria-label="报告来源链接">
        <strong>来源链接</strong>
        {loadingSources && <p role="status">正在重新核验引用来源…</p>}
        {sourcesLoaded && sources.length === 0 && <p className="muted">本报告没有外部网站来源。</p>}
        {sourcesLoaded && sources.map((source) => <a href={source.url} target="_blank" rel="noreferrer" key={source.id}>{source.title}</a>)}
      </section>
      {message && <p role="alert">{message}</p>}
      <footer>
        <button type="button" className="button button-outline" disabled={busy} onClick={() => setOpen(false)}>取消</button>
        <button type="button" className="button button-primary" disabled={busy || loadingSources || !sourcesLoaded || !title.trim()}
          onClick={() => void save()}>{busy ? "正在保存…" : "确认创建页面"}</button>
      </footer>
    </section>}
    {message && !open && <p role="status">{message}</p>}
  </div>;
}
