import pytest

from folio.agent_runtime.tool_registry import BASE_TOOLS, CANDIDATE_TOOLS, CURATOR_TOOLS, SEARCH_TOOLS, WEB_TOOLS, ToolRegistry
from folio.context_domain import SearchPolicy


def test_mode_policy_selects_only_explicitly_enabled_search_tools():
    available = {name: lambda: None for name in (*BASE_TOOLS, *CURATOR_TOOLS, *SEARCH_TOOLS.values(), *CANDIDATE_TOOLS)}
    registry = ToolRegistry(available)
    for mode, keyword, semantic in (("research", True, True), ("editing", True, False), ("curator", True, True)):
        policy = SearchPolicy(mode_id=mode, scope_mode="workspace", keyword_enabled=keyword, semantic_enabled=semantic)
        resolved = registry.resolve(policy, allow_candidates=True, curator_enabled=(mode == "curator"))
        assert all(name in resolved for name in BASE_TOOLS)
        assert ("search_keywords" in resolved) == keyword
        assert ("search_semantic" in resolved) == semantic
        assert set(CURATOR_TOOLS).issubset(resolved) == (mode == "curator")
    disabled = SearchPolicy(mode_id="research", scope_mode="disabled", keyword_enabled=True, semantic_enabled=True)
    assert not set(SEARCH_TOOLS.values()) & registry.resolve(disabled, allow_candidates=False).keys()


def test_registry_rejects_unknown_or_missing_tools():
    with pytest.raises(ValueError):
        ToolRegistry({"client.module.path": lambda: None})
    registry = ToolRegistry({"read_page": lambda: None})
    policy = SearchPolicy(mode_id="editing", scope_mode="workspace", keyword_enabled=False, semantic_enabled=False)
    with pytest.raises(ValueError):
        registry.resolve(policy, allow_candidates=False)


def test_curator_candidate_allowance_requires_explicit_evidence_capability_only():
    available = {name: lambda: None for name in (*BASE_TOOLS, *CURATOR_TOOLS,
                                                  *SEARCH_TOOLS.values(), *CANDIDATE_TOOLS)}
    registry = ToolRegistry(available)
    policy = SearchPolicy(mode_id="curator", scope_mode="workspace", keyword_enabled=True,
                          semantic_enabled=True)

    implicit = registry.resolve(policy, allow_candidates=True, curator_enabled=True)
    curator = registry.resolve(policy, allow_candidates=True, curator_enabled=True,
                                candidate_tool_ids=("create_evidence_candidate",))

    assert not set(CANDIDATE_TOOLS).intersection(implicit)
    assert "create_evidence_candidate" in curator
    assert "stage_curation_plan" in curator
    assert not {"create_page_proposal_candidate", "apply_frozen_edit"}.intersection(curator)


def test_web_capabilities_are_available_only_for_authorized_modes_and_explicitly_enabled():
    available = {name: lambda: None for name in (*BASE_TOOLS, *SEARCH_TOOLS.values(), *CANDIDATE_TOOLS, *WEB_TOOLS)}
    registry = ToolRegistry(available)
    research = SearchPolicy(mode_id="research", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True)
    enabled = registry.resolve(research, allow_candidates=False, web_enabled=True)
    disabled = registry.resolve(research, allow_candidates=False, web_enabled=False)
    assert set(WEB_TOOLS).issubset(enabled)
    assert not set(WEB_TOOLS).intersection(disabled)
    editing = SearchPolicy(mode_id="editing", scope_mode="workspace", keyword_enabled=True, semantic_enabled=False)
    enabled = registry.resolve(editing, allow_candidates=False, web_enabled=True)
    assert set(WEB_TOOLS).issubset(enabled)
    disabled = registry.resolve(editing, allow_candidates=False, web_enabled=False)
    assert not set(WEB_TOOLS).intersection(disabled)
    curator = SearchPolicy(mode_id="curator", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True)
    with pytest.raises(ValueError, match="Editing or Research"):
        registry.resolve(curator, allow_candidates=False, web_enabled=True)
