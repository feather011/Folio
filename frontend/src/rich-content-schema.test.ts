import { describe, expect, it } from "vitest";
import { BlockNoteEditor } from "@blocknote/core";
import { FOLIO_CITATION_TYPE, FOLIO_RICH_CONTENT_SCHEMA_VERSION } from "./editor-schema";
import { inspectRichContentCompatibility, richContentBlockTypes, richContentInlineTypes } from "./rich-content-contract";
import { PAGE_LINK_TYPE } from "./page-link-state";
import { workspaceNoteSchema } from "./page-link-schema";

// Representative pre-Editing revisions: all are valid legacy nodes and must remain readable.
const legacyRevision = [
  { id: "p-1", type: "heading", props: { level: 2 }, content: [{ type: "text", text: "Old heading", styles: {} }], children: [] },
  { id: "p-2", type: "folioCallout", props: { tone: "sage" }, content: [{ type: "text", text: "Old callout", styles: {} }], children: [] },
  { id: "p-3", type: "paragraph", props: {}, content: [{ type: PAGE_LINK_TYPE, props: { pageId: "00000000-0000-0000-0000-000000000001", titleSnapshot: "Old link" } }], children: [] },
];

describe("Folio rich content schema contract", () => {
  it("versions the stable document schema without replacing the legacy block-array format", () => {
    expect(FOLIO_RICH_CONTENT_SCHEMA_VERSION).toBe(1);
    expect(richContentBlockTypes).toEqual(expect.arrayContaining([
      "paragraph", "heading", "codeBlock", "folioCallout", "folioMermaid", "mathBlock",
    ]));
    expect(richContentInlineTypes).toEqual(expect.arrayContaining([
      "text", "link", "math", PAGE_LINK_TYPE, FOLIO_CITATION_TYPE,
    ]));
  });

  it("recognizes historical supported revisions without rewriting their JSON", () => {
    const before = JSON.stringify(legacyRevision);
    expect(inspectRichContentCompatibility(legacyRevision)).toEqual({
      schemaVersion: 1,
      unknownBlockTypes: [],
      unknownInlineTypes: [],
    });
    expect(JSON.stringify(legacyRevision)).toBe(before);
  });

  it("reports unknown historical nodes instead of silently converting them", () => {
    const result = inspectRichContentCompatibility([
      ...legacyRevision,
      { id: "legacy-unknown", type: "oldPluginWidget", props: {}, content: [], children: [] },
      { id: "p-4", type: "paragraph", props: {}, content: [{ type: "legacyInline", props: {} }], children: [] },
    ]);
    expect(result.unknownBlockTypes).toEqual(["oldPluginWidget"]);
    expect(result.unknownInlineTypes).toEqual(["legacyInline"]);
  });

  it("constructs a BlockNote document when Markdown emphasis surrounds inline code and Citation", () => {
    const generated = [
      {
        id: "generated-p-1", type: "paragraph", props: {}, children: [], content: [
          { type: "text", text: "Use ", styles: { bold: true } },
          { type: "text", text: "retry()", styles: { code: true } },
          { type: "text", text: " now", styles: { bold: true } },
          { type: FOLIO_CITATION_TYPE, props: { documentCitationId: "citation-1", displayLabel: "1" } },
        ],
      },
      {
        id: "generated-li-1", type: "bulletListItem", props: {}, children: [], content: [
          { type: "text", text: "Put ", styles: { bold: true } },
          { type: "text", text: "retry()", styles: { code: true } },
          { type: "text", text: " in this example.", styles: { bold: true } },
        ],
      },
      {
        id: "generated-quote-1", type: "quote", props: {}, children: [], content: [
          { type: "text", text: "A code span inside bold Markdown retains code only.", styles: { code: true } },
        ],
      },
    ];

    expect(() => BlockNoteEditor.create({ schema: workspaceNoteSchema, initialContent: generated as never })).not.toThrow();
  });
});
