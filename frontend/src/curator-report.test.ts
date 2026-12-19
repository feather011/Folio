import { describe, expect, it } from "vitest";
import { parseCuratorInspection } from "./curator-report";

const source = { page_id: "page-1", revision_id: "revision-1", revision_number: 3, source_id: "source-1" };

describe("Curator inspection report contract", () => {
  it("accepts a complete source-backed report and keeps exact revision identities", () => {
    const result = parseCuratorInspection({
      scope_page_count: 1, omitted_finding_count: 0,
      coverage: { status: "complete", scope_page_count: 1, inspected_page_count: 1,
        unavailable_page_count: 0, stop_reason: "none" },
      findings: [{ finding_id: "finding-1", kind: "untagged_page", basis: "deterministic",
        rule_id: "untagged_page_v1", summary: "未添加标签", affected_count: null, sources: [source] }],
    });
    expect(result?.findings[0].sources[0]).toEqual(source);
  });

  it("keeps partial coverage explicit and rejects missing source identity", () => {
    const partial = parseCuratorInspection({ coverage: { status: "partial", scope_page_count: 2,
      inspected_page_count: 1, unavailable_page_count: 0, stop_reason: "page_limit" },
      scope_page_count: 2, findings: [], omitted_finding_count: 0 });
    expect(partial?.coverage.status).toBe("partial");
    expect(parseCuratorInspection({ coverage: partial?.coverage,
      findings: [{ finding_id: "bad", kind: "broken_link", summary: "x", sources: [{ page_id: "page-1" }] }] })).toBeNull();
  });
});
