export type WorkspaceArtifactRef =
  | { kind: "research-report"; sessionId: string; turnId: string }
  | { kind: "proposal"; sessionId: string; proposalId: string }
  | { kind: "editing-draft"; sessionId: string; draftId: string }
  | { kind: "curation-plan"; sessionId: string; planId: string }
  | { kind: "page-preview"; pageId: string }
  | { kind: "relationship-map" };

export type WorkspaceViewState = { artifact: WorkspaceArtifactRef | null };
export type WorkspaceViewAction = { type: "open"; artifact: WorkspaceArtifactRef } | { type: "close" };

export const initialWorkspaceView: WorkspaceViewState = { artifact: null };

export function reduceWorkspaceView(state: WorkspaceViewState, action: WorkspaceViewAction): WorkspaceViewState {
  if (action.type === "close") return state.artifact ? { artifact: null } : state;
  return { artifact: action.artifact };
}
