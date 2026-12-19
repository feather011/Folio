import { describe, expect, it } from "vitest";
import { parseCuratorComparison, parseCuratorRecommendation } from "./curator-relationships";

describe("Curator relationship view contracts", () => {
  it("keeps model suggestions attached to exact source revisions", () => {
    const result = parseCuratorRecommendation({
      recommendation_id: "rec-1", kind: "suggested_tag", summary: "两篇资料涉及同一概念。",
      suggested_value: "retrieval", target_folder_id: null,
      sources: [{ page_id: "page-1", revision_id: "rev-1", revision_number: 3 }],
    });
    expect(result?.sources[0]).toEqual({ page_id: "page-1", revision_id: "rev-1", revision_number: 3 });
    expect(parseCuratorRecommendation({ ...result, sources: [{ page_id: "page-1", revision_id: "rev-1" }] })).toBeNull();
  });

  it("accepts bounded comparisons and rejects unverified malformed records", () => {
    expect(parseCuratorComparison({ pages: [{ page_id: "p", revision_id: "r", revision_number: 1,
      path: ["Folder", "Page"], excerpt: "verified text" }] })?.[0].excerpt).toBe("verified text");
    expect(parseCuratorComparison({ pages: [{ page_id: "p", excerpt: "invented" }] })).toBeNull();
    expect(parseCuratorComparison({ pages: "not-pages" })).toBeNull();
  });
});
