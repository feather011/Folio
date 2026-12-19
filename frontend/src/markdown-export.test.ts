import { describe, expect, it } from "vitest";
import { portableBlocks, relativeMarkdown, restoreMathBlockDelimiters } from "./markdown-export";
import type { WorkspaceBlocks } from "./page-link-schema";

describe("portable Markdown export", () => {
  it("encodes relative paths across directories and within one directory", () => {
    expect(relativeMarkdown("资料/甲.md", "其他/乙 (2).md")).toBe("../%E5%85%B6%E4%BB%96/%E4%B9%99%20%282%29.md");
    expect(relativeMarkdown("资料/甲.md", "资料/乙.md")).toBe("./%E4%B9%99.md");
  });

  it("turns out-of-scope references into marked text without changing the saved blocks", () => {
    const blocks = [{
      id: "section", type: "paragraph", props: { backgroundColor: "default", textColor: "default", textAlignment: "left" }, children: [],
      content: [{ type: "folioPageLink", props: { pageId: "target", titleSnapshot: "旧标题" } }],
    }] as unknown as WorkspaceBlocks;
    const node = { id: "target", kind: "page" as const, path: "b/note.md", parent: "b", title: "新标题" };
    const page = { path: "a/source.md", front_matter: "", blocks };
    const nodes = new Map([[node.id, node]]);
    expect(portableBlocks(page, nodes, new Set([node.path])).blocks[0].content).toMatchObject([
      { type: "link", href: "../b/note.md", content: [{ text: "新标题" }] },
    ]);
    const single = portableBlocks(page, nodes, new Set([page.path]));
    expect(single.blocks[0].content).toMatchObject([{ type: "text", text: "新标题（未随此文件导出）" }]);
    expect(single.warnings).toHaveLength(1);
    expect(portableBlocks(page, new Map(), new Set([page.path]), { target: "当前标题" }).blocks[0].content)
      .toMatchObject([{ type: "text", text: "当前标题（未随此文件导出）" }]);
    expect(portableBlocks(page, new Map(), new Set([page.path])).blocks[0].content)
      .toMatchObject([{ type: "text", text: "旧标题（目标已不可用）" }]);
    const self = { ...node, path: "_CON (参考).md", parent: null };
    expect(portableBlocks({ ...page, path: self.path }, new Map([[self.id, self]]), new Set([self.path])).blocks[0].content)
      .toMatchObject([{ type: "link", href: "./_CON%20%28%E5%8F%82%E8%80%83%29.md" }]);
    expect(blocks[0].content).toMatchObject([{ type: "folioPageLink" }]);
  });

  it("exports Mermaid, math, inline math, and citation labels with explicit portable semantics", () => {
    const blocks = [
      { id: "diagram", type: "folioMermaid", props: { label: "流程" }, children: [],
        content: [{ type: "text", text: "graph TD\nA-->B", styles: {} }] },
      { id: "equation", type: "mathBlock", props: {}, children: [],
        content: [{ type: "text", text: "E = mc^2", styles: {} }] },
      { id: "paragraph", type: "paragraph", props: {}, children: [], content: [
        { type: "math", content: "x^2" },
        { type: "folioCitation", props: { documentCitationId: "stable-id", displayLabel: "[2]" } },
      ] },
    ] as unknown as WorkspaceBlocks;
    const result = portableBlocks({ path: "note.md", front_matter: "", blocks }, new Map(), new Set(["note.md"]));
    expect(result.blocks[0]).toMatchObject({ type: "codeBlock", props: { language: "mermaid" } });
    expect(result.blocks[1]).toMatchObject({ type: "codeBlock", props: { language: "folio-math" } });
    expect(result.blocks[2].content).toMatchObject([
      { type: "text", text: "$x^2$" }, { type: "text", text: "[2]" },
    ]);
    expect(result.warnings).toContain("文档来源引用仅导出显示标签，引用身份不会保留在 Markdown 中");
    expect(restoreMathBlockDelimiters("```folio-math\nE = mc^2\n```\n\n```mermaid\ngraph TD\n```"))
      .toBe("$$\nE = mc^2\n$$\n\n```mermaid\ngraph TD\n```");
  });
});
