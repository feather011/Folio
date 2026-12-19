import { BlockNoteSchema, plainContentToString } from "@blocknote/core";
import { createReactBlockSpec } from "@blocknote/react";
import { createReactMathBlockSpec, createReactInlineMathSpec } from "@blocknote/math-block";
import { createReactInlineContentSpec } from "@blocknote/react";
import { syntaxHighlighter } from "@blocknote/code-block";
import { Info } from "lucide-react";
import { MermaidPreview } from "./rich-content";
import { FOLIO_RICH_CONTENT_SCHEMA_VERSION } from "./rich-content-version";
export { FOLIO_RICH_CONTENT_SCHEMA_VERSION } from "./rich-content-version";

/**
 * Versioned Folio document schema. The stored BlockNote JSON remains a block
 * array for backward compatibility; this version identifies the supported
 * node contract at API and renderer boundaries.
 */
export const FOLIO_CITATION_TYPE = "folioCitation" as const;

const callout = createReactBlockSpec(
  { type: "folioCallout", propSchema: { tone: { default: "sage" } }, content: "inline" },
  {
    render: ({ contentRef, block }) => (
      <div className="note-callout" data-tone={block.props.tone}>
        <span contentEditable={false}><Info size={16} aria-hidden="true" /></span>
        <div ref={contentRef} />
      </div>
    ),
  },
)();

const mermaidBlock = createReactBlockSpec(
  {
    type: "folioMermaid",
    propSchema: { label: { default: "" } },
    content: "plain",
  },
  {
    meta: { code: true, defining: true, isolating: true, highlight: () => "mermaid" },
    render: ({ block, contentRef }) => (
      <section className="folio-mermaid-block" data-rich-content="mermaid">
        <MermaidPreview source={plainContentToString(block.content)} />
        <pre className="folio-mermaid-source"><code ref={contentRef} /></pre>
      </section>
    ),
    toExternalHTML: ({ block }) => <pre className="folio-mermaid-source"><code>{plainContentToString(block.content)}</code></pre>,
  },
)();

const citation = createReactInlineContentSpec(
  {
    type: FOLIO_CITATION_TYPE,
    propSchema: {
      documentCitationId: { default: "" },
      displayLabel: { default: "引用" },
    },
    content: "none",
  },
  {
    render: ({ inlineContent: { props } }) => (
      <button
        type="button"
        className="folio-document-citation"
        data-document-citation-id={props.documentCitationId}
        contentEditable={false}
        aria-label={`来源 ${props.displayLabel}`}
      >
        {props.displayLabel}
      </button>
    ),
    toExternalHTML: ({ inlineContent: { props } }) => <span>{props.displayLabel}</span>,
  },
);

export const noteSchema = BlockNoteSchema.create().extend({
  blockSpecs: {
    folioCallout: callout,
    folioMermaid: mermaidBlock,
    mathBlock: createReactMathBlockSpec(),
  },
  inlineContentSpecs: { math: createReactInlineMathSpec() },
});
export const richContentSchema = noteSchema.extend({ inlineContentSpecs: { [FOLIO_CITATION_TYPE]: citation } });
export const richContentExtensions = [syntaxHighlighter];
export type NoteBlocks = typeof noteSchema.Block[];
