import { FOLIO_RICH_CONTENT_SCHEMA_VERSION } from "./rich-content-version";
import { workspaceNoteSchema } from "./page-link-schema";

export const richContentBlockTypes = Object.freeze(Object.keys(workspaceNoteSchema.blockSchema));
export const richContentInlineTypes = Object.freeze(Object.keys(workspaceNoteSchema.inlineContentSchema));

export type RichContentCompatibility = {
  schemaVersion: number;
  unknownBlockTypes: string[];
  unknownInlineTypes: string[];
};

/** Inspect without rewriting stored JSON, so unsupported historical content is never silently dropped. */
export function inspectRichContentCompatibility(blocks: unknown): RichContentCompatibility {
  const knownBlocks = new Set(richContentBlockTypes);
  const knownInline = new Set(richContentInlineTypes);
  const unknownBlockTypes = new Set<string>();
  const unknownInlineTypes = new Set<string>();
  const seen = new Set<object>();

  function inspect(value: unknown, parent: "block" | "inline" | "other" = "other") {
    if (Array.isArray(value)) {
      value.forEach((item) => inspect(item, parent));
      return;
    }
    if (typeof value !== "object" || value === null || seen.has(value)) return;
    seen.add(value);
    if ("type" in value && typeof value.type === "string") {
      const type = value.type;
      if (parent === "block" && !knownBlocks.has(type)) unknownBlockTypes.add(type);
      else if (parent === "inline" && !knownInline.has(type)) unknownInlineTypes.add(type);

      if (type === "tableContent" && "rows" in value) inspect(value.rows, "other");
      else if (type === "tableRow" && "cells" in value) inspect(value.cells, "other");
      else if (type === "tableCell" && "content" in value) inspect(value.content, "inline");
      else if ("content" in value) {
        const config = (workspaceNoteSchema.blockSchema as Record<string, { content?: string }>)[type];
        inspect(value.content, config?.content === "inline" ? "inline" : "other");
      }
    }
    if ("children" in value && Array.isArray(value.children)) inspect(value.children, "block");
  }

  inspect(blocks, "block");
  return {
    schemaVersion: FOLIO_RICH_CONTENT_SCHEMA_VERSION,
    unknownBlockTypes: [...unknownBlockTypes].sort(),
    unknownInlineTypes: [...unknownInlineTypes].sort(),
  };
}
