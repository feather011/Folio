import type { WorkspaceBlocks } from "./page-link-schema";

export type WorkspaceSummary = { id: string; name: string; owner_id: string };
export type WorkspaceTag = { id: string; name: string };
export type PageSearchResult = { page_id: string; title: string; excerpt: string; path: string[] };
export type NodeKind = "folder" | "page";
export type KnowledgeNode = { id: string; parent_id: string | null; kind: NodeKind; title: string };
export type PageDocument = { id: string; title: string; blocks: WorkspaceBlocks; version: number };
export type PageRevisionSummary = { version: number; created_at: string };
export type PageRevision = PageRevisionSummary & { page_id: string; blocks: WorkspaceBlocks };
export type PageTarget = { page_id: string; status: "active" | "trash" | "missing"; title: string | null };
export type Backlink = { page_id: string; title: string; path: string[] };
export type BacklinkList = { source_count: number; sources: Backlink[] };
export type TrashMode = "keep-children" | "subtree";
export type TrashPreview = {
  confirmation: string;
  node_count: number;
  page_count: number;
  promoted_count: number;
  destination_title: string | null;
};
export type TrashEntry = {
  id: string;
  node_id: string;
  title: string;
  kind: NodeKind;
  deleted_at: string;
  node_count: number;
};

export type SessionMode = "research" | "editing" | "curator";
export type SearchScopeMode = "workspace" | "focus" | "custom" | "disabled";
export type SessionSummary = {
  id: string; workspace_id: string; context_id?: string; title: string | null;
  title_source: "untitled" | "automatic" | "manual"; mode_id: SessionMode;
  config_version: number; override_version: number; history_version: number; last_activity_at: string;
};
export type SessionSelector = {
  selector_id: string; purpose: "focus_include" | "focus_exclude" | "scope";
  node_id: string; kind: NodeKind; mode_id: SessionMode | null; injection_mode: "full" | "on_demand" | null;
  version: number; pages: { page_id: string; revision_id: string; revision_number: number; title_snapshot: string }[];
};
export type SessionSearchOverride = {
  mode_id: SessionMode; scope_mode: SearchScopeMode | null;
  keyword_enabled: boolean | null; semantic_enabled: boolean | null; policy_version: number;
};
export type SessionConfiguration = SessionSummary & {
  owner_id: string; goal: string; instructions: string; selectors: SessionSelector[]; search_overrides: SessionSearchOverride[];
};
export type SessionHistory = {
  session: SessionSummary;
  messages: { sequence: number; turn_id: string; role: "user" | "assistant"; content: string | null;
    retention_state: "retained" | "source_bound" | "omitted"; retention_class: string; mode_id?: string;
    source_refs: [string, string][]; created_at: string; citations: CitationIdentity[];
    curator_coverage?: Record<string, number> | null }[];
  model_history_states: [string, "available" | "omitted" | "corrupt" | "incompatible"][];
};
export type CitationIdentity = {
  citation_id: string; message_id: string; anchor_key: string; message_offset: number;
  evidence_ids: string[]; external_source_ids: string[];
};
export type CitationResolution = {
  status: "available" | "unavailable"; citation: CitationIdentity | null;
  evidence: { id: string; page_id: string; revision_id: string; revision_number: number;
    granularity: "page" | "block" | "fragment"; title: string; path: string[];
    blocks: WorkspaceBlocks; spans: { block_id: string; block_path: (string | number)[];
      text_path: (string | number)[]; start_cp: number | null; end_cp: number | null;
      start_utf16: number | null; end_utf16: number | null; text: string | null; block: Record<string, unknown> }[] }[];
  external_sources: { id: string; provider: string; url: string; title: string; fetched_at: string;
    excerpts: { quote: string; start_cp: number; end_cp: number; excerpt_hash: string }[] }[];
};
export type DocumentCitationResolution = {
  status: "available" | "unavailable";
  citation_id: string;
  sources: {
    source_id: string; source_kind: "internal" | "external"; status: "available" | "unavailable";
    page_id?: string | null; revision_id?: string | null; revision_number?: number | null;
    title?: string | null; path: string[]; blocks: WorkspaceBlocks;
    spans: { block_id: string; block_path: (string | number)[]; text_path: (string | number)[];
      start_cp: number | null; end_cp: number | null; start_utf16: number | null; end_utf16: number | null;
      text: string | null; block: Record<string, unknown> }[];
    source_url?: string | null; excerpt?: string | null;
  }[];
};
export type ProposalSummary = {
  id: string; session_id: string; turn_id: string; target_page_id: string; base_revision_id: string;
  status: "pending" | "accepted" | "rejected"; status_version: number;
  content_cleared_at: string | null; accepted_revision_id: string | null;
};
export type ProposalReview = {
  proposal: ProposalSummary; base_is_current: boolean; base_revision_number: number; base_blocks: WorkspaceBlocks;
  candidate_blocks: WorkspaceBlocks; rationale: string | null;
  candidate_document_citations: { citation_id: string; sources: {
    source_id: string; source_kind: "internal" | "external"; page_id?: string | null;
    revision_id?: string | null; granularity?: "page" | "block" | "fragment" | null;
    spans: unknown[]; provider?: string | null; source_url?: string | null;
    title?: string | null; excerpt?: string | null;
  }[] }[];
};
export type EditingPageDraftSummary = {
  id: string; run_id: string; status: "pending" | "cancelled" | "created" | "expired";
  title: string | null; expires_at: string; created_page_id: string | null;
};
export type EditingPageDraftView = {
  summary: EditingPageDraftSummary; blocks: WorkspaceBlocks; source_count: number;
};
export type EditingPageDraftCreateResult = {
  draft_id: string; page_id: string; title: string; parent_id: string | null; idempotent_replay: boolean;
};

export class InvalidLocalToken extends Error {}

export function workspaceSearchKey(workspaceId: string) {
  return ["workspaces", workspaceId, "search"] as const;
}

export function pageHistoryKey(workspaceId: string, pageId: string) {
  return ["workspaces", workspaceId, "revisions", pageId] as const;
}

export function workspaceTagsKey(workspaceId: string) {
  return ["workspaces", workspaceId, "tags"] as const;
}

export function pageTargetsKey(workspaceId: string) {
  return ["workspaces", workspaceId, "page-targets"] as const;
}

export function backlinksKey(workspaceId: string) {
  return ["workspaces", workspaceId, "backlinks"] as const;
}

export class WorkspaceRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export function isWorkspaceAccessDenied(error: unknown) {
  return error instanceof InvalidLocalToken || (error instanceof WorkspaceRequestError && error.status === 403);
}

export function workspaceRequest(token: string, path: string, options: RequestInit & { method: "DELETE" }): Promise<void>;
export function workspaceRequest<T>(token: string, path: string, options?: RequestInit): Promise<T>;
export async function workspaceRequest(token: string, path: string, options: RequestInit = {}): Promise<unknown> {
  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(`/api/workspaces${path}`, { ...options, headers, cache: "no-store" });
  if (response.status === 401) throw new InvalidLocalToken("本机开发令牌无效或已失效。");
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = typeof problem?.detail === "string" ? problem.detail
      : typeof problem?.detail?.message === "string" ? problem.detail.message
      : `请求失败（${response.status}）。`;
    throw new WorkspaceRequestError(detail, response.status);
  }
  return response.status === 204 ? undefined : response.json();
}
