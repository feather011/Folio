import { BlockNoteEditor } from "@blocknote/core";
import { Download } from "lucide-react";
import { useState } from "react";
import { richContentExtensions } from "./editor-schema";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import { workspaceRequest } from "./workspace-api";

export type ExportNode = { id: string; kind: "page" | "folder"; path: string; parent: string | null; title: string };
type ExportPage = { path: string; front_matter: string; blocks: WorkspaceBlocks };
type ExportSnapshot = { workspace_title: string; nodes: ExportNode[]; pages: ExportPage[]; link_targets?: Record<string, string> };
const MIB = 1024 * 1024;
const manifestName = ".folio-manifest.json";

export function restoreMathBlockDelimiters(markdown: string) {
  return markdown.replace(/^```folio-math\r?\n([\s\S]*?)\r?\n```[ \t]*$/gm,
    (_match, source: string) => `$$\n${source}\n$$`);
}

export function relativeMarkdown(source: string, target: string) {
  const sourceDirectory = source.split("/").slice(0, -1);
  const targetParts = target.split("/");
  let prefix = 0;
  while (prefix < sourceDirectory.length && prefix < targetParts.length && sourceDirectory[prefix] === targetParts[prefix]) prefix++;
  const segments = [
    ...sourceDirectory.slice(prefix).map(() => ".."),
    ...targetParts.slice(prefix).map((part) => encodeURIComponent(part).replace(/[!'()*]/g,
      (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`)),
  ];
  return (segments[0] === ".." ? "" : "./") + segments.join("/");
}

export function portableBlocks(page: ExportPage, nodes: ReadonlyMap<string, ExportNode>, included: ReadonlySet<string>,
  linkTitles: Readonly<Record<string, string>> = {}) {
  const warnings = new Set<string>();
  const text = (label: string) => ({ type: "text", text: label, styles: {} });
  const plainText = (value: unknown): string => {
    if (typeof value === "string") return value;
    if (Array.isArray(value)) return value.map(plainText).join("");
    if (typeof value !== "object" || value === null) return "";
    if ("type" in value && value.type === "text" && "text" in value && typeof value.text === "string") return value.text;
    if ("content" in value) return plainText(value.content);
    return "";
  };
  function convert(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(convert);
    if (value === null || typeof value !== "object") return value;
    const item = value as Record<string, unknown>;
    if (item.type === "folioPageLink") {
      const props = item.props as { pageId: string; titleSnapshot: string };
      const target = nodes.get(props.pageId);
      const displayTitle = target?.title ?? linkTitles[props.pageId];
      const title = displayTitle ?? props.titleSnapshot;
      if (target && included.has(target.path)) {
        return { type: "link", href: relativeMarkdown(page.path, target.path), content: [text(title)] };
      }
      const reason = displayTitle !== undefined ? "未随此文件导出" : "目标已不可用";
      warnings.add(`引用「${title}」${reason}`);
      return text(`${title}（${reason}）`);
    }
    if (item.type === "math") return text(`$${plainText(item.content)}$`);
    if (item.type === "folioCitation") {
      const props = item.props as { displayLabel?: string } | undefined;
      warnings.add("文档来源引用仅导出显示标签，引用身份不会保留在 Markdown 中");
      return text(props?.displayLabel ?? "[来源]");
    }
    if (item.type === "text") {
      const styles = item.styles as Record<string, unknown> | undefined;
      if (styles && Object.keys(styles).some((key) => !["bold", "italic", "strike", "code"].includes(key))) {
        warnings.add("部分文字样式无法以 Markdown 表达");
      }
      return item;
    }
    return Object.fromEntries(Object.entries(item).map(([key, nested]) =>
      [key, ["content", "children", "rows", "cells"].includes(key) ? convert(nested) : nested]));
  }
  const blocks = (convert(page.blocks) as WorkspaceBlocks).flatMap(function flatten(block): WorkspaceBlocks {
    if ("textAlignment" in block.props && block.props.textAlignment !== "left") warnings.add("部分段落对齐无法以 Markdown 表达");
    if ("backgroundColor" in block.props && block.props.backgroundColor !== "default") warnings.add("部分背景色无法以 Markdown 表达");
    const children = block.children.flatMap(flatten);
    if (block.type === "folioMermaid") {
      return [{ ...block, type: "codeBlock", props: { language: "mermaid" }, content: [text(plainText(block.content))], children } as WorkspaceBlocks[number]];
    }
    if (block.type === "mathBlock") {
      return [{ ...block, type: "codeBlock", props: { language: "folio-math" }, content: [text(plainText(block.content))], children } as WorkspaceBlocks[number]];
    }
    if (block.type === "folioCallout") {
      warnings.add("提示块已转为引用段落");
      return [{ ...block, type: "quote", props: { backgroundColor: "default", textColor: "default" }, children: [] }, ...children];
    }
    if (block.type === "image" || block.type === "audio" || block.type === "video" || block.type === "file") {
      warnings.add("附件只导出说明或外部链接");
      const { name, caption, url } = block.props;
      const label = [name, caption].filter(Boolean).join(" · ") || "附件";
      const description = /^https?:\/\//i.test(url) ? [{ type: "link" as const, href: url, content: [text(label) as never] }]
        : [text(`${label}（附件未导出）`)];
      return [{
        id: block.id, type: "paragraph", props: { backgroundColor: "default", textColor: "default", textAlignment: "left" },
        content: description as WorkspaceBlocks[0]["content"] as never, children: [],
      }, ...children];
    }
    if (children.length && !["bulletListItem", "numberedListItem", "checkListItem"].includes(block.type)) {
      warnings.add("部分非列表子块已展开为独立段落");
      return [{ ...block, children: [] }, ...children];
    }
    return [{ ...block, children }];
  });
  return { blocks, warnings: [...warnings] };
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}

async function makeDownload(snapshot: ExportSnapshot, single: boolean) {
  const editor = BlockNoteEditor.create({ schema: workspaceNoteSchema, extensions: richContentExtensions });
  const nodes = new Map(snapshot.nodes.map((node) => [node.id, node]));
  const included = new Set(snapshot.pages.map((page) => page.path));
  const encoder = new TextEncoder();
  const entries: Record<string, Uint8Array<ArrayBuffer>> = Object.create(null);
  const warnings: string[] = [];
  let total = 0;
  for (const page of snapshot.pages) {
    const portable = portableBlocks(page, nodes, included, snapshot.link_targets);
    const converted = editor.blocksToMarkdownLossy(portable.blocks);
    const mathDelimited = restoreMathBlockDelimiters(converted);
    const markdown = page.front_matter + mathDelimited;
    const bytes = encoder.encode(markdown);
    total += bytes.byteLength;
    if (bytes.byteLength > MIB || total > 32 * MIB) throw new Error("生成的 Markdown 超出导出大小限制。");
    entries[page.path] = bytes;
    warnings.push(...portable.warnings.map((warning) => `${page.path} · ${warning}`));
  }
  if (single) {
    const path = snapshot.pages[0].path;
    download(new Blob([entries[path]], { type: "text/markdown;charset=utf-8" }), path.split("/").at(-1) ?? "Folio.md");
  } else {
    for (const node of snapshot.nodes) if (node.kind === "folder") entries[`${node.path}/`] = new Uint8Array();
    entries[manifestName] = encoder.encode(JSON.stringify({
      version: 1, nodes: snapshot.nodes.map(({ kind, path, parent, title }) => ({ kind, path, parent, title })),
    }, null, 2));
    if (entries[manifestName].byteLength > 256 * 1024 || total + entries[manifestName].byteLength > 32 * MIB
      || Object.keys(entries).length > 1024) throw new Error("生成的 Workspace 清单或文件数量超出导出限制。");
    const { zip } = await import("fflate");
    const bytes = await new Promise<Uint8Array<ArrayBuffer>>((resolve, reject) => {
      zip(entries, (error, archive) => error ? reject(error) : resolve(archive));
    });
    if (bytes.byteLength > 16 * MIB) throw new Error("生成的 Workspace ZIP 超出 16 MiB 上限。");
    const name = snapshot.workspace_title.replace(/[<>:"/\\|?*]/g, "_").trim() || "Folio";
    download(new Blob([bytes], { type: "application/zip" }), `Folio-${name}.zip`);
  }
  return warnings;
}

export function MarkdownExport({ workspaceId, token, pageId }: { workspaceId: string; token: string; pageId?: string }) {
  const [pending, setPending] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [complete, setComplete] = useState(false);
  async function start() {
    setPending(true);
    setWarnings([]);
    setError("");
    setComplete(false);
    try {
      const snapshot = await workspaceRequest<ExportSnapshot>(token, `/${workspaceId}/markdown/export${pageId ? `?page_id=${pageId}` : ""}`);
      setWarnings(await makeDownload(snapshot, Boolean(pageId)));
      setComplete(true);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Markdown 导出失败。");
    } finally {
      setPending(false);
    }
  }
  return <div className="markdown-export">
    <button type="button" className="button button-outline" disabled={pending} onClick={() => void start()}>
      <Download size={15} aria-hidden="true" />{pending ? "正在导出…" : pageId ? "导出 Markdown" : "导出 Workspace"}
    </button>
    {error && <p role="alert" className="error">{error}</p>}
    {complete && <p role="status">已生成下载文件。{warnings.length ? `有 ${warnings.length} 项内容降级。` : ""}</p>}
    {warnings.length > 0 && <details><summary>查看导出提示</summary><ul>{warnings.map((warning) =>
      <li key={warning}>{warning}</li>)}</ul></details>}
  </div>;
}
