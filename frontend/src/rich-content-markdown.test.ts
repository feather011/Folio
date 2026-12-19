import { describe, expect, it } from "vitest";
import { parseRichContentMarkdown } from "./rich-content-markdown";

const plainMarkdownParser = {
  tryParseMarkdownToBlocks(markdown: string) {
    return markdown.split(/\n{2,}/).filter((part) => part.trim()).map((text, index) => ({
      id: `p-${index}`, type: "paragraph", props: {}, children: [],
      content: [{ type: "text", text: text.trim(), styles: {} }],
    }));
  },
};

describe("rich Markdown import adapter", () => {
  it("round trips inline math, display math, and Mermaid source through the shared BlockNote schema", () => {
    const blocks = parseRichContentMarkdown(plainMarkdownParser,
      "Formula $x^2$ stays inline.\n\n$$\ny = mx + b\n$$\n\n```mermaid\ngraph TD\n A --> B\n```",
    );
    expect(blocks[0].content).toEqual([
      { type: "text", text: "Formula ", styles: {} },
      { type: "math", content: "x^2" },
      { type: "text", text: " stays inline.", styles: {} },
    ]);
    expect(blocks[1]).toMatchObject({ type: "mathBlock", content: [{ text: "y = mx + b" }] });
    expect(blocks[2]).toMatchObject({ type: "folioMermaid", content: [{ text: "graph TD\n A --> B" }] });
  });

  it("does not reinterpret dollar syntax inside ordinary fenced code", () => {
    const blocks = parseRichContentMarkdown(plainMarkdownParser, "```text\nprice = $5\n```\n\nUse $x$ outside.");
    expect(JSON.stringify(blocks)).toContain("price = $5");
    expect(blocks.at(-1)?.content).toEqual([
      { type: "text", text: "Use ", styles: {} }, { type: "math", content: "x" },
      { type: "text", text: " outside.", styles: {} },
    ]);
  });

  it("preserves math-like text inside inline code and tilde-fenced code", () => {
    const blocks = parseRichContentMarkdown(plainMarkdownParser,
      "Inline `$x$` remains code while $y$ is math.\n\n~~~text\nprice = $5\n~~~\n\nOutside $z$ is math.");
    const serialized = JSON.stringify(blocks);
    expect(serialized).toContain("`$x$`");
    expect(serialized).toContain("price = $5");
    expect(serialized).toContain('"content":"y"');
    expect(serialized).toContain('"content":"z"');
  });

  it("preserves math-like text inside multiline code spans", () => {
    const blocks = parseRichContentMarkdown(plainMarkdownParser, "Code starts ``here\n$x$ is still code\nand closes here``; $y$ is math.");
    const serialized = JSON.stringify(blocks);
    expect(serialized).toContain("$x$");
    expect(serialized).toContain('"content":"y"');
    expect(serialized).not.toContain('"content":"x"');
  });

  it("accepts the single-line display math form", () => {
    const blocks = parseRichContentMarkdown(plainMarkdownParser, "$$a + b = c$$");
    expect(blocks[0]).toMatchObject({ type: "mathBlock", content: [{ text: "a + b = c" }] });
  });
});
