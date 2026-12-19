import { describe, expect, it } from "vitest";
import { compareProposalDocuments } from "./proposal-diff";

const block = (id: string, text: string, extra: Record<string, unknown> = {}) => ({
  id, type: "paragraph", props: {}, content: [{ type: "text", text, ...extra }], children: [],
});

describe("BlockNote proposal document diff", () => {
  it("reports rich text, table and internal-link target changes by structural path", () => {
    const before = [
      block("text", "Old text", { styles: { bold: false } }),
      { id: "table", type: "table", content: { rows: [[{ text: "A" }]] }, children: [] },
      block("link", "Open page", { href: "folio://page/old-id" }),
    ];
    const after = [
      block("text", "New text", { styles: { bold: true } }),
      { id: "table", type: "table", content: { rows: [[{ text: "B" }]] }, children: [] },
      block("link", "Open page", { href: "folio://page/new-id" }),
    ];

    const changes = compareProposalDocuments(before, after);
    const paths = changes.map((change) => change.path);
    expect(paths).toContain('$[id="text"].content[0].text');
    expect(paths).toContain('$[id="text"].content[0].styles.bold');
    expect(paths).toContain('$[id="table"].content.rows[0][0].text');
    expect(paths).toContain('$[id="link"].content[0].href');
    expect(changes.every((change) => change.kind === "changed")).toBe(true);
  });

  it("shows stable document citation identity and label changes in the review diff", () => {
    const before = [block("claim", "结论") , {
      id: "citation", type: "folioCitation", props: { documentCitationId: "source-a", displayLabel: "[1]" },
      content: [], children: [],
    }];
    const after = [block("claim", "结论") , {
      id: "citation", type: "folioCitation", props: { documentCitationId: "source-b", displayLabel: "[1]" },
      content: [], children: [],
    }];

    const changes = compareProposalDocuments(before, after);
    expect(changes).toContainEqual({
      kind: "changed", path: '$[id="citation"].props.documentCitationId',
      before: "source-a", after: "source-b",
    });
  });

  it("keeps whole added and removed structures visible", () => {
    const removed = block("removed", "Old section");
    const added = { id: "added", type: "codeBlock", props: { language: "python" }, content: "print(1)", children: [] };
    expect(compareProposalDocuments([removed], [added])).toEqual([
      { kind: "removed", path: '$[id="removed"]', before: removed },
      { kind: "added", path: '$[id="added"]', after: added },
    ]);
    expect(compareProposalDocuments([removed], [removed, added]).at(-1)).toEqual({
      kind: "added", path: '$[id="added"]', after: added,
    });
    expect(compareProposalDocuments([removed], [])).toEqual([
      { kind: "removed", path: '$[id="removed"]', before: removed },
    ]);
  });

  it("matches stable Block IDs across moves and falls back for duplicate IDs", () => {
    const first = block("one", "One");
    const second = block("two", "Two");
    expect(compareProposalDocuments([first, second], [second, first])).toEqual([
      { kind: "moved", path: '$[id="one"]', before: 0, after: 1 },
      { kind: "moved", path: '$[id="two"]', before: 1, after: 0 },
    ]);
    const duplicate = [block("same", "A"), block("same", "B")];
    expect(compareProposalDocuments(duplicate, [block("same", "A"), block("same", "C")])
      .some((change) => change.path === "$[1].content[0].text")).toBe(true);
  });
});
