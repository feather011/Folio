import type { CitationIdentity } from "./workspace-api";

export type CitationSegment = { kind: "text"; text: string } | { kind: "citation"; citationId: string; number: number };

export function layoutCitations(content: string, citations: CitationIdentity[]): CitationSegment[] {
  const units = Array.from(content);
  const ordered = [...citations].sort((left, right) => left.message_offset - right.message_offset);
  const segments: CitationSegment[] = [];
  let cursor = 0;
  ordered.forEach((citation, index) => {
    let offset = Math.max(cursor, Math.min(units.length, citation.message_offset));
    // Keep sentence punctuation next to the text it closes, even if the stored marker preceded it.
    while (offset < units.length && /^[。！？；，、：）】」』.!?,;)]$/.test(units[offset])) offset++;
    if (offset > cursor) segments.push({ kind: "text", text: units.slice(cursor, offset).join("") });
    segments.push({ kind: "citation", citationId: citation.citation_id, number: index + 1 });
    cursor = offset;
  });
  if (cursor < units.length) segments.push({ kind: "text", text: units.slice(cursor).join("") });
  return segments;
}
