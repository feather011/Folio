import { createElement } from "react";
import { createRoot } from "react-dom/client";
import "@blocknote/math-block/style.css";
import "katex/dist/katex.min.css";
import "../../src/rich-content.css";
import { MermaidPreview } from "../../src/rich-content";
import { RichDocumentPreview } from "../../src/rich-document-preview";
import { RichMarkdown } from "../../src/rich-markdown";
import type { WorkspaceBlocks } from "../../src/page-link-schema";

const root = document.getElementById("root");
if (!root) throw new Error("Fixture root is missing");

const blocks = [
  { id: "fixture-math", type: "paragraph", props: {}, children: [], content: [
    { type: "text", text: "Proposal math ", styles: {} }, { type: "math", content: "x^2", styles: {} },
  ] },
  { id: "fixture-code", type: "codeBlock", props: { language: "typescript" }, children: [],
    content: [{ type: "text", text: "const answer: number = 42;", styles: {} }] },
  { id: "fixture-mermaid", type: "folioMermaid", props: { label: "" }, children: [],
    content: [{ type: "text", text: "graph TD\n  A[Proposal] --> B[Review]", styles: {} }] },
] as unknown as WorkspaceBlocks;

createRoot(root).render(createElement("main", null,
  createElement("section", { "aria-label": "Agent chat fixture" }, createElement(RichMarkdown, {
    content: ["A chat diagram:", "", "```mermaid", "graph TD", '  A["<img src=x onerror=alert(1)>"] --> B[Citation]', "```"].join("\n"),
  })),
  createElement("section", { "aria-label": "Proposal preview fixture" },
    createElement(RichDocumentPreview, { label: "提案候选正文", blocks })),
  createElement("section", { "aria-label": "Malformed Mermaid fixture" },
    createElement(MermaidPreview, { source: "graph TD\nA -->" })),
  createElement("section", { "aria-label": "Oversized Mermaid fixture" },
    createElement(MermaidPreview, { source: `graph TD\n${"A".repeat(12_001)}` })),
  createElement("section", { "aria-label": "Legacy content fixture" },
    createElement(RichDocumentPreview, { label: "历史旧内容", blocks: [{
      id: "legacy", type: "oldHistoricalWidget", props: { value: "kept" }, children: [], content: [],
    }] as unknown as WorkspaceBlocks })),
));
