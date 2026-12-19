"""Server-owned capability selection; domain services enforce the actual access checks."""

from collections.abc import Callable, Mapping
from typing import Any

from ..context_domain import SearchPolicy


BASE_TOOLS = ("browse_knowledge_tree", "read_page")
SEARCH_TOOLS = {"keyword": "search_keywords", "semantic": "search_semantic"}
CANDIDATE_TOOLS = (
    "create_evidence_candidate",
    "create_page_proposal_candidate",
    "create_page_draft_candidate",
    "apply_frozen_edit",
    "replace_exact_page_text",
)
WEB_TOOLS = ("web_search", "web_read")
EDIT_TOOL = {
    "selection": "apply_frozen_edit",
    "cursor": "apply_frozen_edit",
    "page_local": "replace_exact_page_text",
    "whole": "create_page_proposal_candidate",
    "create": "create_page_draft_candidate",
}
CURATOR_TOOLS = ("inspect_knowledge", "compare_pages", "recommend_organization", "stage_curation_plan")


class ToolRegistry:
    def __init__(self, approved: Mapping[str, Callable[..., Any]]):
        known = set(BASE_TOOLS) | set(SEARCH_TOOLS.values()) | set(CANDIDATE_TOOLS) | set(WEB_TOOLS) | set(CURATOR_TOOLS)
        if set(approved) - known:
            raise ValueError("Unknown server tool registration.")
        self._approved = dict(approved)

    def resolve(self, policy: SearchPolicy, *, allow_candidates: bool, curator_enabled: bool = False,
                candidate_tool_ids: tuple[str, ...] = (), web_enabled: bool = False) -> dict[str, Callable[..., Any]]:
        requested = list(BASE_TOOLS)
        if curator_enabled:
            if policy.mode_id != "curator":
                raise ValueError("Curator inspection can only be enabled for Curator mode.")
            requested.extend(CURATOR_TOOLS)
        if web_enabled:
            if policy.mode_id not in {"research", "editing"}:
                raise ValueError("Public web tools are available only in Editing or Research mode.")
            requested.extend(WEB_TOOLS)
        if policy.scope_mode != "disabled":
            if policy.keyword_enabled:
                requested.append(SEARCH_TOOLS["keyword"])
            if policy.semantic_enabled:
                requested.append(SEARCH_TOOLS["semantic"])
        if allow_candidates:
            # Candidate tools are narrower write-adjacent capabilities. Never
            # infer the full Editing set merely because a Run can stage *some*
            # candidate; the server must name every candidate tool explicitly.
            requested.extend(candidate_tool_ids)
        elif candidate_tool_ids:
            raise ValueError("Candidate tools require explicit Run authorization.")
        if any(name not in self._approved for name in requested):
            raise ValueError("A required approved tool is not available.")
        return {name: self._approved[name] for name in requested}
