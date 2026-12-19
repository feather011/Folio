import DOMPurify from "dompurify";
import { useEffect, useId, useState } from "react";

const MAX_MERMAID_CHARS = 12_000;
const MAX_MERMAID_LINES = 250;
const MAX_MERMAID_EDGES = 250;
let mermaidPromise: Promise<typeof import("mermaid").default> | null = null;
let mermaidQueue: Promise<void> = Promise.resolve();
let renderSequence = 0;

type MermaidState = { svg: string; error: string };

export function sanitizeMermaidSvg(svg: string): string {
  // Vite 页面里 DOMPurify 已绑定浏览器 DOM；无 DOM 的预渲染/测试环境必须失败关闭。
  if (typeof window === "undefined" || typeof DOMPurify.sanitize !== "function") return "";
  return DOMPurify.sanitize(svg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    FORBID_TAGS: ["foreignObject", "script", "iframe", "object", "embed"],
    FORBID_ATTR: ["onload", "onclick", "onerror"],
  });
}

function renderMermaid(source: string, id: string): Promise<string> {
  const result = mermaidQueue.then(async () => {
    mermaidPromise ??= import("mermaid").then(({ default: runtime }) => {
      runtime.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        suppressErrorRendering: true,
        // 清理器会移除 foreignObject；必须在根配置显式禁用 HTML 标签，
        // 否则 Mermaid 图形会留下节点外框，却丢失节点文字。
        htmlLabels: false,
        flowchart: { htmlLabels: false, useMaxWidth: true },
        sequence: { useMaxWidth: true },
      });
      return runtime;
    });
    const runtime = await mermaidPromise;
    return (await runtime.render(id, source)).svg;
  });
  mermaidQueue = result.then(() => undefined, () => undefined);
  return result;
}

function validateMermaidSource(source: string): string | null {
  if (source.length > MAX_MERMAID_CHARS) return "图表源码过长，已保留源码但不渲染。";
  if (source.split("\n").length > MAX_MERMAID_LINES) return "图表行数超出限制，已保留源码但不渲染。";
  if ((source.match(/-->|---|==>|~~~|-.->/g) ?? []).length > MAX_MERMAID_EDGES) {
    return "图表关系数量超出限制，已保留源码但不渲染。";
  }
  // Mermaid configuration directives and click callbacks are author supplied executable behavior.
  if (/%%\s*\{|^\s*click\s+\S+/im.test(source)) return "不支持图表配置指令或点击回调。";
  return null;
}

/** Safe, read-only Mermaid projection shared by document and chat renderers. */
export function MermaidPreview({ source, className = "" }: { source: string; className?: string }) {
  const reactId = useId();
  const [state, setState] = useState<MermaidState>({ svg: "", error: "" });

  useEffect(() => {
    let active = true;
    const validationError = validateMermaidSource(source);
    if (validationError) {
      setState({ svg: "", error: validationError });
      return () => { active = false; };
    }
    const id = `folio-diagram-${reactId.replace(/[^a-zA-Z0-9_-]/g, "")}-${++renderSequence}`;
    void renderMermaid(source, id).then((svg) => {
      if (!active) return;
      const safeSvg = sanitizeMermaidSvg(svg);
      setState({ svg: safeSvg, error: "" });
    }).catch(() => {
      if (active) setState({ svg: "", error: "图表语法无法解析，源码已保留。" });
    });
    return () => { active = false; };
  }, [reactId, source]);

  return <div className={`folio-mermaid-preview ${className}`}>
    {state.svg
      ? <div role="img" aria-label="Mermaid 图表" dangerouslySetInnerHTML={{ __html: state.svg }} />
      : <p className="folio-rich-content-error" role="status">{state.error || "正在绘制图表…"}</p>}
  </div>;
}

export function mermaidSourceProblem(source: string): string | null {
  return validateMermaidSource(source);
}
