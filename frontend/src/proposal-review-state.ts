import type { ProposalSummary } from "./workspace-api";

export function proposalActions(proposal: ProposalSummary, sourceAvailable: boolean, baseIsCurrent: boolean,
  pageWorkResolved: boolean) {
  const reviewable = sourceAvailable && proposal.content_cleared_at === null;
  return {
    canPreview: reviewable,
    canAccept: reviewable && baseIsCurrent && proposal.status === "pending" && pageWorkResolved,
    canReject: reviewable && proposal.status === "pending",
  };
}
