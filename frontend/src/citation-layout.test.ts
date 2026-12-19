import { describe, expect, it } from "vitest";
import { layoutCitations } from "./citation-layout";

describe("inline citation layout", () => {
  it("inserts markers at Unicode codepoint offsets and derives display numbers", () => {
    const segments = layoutCitations("甲😀乙丙", [
      { citation_id: "second", message_id: "m", anchor_key: "b", message_offset: 3, evidence_ids: ["e2"], external_source_ids: [] },
      { citation_id: "first", message_id: "m", anchor_key: "a", message_offset: 1, evidence_ids: ["e1"], external_source_ids: [] },
    ]);
    expect(segments).toEqual([
      { kind: "text", text: "甲" }, { kind: "citation", citationId: "first", number: 1 },
      { kind: "text", text: "😀乙" }, { kind: "citation", citationId: "second", number: 2 },
      { kind: "text", text: "丙" },
    ]);
  });

  it("clamps malformed display offsets without losing message text", () => {
    expect(layoutCitations("safe", [
      { citation_id: "c", message_id: "m", anchor_key: "a", message_offset: 999, evidence_ids: ["e"], external_source_ids: [] },
    ])).toEqual([{ kind: "text", text: "safe" }, { kind: "citation", citationId: "c", number: 1 }]);
  });
});
