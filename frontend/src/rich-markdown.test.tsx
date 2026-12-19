import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { RichMarkdown } from "./rich-markdown";
import { mermaidSourceProblem, sanitizeMermaidSvg } from "./rich-content";

describe("shared Folio Markdown renderer", () => {
  it("renders the shared generated-document fixture without dropping its supported structures", () => {
    const markdown = readFileSync(new URL("../../fixtures/editing-generation-rich.md", import.meta.url), "utf8");
    const html = renderToStaticMarkup(<RichMarkdown content={markdown} />);
    expect(html).toContain("<h1>");
    expect(html).toContain("<ul>");
    expect(html).toContain("<table>");
    expect(html).toContain("<blockquote>");
    expect(html).toContain("language-python");
    expect(html).toContain("katex");
    expect(html).toContain("[[cite:folio-source]]");
  });

  it("renders GFM, math, and language-tagged code through the read-only chat projection", () => {
    const html = renderToStaticMarkup(<RichMarkdown content={[
      "| x | y |", "| - | - |", "| 1 | 2 |", "", "$x^2$", "", "```typescript", "const answer = 42;", "```",
    ].join("\n")} />);
    expect(html).toContain("<table>");
    expect(html).toContain("katex");
    expect(html).toContain("language-typescript");
    expect(html).toContain("const answer = 42;");
  });

  it("does not render raw model-provided HTML", () => {
    const html = renderToStaticMarkup(<RichMarkdown content={'<img src=x onerror="alert(1)">safe'} />);
    expect(html).not.toContain("<img");
    expect(html).not.toContain("onerror");
    expect(html).toContain("safe");
  });

  it("keeps malformed math visible with KaTeX's explicit error styling", () => {
    const html = renderToStaticMarkup(<RichMarkdown content={"$\\unknownCommand$"} />);
    expect(html).toContain("#cc0000");
    expect(html).toContain("unknownCommand");
  });

  it("loads the locked Shiki renderer for a supported language", async () => {
    const { codeToHtml } = await import("shiki");
    const html = await codeToHtml("const answer: number = 42", { lang: "typescript", theme: "github-light" });
    expect(html).toContain("class=\"shiki github-light\"");
    expect(html).toContain("const");
    expect(html).toContain("42");
  });

  it("rejects Mermaid configuration directives, click callbacks, and oversized source before rendering", () => {
    expect(mermaidSourceProblem('graph TD\nA-->B\n%%{init: {"theme":"dark"}}%%')).toContain("配置指令");
    expect(mermaidSourceProblem("graph TD\nA-->B\nclick A callMe()" )).toContain("点击回调");
    expect(mermaidSourceProblem(`graph TD\nA-->B\n${"x".repeat(12_001)}`)).toContain("过长");
    expect(mermaidSourceProblem(Array.from({ length: 251 }, () => "A-->B").join("\n"))).toContain("行数");
    expect(mermaidSourceProblem(`graph TD\n${Array.from({ length: 251 }, (_, index) => `N${index}-->N${index + 1}`).join(" ")}`))
      .toContain("关系数量");
    expect(mermaidSourceProblem("graph TD\nA-->B")).toBeNull();
  });

  it("fails closed when Mermaid SVG sanitization has no browser DOM", () => {
    expect(sanitizeMermaidSvg("<svg><script>alert(1)</script></svg>")).toBe("");
  });
});
