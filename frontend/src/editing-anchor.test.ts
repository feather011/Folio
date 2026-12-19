import { expect, it } from "vitest";
import { captureEditableAnchor } from "./editing-anchor";

function editorFor(text: string, selectedText: string, from: number, to: number) {
  const block = { id: "dup", type: "paragraph", content: [{ type: "text", text, styles: {} }], children: [] };
  return {
    document: [block],
    getSelectionCutBlocks: () => ({ blocks: [{ ...block, content: [{ type: "text", text: selectedText, styles: {} }] }],
      _meta: { startPos: from, endPos: to } }),
    getTextCursorPosition: () => ({ block }),
    _tiptapEditor: { state: {
      doc: { descendants: (visit: (node: { isBlock: boolean; attrs: { id: string }; nodeSize: number; textContent: string }, pos: number) => void) => visit({
        isBlock: true, attrs: { id: "dup" }, nodeSize: text.length + 2, textContent: text,
      }, 0) },
      selection: { from, to, $from: { parentOffset: from - 1 } },
    } },
  };
}

it("captures emoji selections with code-point offsets, a stable nested path, and exact digest", async () => {
  const anchor = await captureEditableAnchor(editorFor("A🙂BC", "🙂B", 2, 5), "page-1", 3);
  expect(anchor).toMatchObject({ page_id: "page-1", revision_number: 3, kind: "selection", segments: [{
    block_path: [0], block_id: "dup", text_path: ["content", 0, "text"],
    start_cp: 1, end_cp: 3, expected_text: "🙂B",
  }] });
  expect(anchor?.segments[0].expected_hash).toBe("3699a9f1f5e49ae0b9b8509ae674912d121879104021cc6a3ad519e145b3018e");
});

it("captures a cursor after a supplementary character as a zero-width code-point anchor", async () => {
  const anchor = await captureEditableAnchor(editorFor("A🙂B", "", 4, 4), "page-1", 2);
  expect(anchor).toMatchObject({ kind: "cursor", segments: [{ start_cp: 2, end_cp: 2, expected_text: "" }] });
});
