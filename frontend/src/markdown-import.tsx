import { BlockNoteEditor } from "@blocknote/core";
import { Eye, FileText, FileUp, Folder, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { MarkdownPagePreview } from "./markdown-import-preview";
import { richContentExtensions } from "./editor-schema";
import { parseRichContentMarkdown } from "./rich-content-markdown";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import { WorkspaceDialog } from "./structure-dialog";
import { ancestorIds } from "./tree-structure";
import { WorkspaceRequestError, workspaceRequest } from "./workspace-api";
import type { KnowledgeNode } from "./workspace-api";

type SourceReply = { source_id: string; files: { path: string; markdown: string }[] };
type Converted = { path: string; blocks: WorkspaceBlocks };
type PlanItem = { path: string; kind: "folder" | "page"; title: string; action: "create" | "rename" | "reuse" | "skip"; note: string | null };
type Summary = {
  folders: number; pages: number; tags: number; skipped: number; renamed: number;
  destination_title: string; items: PlanItem[]; warnings: string[];
};
type Preview = Summary & { preview_id: string };
type ImportResult = Summary & { created: { id: string; path: string; kind: "folder" | "page"; title: string }[] };
type Cache = { source: string; documents: Converted[] };
type Job = "preview" | "apply";
type ConflictPolicy = "skip" | "rename";

const MIB = 1024 * 1024;
export function fileSelection(files: readonly Pick<File, "name" | "size">[]) {
  if (!files.length) return { kind: "error", message: "请选择 Markdown 文件或一个 ZIP。" } as const;
  if (files.length === 1 && /\.zip$/i.test(files[0].name)) {
    if (files[0].size > 16 * MIB) return { kind: "error", message: "ZIP 上传上限为 16 MiB。" } as const;
    return { kind: "zip" } as const;
  }
  if (files.some((file) => !/\.(md|markdown)$/i.test(file.name))) {
    return { kind: "error", message: "请单独选择一个 ZIP，或选择一批 Markdown 文件。" } as const;
  }
  if (files.length > 256 || files.some(({ size }) => size > MIB) || files.reduce((total, { size }) => total + size, 0) > 32 * MIB) {
    return { kind: "error", message: "Markdown 文件数量或大小超出限制。" } as const;
  }
  return { kind: "markdown" } as const;
}

export function importCounts(summary: Summary) {
  return `文件夹 ${summary.folders} · 页面 ${summary.pages} · 标签 ${summary.tags} · 跳过 ${summary.skipped} · 改名 ${summary.renamed}`;
}

export function mustRefreshPreview(problem: unknown) {
  return problem instanceof WorkspaceRequestError && [404, 409, 410].includes(problem.status);
}

function ImportSummary({ data, finished, busy, onRead }: {
  data: Summary;
  finished?: boolean;
  busy?: boolean;
  onRead?: (item: PlanItem) => void;
}) {
  const actions = { create: "新建", rename: "改名新建", reuse: "复用", skip: "跳过" };
  return <section className="markdown-import-summary" aria-label={finished ? "导入结果" : "导入预览"}>
    {finished && <h3>导入完成</h3>}
    <div className="markdown-import-plan">
      <p className="markdown-import-counts">{importCounts(data)}</p>
      {data.items.length > 0 && <ul className="markdown-import-entries" aria-label="导入文件处理明细">
        {data.items.map((item) => {
          const page = item.kind === "page";
          const Icon = page ? FileText : Folder;
          const detail = <>
            <Icon size={17} aria-label={page ? "页面" : "文件夹"} className="markdown-import-entry-icon" />
            <span className="markdown-import-entry-text">
              <strong>{item.title}</strong>
              <small>{item.path}{item.note && ` · ${item.note}`}</small>
            </span>
            <span data-action={item.action} className="markdown-import-entry-action">{actions[item.action]}</span>
          </>;
          return <li key={item.path}>
            {page && onRead
              ? <button type="button" className="markdown-import-entry" aria-label={`预览 ${item.title}`}
                aria-haspopup="dialog" title={item.path} disabled={busy} onClick={() => onRead(item)}>
                {detail}<Eye size={16} aria-hidden="true" className="markdown-import-entry-eye" />
              </button>
              : <div className="markdown-import-entry">{detail}</div>}
          </li>;
        })}
      </ul>}
    </div>
    {data.warnings.length > 0 && <details className="markdown-import-warnings">
      <summary>{data.warnings.length} 项导入提示</summary>
      <ul>{data.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
    </details>}
  </section>;
}

export function MarkdownImport({ workspaceId, token, nodes, onApplied }: {
  workspaceId: string;
  token: string;
  nodes: ReadonlyMap<string, KnowledgeNode>;
  onApplied: () => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [destination, setDestination] = useState("");
  const [conflicts, setConflicts] = useState<ConflictPolicy>("skip");
  const [preview, setPreview] = useState<Preview>();
  const [reading, setReading] = useState<PlanItem>();
  const [result, setResult] = useState<ImportResult>();
  const [job, setJob] = useState<Job>();
  const [error, setError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const cache = useRef<Cache | undefined>(undefined);
  const route = `/${workspaceId}/markdown/import`;
  const selection = fileSelection(files);
  const folders = [...nodes.values()].filter((node) => node.kind === "folder").map((node) => ({
    id: node.id,
    path: [...ancestorIds(nodes, node.parent_id)].reverse().map((id) => nodes.get(id)?.title).filter(Boolean).concat(node.title).join(" / "),
  })).sort((a, b) => a.path.localeCompare(b.path, "zh-CN"));
  const duplicateFolders = new Map<string, number>();
  for (const { path } of folders) duplicateFolders.set(path, (duplicateFolders.get(path) ?? 0) + 1);

  function discard(id?: string) {
    if (id) void workspaceRequest(token, `${route}/staged/${id}`, { method: "DELETE" }).catch(() => {});
  }

  function resetPreview() {
    discard(preview?.preview_id);
    setPreview(undefined);
    setReading(undefined);
    setError("");
  }

  function clearSource() {
    discard(cache.current?.source);
    cache.current = undefined;
  }

  function close() {
    if (job) return;
    resetPreview();
    clearSource();
    setOpen(false);
    setFiles([]);
    setDragging(false);
    setResult(undefined);
  }

  async function convertSources(selected: File[], kind: "zip" | "markdown"): Promise<Cache> {
    const input = kind === "zip" ? {
      headers: { "Content-Type": "application/zip" }, body: selected[0],
    } : {
      body: JSON.stringify({ files: await Promise.all(selected.map(async (file) => {
        try {
          return { name: file.name, content: new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()) };
        } catch {
          throw new Error(`无法读取 UTF-8 Markdown（${file.name}）。`);
        }
      })) }),
    };
    const source = await workspaceRequest<SourceReply>(token, `${route}/sources`, { method: "POST", ...input });
    try {
      const editor = BlockNoteEditor.create({ schema: workspaceNoteSchema, extensions: richContentExtensions });
      const documents = source.files.map(({ path, markdown }) => {
        const blocks = parseRichContentMarkdown(editor, markdown);
        return { path, blocks: blocks.length ? blocks : editor.document };
      });
      return { source: source.source_id, documents };
    } catch (problem) {
      discard(source.source_id);
      throw problem;
    }
  }

  async function generatePreview(selected: File[], target: string, policy: ConflictPolicy) {
    if (job) return;
    resetPreview();
    const choice = fileSelection(selected);
    if (choice.kind === "error") return;

    setJob("preview");
    try {
      cache.current ??= await convertSources(selected, choice.kind);
      const loaded = await workspaceRequest<Preview>(token, `${route}/preview`, {
        method: "POST", body: JSON.stringify({
          source_id: cache.current.source, destination_id: target || null, conflicts: policy, documents: cache.current.documents,
        }),
      });
      setPreview(loaded);
    } catch (problem) {
      if (mustRefreshPreview(problem)) clearSource();
      setError(problem instanceof Error ? problem.message : "导入预览生成失败。");
    } finally {
      setJob(undefined);
    }
  }

  async function submit() {
    if (job || !preview || result || reading) return;
    setJob("apply");
    setError("");
    try {
      const imported = await workspaceRequest<ImportResult>(token, `${route}/apply`, {
        method: "POST", body: JSON.stringify({ preview_id: preview.preview_id }),
      });
      setResult(imported);
      setPreview(undefined);
      clearSource();
      await onApplied();
    } catch (problem) {
      if (mustRefreshPreview(problem)) {
        resetPreview();
        if (problem instanceof WorkspaceRequestError && problem.status !== 409) clearSource();
      }
      setError(problem instanceof Error ? problem.message : "Markdown 导入失败。");
    } finally {
      setJob(undefined);
    }
  }

  function chooseFiles(selected: File[]) {
    if (job || !selected.length) return;
    clearSource();
    setFiles(selected);
    void generatePreview(selected, destination, conflicts);
  }

  const document = reading && cache.current?.documents.find(({ path }) => path === reading.path);

  return <>
    <button type="button" className="button button-outline" onClick={() => setOpen(true)}>
      <Upload size={15} aria-hidden="true" />导入 Markdown
    </button>
    {open && <WorkspaceDialog title="导入 Markdown" pending={!!job} cancel={close} confirm={() => void submit()}>
      <div id="structure-description" className="markdown-import-form">
        {!result && <>
          <div className={`markdown-import-upload${dragging ? " is-dragging" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              if (!job && event.dataTransfer.types.includes("Files")) setDragging(true);
            }}
            onDragLeave={(event) => {
              if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false);
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              chooseFiles(Array.from(event.dataTransfer.files));
            }}>
            <FileUp size={21} aria-hidden="true" className="markdown-import-upload-icon" />
            <div className="markdown-import-upload-text">
              <label htmlFor="markdown-files">{files.length ? `已选择 ${files.length} 个文件` : "拖放文件到这里"}</label>
              {files.length > 0
                ? <p title={files.map(({ name }) => name).join("\n")}>
                  {files.slice(0, 2).map(({ name }) => name).join("、")}{files.length > 2 && `，另有 ${files.length - 2} 个`}
                </p>
                : <p>支持 Markdown 文件或单个 ZIP</p>}
            </div>
            <input ref={fileInput} id="markdown-files" aria-label="Markdown 文件或 ZIP" type="file"
              accept=".md,.markdown,.zip" multiple hidden disabled={!!job} onChange={(event) => {
                chooseFiles(Array.from(event.currentTarget.files ?? []));
                event.currentTarget.value = "";
              }} />
            <button type="button" className="button button-outline" disabled={!!job} onClick={() => fileInput.current?.click()}>
              {files.length ? "重新选择" : "选择文件"}
            </button>
          </div>
          {files.length > 0 && selection.kind === "error" && <p className="error" role="alert">{selection.message}</p>}
          <div className="markdown-import-options">
            <div>
              <label htmlFor="markdown-destination">导入位置</label>
              <select id="markdown-destination" value={destination} disabled={!!job} onChange={(event) => {
                const target = event.currentTarget.value;
                setDestination(target);
                void generatePreview(files, target, conflicts);
              }}>
                <option value="">Workspace 根目录</option>
                {folders.map(({ id, path }) => <option key={id} value={id}>
                  {path}{(duplicateFolders.get(path) ?? 0) > 1 && ` (${id.slice(0, 8)})`}
                </option>)}
              </select>
            </div>
            <div>
              <label htmlFor="markdown-conflicts">重名处理</label>
              <select id="markdown-conflicts" value={conflicts} disabled={!!job} onChange={(event) => {
                const policy = event.currentTarget.value === "rename" ? "rename" : "skip";
                setConflicts(policy);
                void generatePreview(files, destination, policy);
              }}>
                <option value="skip">跳过重名</option>
                <option value="rename">改名并新建</option>
              </select>
            </div>
          </div>
        </>}
        {job === "preview" && <p className="markdown-import-loading" role="status">正在准备预览…</p>}
        {error && <p role="alert" className="error">{error}</p>}
        {preview && <ImportSummary data={preview} busy={!!job} onRead={setReading} />}
        {result && <ImportSummary data={result} finished />}
      </div>
      <div className="entry-actions">
        <button type="button" className="button button-outline" disabled={!!job} onClick={close}>{result ? "完成" : "取消"}</button>
        {!preview && error && selection.kind !== "error" && !result && !job
          ? <button type="button" className="button button-primary" onClick={() => void generatePreview(files, destination, conflicts)}>
            重新预览
          </button>
          : !result && <button type="submit" className="button button-primary" disabled={!preview || !!job}>
            {job === "apply" ? "正在导入…" : "确认导入"}
          </button>}
      </div>
      {reading && document && <MarkdownPagePreview title={reading.title} path={reading.path} blocks={document.blocks}
        onClose={() => setReading(undefined)} />}
    </WorkspaceDialog>}
  </>;
}
