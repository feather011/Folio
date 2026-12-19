import { describe, expect, it } from "vitest";
import { initialWorkspaceView, reduceWorkspaceView } from "./workspace-view-state";

describe("workspace artifact view state", () => {
  it("switches the center view without changing the source or persisted artifact identity", () => {
    const first = reduceWorkspaceView(initialWorkspaceView, {
      type: "open", artifact: { kind: "proposal", sessionId: "session-a", proposalId: "proposal-1" },
    });
    expect(first.artifact).toEqual({ kind: "proposal", sessionId: "session-a", proposalId: "proposal-1" });
    const second = reduceWorkspaceView(first, {
      type: "open", artifact: { kind: "relationship-map" },
    });
    expect(second.artifact).toEqual({ kind: "relationship-map" });
    expect(reduceWorkspaceView(second, { type: "close" })).toEqual(initialWorkspaceView);
  });

  it("keeps state stable when closing an already selected document view", () => {
    expect(reduceWorkspaceView(initialWorkspaceView, { type: "close" })).toBe(initialWorkspaceView);
  });
});
