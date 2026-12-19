export type EditableAnchorSegment = {
  block_path: Array<number | string>;
  block_id: string;
  text_path: Array<number | string>;
  start_cp: number;
  end_cp: number;
  expected_text: string;
  expected_hash: string;
};

export type EditableAnchor = {
  page_id: string;
  revision_number: number;
  kind: "selection" | "cursor";
  segments: EditableAnchorSegment[];
};

type Block = { id?: string; type?: string; content?: unknown; children?: Block[] } & Record<string, unknown>;
type TextLeaf = { path: Array<number | string>; text: string };
type PmNode = { attrs?: { id?: string }; nodeSize: number; isBlock?: boolean; textContent?: string };
type EditorLike = {
  document: Block[];
  getSelectionCutBlocks(): { blocks: Block[]; _meta: { startPos: number; endPos: number } };
  getTextCursorPosition(): { block: Block };
  _tiptapEditor: { state: {
    doc: { descendants(callback: (node: PmNode, pos: number) => void): void };
    selection: { from: number; to: number; $from: { parentOffset: number } };
  } };
};

function blockPaths(blocks: Block[]): Array<{ block: Block; path: Array<number | string> }> {
  const result: Array<{ block: Block; path: Array<number | string> }> = [];
  const visit = (items: Block[], prefix: Array<number | string>) => items.forEach((block, index) => {
    const path = [...prefix, index];
    result.push({ block, path });
    visit(Array.isArray(block.children) ? block.children : [], [...path, "children"]);
  });
  visit(blocks, []);
  return result;
}

function contentLeaves(block: Block): TextLeaf[] {
  const result: TextLeaf[] = [];
  const visit = (value: unknown, path: Array<number | string>) => {
    if (Array.isArray(value)) {
      value.forEach((child, index) => visit(child, [...path, index]));
      return;
    }
    if (!value || typeof value !== "object") return;
    const item = value as Record<string, unknown>;
    if (item.type === "text" && typeof item.text === "string") {
      result.push({ path: [...path, "text"], text: item.text });
      return;
    }
    if ("content" in item) visit(item.content, [...path, "content"]);
  };
  visit(block.content, ["content"]);
  return result;
}

function convertUtf16Offset(text: string, offset: number): number | null {
  if (offset < 0 || offset > text.length) return null;
  const prefix = text.slice(0, offset);
  if (prefix.length && /[\uD800-\uDBFF]$/.test(prefix)) return null;
  return Array.from(prefix).length;
}

async function digest(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const result = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(result), (part) => part.toString(16).padStart(2, "0")).join("");
}

function pmBlockPositions(editor: EditorLike): Array<{ id: string; pos: number; end: number }> {
  const result: Array<{ id: string; pos: number; end: number }> = [];
  editor._tiptapEditor.state.doc.descendants((node, pos) => {
    if (node.isBlock && typeof node.attrs?.id === "string") {
      result.push({ id: node.attrs.id, pos, end: pos + node.nodeSize });
    }
  });
  return result;
}

async function makeSegment(block: Block, path: Array<number | string>, leaf: TextLeaf, startUtf16: number, endUtf16: number) {
  const start = convertUtf16Offset(leaf.text, startUtf16);
  const end = convertUtf16Offset(leaf.text, endUtf16);
  if (start === null || end === null || end <= start || typeof block.id !== "string") return null;
  const selected = leaf.text.slice(startUtf16, endUtf16);
  return {
    block_path: path,
    block_id: block.id,
    text_path: leaf.path,
    start_cp: start,
    end_cp: end,
    expected_text: selected,
    expected_hash: await digest(selected),
  } satisfies EditableAnchorSegment;
}

/** Captures exact BlockNote text against its current public Revision number. */
export async function captureEditableAnchor(editor: EditorLike, pageId: string, revisionNumber: number): Promise<EditableAnchor | null> {
  if (!Number.isInteger(revisionNumber) || revisionNumber < 1) return null;
  const all = blockPaths(editor.document);
  const positions = pmBlockPositions(editor);
  if (all.length !== positions.length || all.some((item, index) => item.block.id !== positions[index]?.id)) return null;
  const selection = editor._tiptapEditor.state.selection;

  if (selection.from === selection.to) {
    const cursor = editor.getTextCursorPosition().block;
    const position = positions.find((item) => item.id === cursor.id && item.pos < selection.from && item.end > selection.from);
    if (!position || typeof cursor.id !== "string") return null;
    const index = positions.indexOf(position);
    const { block, path } = all[index];
    const leaves = contentLeaves(block);
    const full = leaves.map((leaf) => leaf.text).join("");
    if (full !== blockTextContent(editor, position)) return null;
    const runOffset = selection.$from.parentOffset;
    let passed = 0;
    for (const leaf of leaves) {
      const end = passed + leaf.text.length;
      if (runOffset <= end) {
        const offset = runOffset - passed;
        const cp = convertUtf16Offset(leaf.text, offset);
        if (cp === null) return null;
        const emptyHash = await digest("");
        return { page_id: pageId, revision_number: revisionNumber, kind: "cursor", segments: [{
          block_path: path, block_id: cursor.id, text_path: leaf.path,
          start_cp: cp, end_cp: cp, expected_text: "", expected_hash: emptyHash,
        }] };
      }
      passed = end;
    }
    return null;
  }

  let cut: ReturnType<EditorLike["getSelectionCutBlocks"]>;
  try { cut = editor.getSelectionCutBlocks(); } catch { return null; }
  const selected = blockPaths(cut.blocks);
  const start = cut._meta.startPos;
  const end = cut._meta.endPos;
  const used = new Set<number>();
  const segments: EditableAnchorSegment[] = [];
  for (const item of selected) {
    const pmIndex = positions.findIndex((position, index) => !used.has(index) && position.id === item.block.id
      && position.end > start && position.pos < end);
    if (pmIndex < 0) return null;
    used.add(pmIndex);
    const source = all[pmIndex];
    const fullLeaves = contentLeaves(source.block);
    const selectedLeaves = contentLeaves(item.block);
    if (!fullLeaves.length || fullLeaves.length !== selectedLeaves.length) return null;
    for (let index = 0; index < fullLeaves.length; index++) {
      const fullLeaf = fullLeaves[index];
      const cutLeaf = selectedLeaves[index];
      const found = fullLeaf.text.indexOf(cutLeaf.text);
      if (!cutLeaf.text || found < 0 || fullLeaf.text.indexOf(cutLeaf.text, found + 1) >= 0) return null;
      const segment = await makeSegment(source.block, source.path, fullLeaf, found, found + cutLeaf.text.length);
      if (!segment) return null;
      segments.push(segment);
    }
  }
  if (!segments.length) return null;
  return { page_id: pageId, revision_number: revisionNumber, kind: "selection", segments };
}

function blockTextContent(editor: EditorLike, position: { pos: number; end: number }): string | null {
  let text: string | null = null;
  editor._tiptapEditor.state.doc.descendants((node, pos) => {
    if (pos === position.pos && pos + node.nodeSize === position.end) text = node.textContent ?? "";
  });
  return text;
}
