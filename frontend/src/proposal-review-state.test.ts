import { describe, expect, it } from "vitest";
import { proposalActions } from "./proposal-review-state";

const pending = { id: "p", session_id: "s", turn_id: "t", target_page_id: "page", base_revision_id: "rev",
  status: "pending" as const, status_version: 1, content_cleared_at: null, accepted_revision_id: null };

describe("proposal review controls", () => {
  it("blocks all content and decisions when a source is unavailable or cleared", () => {
    expect(proposalActions(pending, false, true, true)).toEqual({ canPreview: false, canAccept: false, canReject: false });
    expect(proposalActions({ ...pending, content_cleared_at: "now" }, true, true, true)).toEqual({
      canPreview: false, canAccept: false, canReject: false,
    });
  });

  it("allows preview and rejection but blocks acceptance while page draft work is unresolved", () => {
    expect(proposalActions(pending, true, true, false)).toEqual({ canPreview: true, canAccept: false, canReject: true });
  });

  it("enables pending proposal acceptance only after page work is resolved", () => {
    expect(proposalActions(pending, true, true, true).canAccept).toBe(true);
    expect(proposalActions({ ...pending, status: "accepted" }, true, true, true).canAccept).toBe(false);
    expect(proposalActions(pending, true, false, true).canAccept).toBe(false);
  });
});
