import DOMPurify from "dompurify";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { isValidElement, useEffect, useState, type ReactNode } from "react";
import { codeBlockOptions } from "@blocknote/code-block";
import { MermaidPreview } from "./rich-content";

function HighlightedCode({ source, language }: { source: string; language: string }) {
  const [html, setHtml] = useState("");
  useEffect(() => {
    let active = true;
    const lang = language in codeBlockOptions.supportedLanguages ? language : "text";
    void import("shiki").then(({ codeToHtml }) => codeToHtml(source, { lang, theme: "github-light" }))
      .then((rendered) => {
        if (active) setHtml(DOMPurify.sanitize(rendered, { USE_PROFILES: { html: true } }));
      }).catch(() => { if (active) setHtml(""); });
    return () => { active = false; };
  }, [language, source]);
  return html
    ? <div className="folio-highlighted-code" dangerouslySetInnerHTML={{ __html: html }} />
    : <pre className="folio-highlighted-code"><code className={`language-${language}`}>{source}</code></pre>;
}

function fencedCode(children: ReactNode) {
  if (!isValidElement<{ className?: string; children?: ReactNode }>(children)) return null;
  const language = /language-([\w+-]+)/.exec(children.props.className ?? "")?.[1];
  if (!language) return null;
  const source = Array.isArray(children.props.children) ? children.props.children.join("") : String(children.props.children ?? "");
  if (language.toLowerCase() === "mermaid") return <MermaidPreview source={source} />;
  return <HighlightedCode source={source} language={language.toLowerCase()} />;
}

const markdownComponents: Components = {
  pre: ({ children }) => fencedCode(children) ?? <pre>{children}</pre>,
  code: ({ children, className }) => <code className={className}>{children}</code>,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
  table: ({ children }) => <div className="folio-markdown-table"><table>{children}</table></div>,
};

/** Shared read-only projection for model text and citation-adjacent text fragments. */
export function RichMarkdown({ content, className = "", citations }: { content: string; className?: string; citations?: Record<string, () => void> }) {
  const components: Components = citations ? { ...markdownComponents, a: ({ href, children }) => {
    const match = /^https:\/\/folio-citation\.invalid\/([0-9]+)$/.exec(href ?? "");
    if (match && citations[match[1]]) return <button type="button" className="citation-inline" aria-label={`查看引用 ${match[1]}`} onClick={citations[match[1]]}>{children}</button>;
    return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
  }} : markdownComponents;
  return <div className={`folio-rich-markdown ${className}`}>
    <ReactMarkdown skipHtml remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={components}>
      {content}
    </ReactMarkdown>
  </div>;
}
