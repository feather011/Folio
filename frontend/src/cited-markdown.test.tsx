import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { CitedMessage, groupCitationSpans } from "./session-evidence";

describe("cited report rendering", () => {
  it("keeps headings, list items and citations in the same Markdown document", () => {
    const content = "# 报告\n\n- 第一条。\n- 第二条\n\n| 项 | 值 |\n| --- | --- |\n| a | b |";
    const offset = Array.from("# 报告\n\n- 第一条").length;
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
      <CitedMessage content={content} token="test" base="/test" citations={[
        { citation_id: "c1", message_id: "m1", anchor_key: "a", message_offset: offset, evidence_ids: [], external_source_ids: [] },
      ]} />
    </QueryClientProvider>);
    expect(html).toContain("<h1>报告</h1>");
    expect(html).toContain("<ul>");
    expect(html).toContain('aria-label="查看引用 1"');
    expect(html).toContain("第一条。<button");
    expect(html).toContain("第二条");
    expect(html).toContain("<table>");
  });

  it("joins adjacent formatted text while preserving separate paragraphs and uncovered gaps", () => {
    const block = { content: [{ text: "文档性质" }, { text: "：教学版" }] };
    const span = { block_id: "p1", block_path: [0], block, start_cp: 0,
      start_utf16: null, end_utf16: null };
    expect(groupCitationSpans([
      { ...span, text_path: ["content", 0, "text"], end_cp: 4, text: "文档性质" },
      { ...span, text_path: ["content", 1, "text"], end_cp: 4, text: "：教学版" },
      { ...span, block_id: "p2", text_path: ["content", 0, "text"], end_cp: 2, text: "原文" },
      { ...span, block_id: "p2", text_path: ["content", 0, "text"], start_cp: 4, end_cp: 6, text: "片段" },
    ])).toEqual(["文档性质：教学版", "原文", "片段"]);
  });
});
