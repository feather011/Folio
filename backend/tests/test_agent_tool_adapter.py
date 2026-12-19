import asyncio
from datetime import UTC, datetime
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic_ai import Agent
from pydantic_ai import ModelRetry
from pydantic_ai.exceptions import RunCancelled
from pydantic_ai.models.test import TestModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart

from folio.agent_runtime.request_budget import BudgetedModel, RequestBudget
from folio.agent_runtime.editing_operations import TextAnchor, TextAnchorSegment
from folio.agent_runtime.core_adapter import CoreRun, model_retry_limit, validate_explicit_public_source_run
from folio.agent_runtime.source_ledger import SourceLedger


from folio.agent_runtime.research_plans import ResearchPlan
from folio.agent_runtime.research_strategy import ResearchState
from folio.agent_runtime.editing_build import EditingBuildState
from folio.agent_runtime.tool_adapter import (ToolDependencies, build_toolset,
    _safe_draft_validation_code,
    _bounded, add_editing_document_section, apply_frozen_edit, create_evidence_candidate,
    create_page_draft_candidate, create_page_proposal_candidate, finalize_planned_page_draft,
    finalize_planned_page_proposal, PlannedSectionCitationInput, _bind_planned_section_citations)
from folio.context_domain import SearchPolicy
from folio.context_service import ContextApplicationService
from folio.editing_draft_domain import DraftDocumentCitationInput
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.run_tool_gateway import RunToolGateway
from folio.session_domain import FrozenEditableTarget
from tests.test_agent_request_budget import DeterministicCounter
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401
from tests.test_page_versions import make_blocks


def test_large_research_page_delivers_bounded_citable_fragment():
    from folio.agent_runtime.tool_adapter import read_page, ToolDependencies
    from folio.source_access import FrozenPageContent
    page_id, revision_id = uuid4(), uuid4()
    body = '大文档中的原始内容🙂' * 15000
    block = {'id': 'large', 'type': 'paragraph', 'props': {}, 'children': [],
             'content': [{'type': 'text', 'text': body, 'styles': {}}]}
    page = FrozenPageContent(page_id=page_id, revision_id=revision_id, revision_number=1,
                             title_snapshot='大文档', blocks=(block,))
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1,
                            SimpleNamespace(read_page=lambda *_a, **_k: page), ledger)
    result = asyncio.run(read_page(SimpleNamespace(deps=deps), page_id))
    assert result['truncated'] is True and result['excerpt'] in body
    source = ledger.evidence_candidate(UUID(result['source_id']), retention_basis='cited')
    assert source.granularity == 'fragment' and source.spans[0].end_cp <= len(body)


@pytest.mark.parametrize('mode', ['research', 'editing', 'curator'])
def test_large_page_can_continue_with_exact_unicode_source_ranges(mode):
    from folio.agent_runtime.tool_adapter import read_page, ToolDependencies
    from folio.source_access import FrozenPageContent
    page_id, revision_id = uuid4(), uuid4()
    body = '前🙂文' * 40000 + '结尾标记'
    block = {'id': 'long-block', 'type': 'paragraph', 'props': {}, 'children': [],
             'content': [{'type': 'text', 'text': body, 'styles': {}}]}
    page = FrozenPageContent(page_id=page_id, revision_id=revision_id, revision_number=1,
                             title_snapshot='大文档', blocks=(block,))
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1,
                            SimpleNamespace(read_page=lambda *_a, **_k: page), ledger, mode_id=mode)
    ctx = SimpleNamespace(deps=deps)
    first = asyncio.run(read_page(ctx, page_id))
    second = asyncio.run(read_page(ctx, page_id, offset=first['next_offset']))
    assert first['next_offset'] == 8000 and second['excerpt'] == body[8000:16000]
    source = ledger.evidence_candidate(UUID(second['source_id']), retention_basis='cited')
    assert source.spans[0].start_cp == 8000 and source.spans[0].end_cp == 16000
    assert source.spans[0].fragment_hash == sha256(body[8000:16000].encode()).hexdigest()


def test_curator_segment_delivery_counts_as_excerpt_not_full_page():
    from pydantic_ai.messages import ModelRequest, ToolReturnPart
    from folio.agent_runtime.curator_coverage import CuratorRunCoverage
    from folio.evidence_domain import EvidenceSpan
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
        granularity='fragment', spans=(EvidenceSpan(block_id='p', block_path=(0,),
        text_path=('content', 0, 'text'), start_cp=0, end_cp=1, fragment_hash=sha256('文'.encode()).hexdigest()),))
    value = {'source_id': str(source), 'excerpt': '文', 'truncated': True}
    coverage = CuratorRunCoverage(ledger)
    coverage.prepare('read_page', 'c1', value)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('read_page', value, tool_call_id='c1')])])
    assert coverage.snapshot()['excerpt_pages'] == 1
    assert coverage.snapshot()['full_pages'] == 0


def test_page_segments_preserve_multiple_block_paths_and_stop_at_end():
    from folio.run_tool_gateway import page_text_segment
    blocks = [{'id': f'p{i}', 'type': 'paragraph', 'props': {}, 'children': [],
               'content': [{'type': 'text', 'text': '文🙂', 'styles': {}}]} for i in range(35)]
    first, spans, offset = page_text_segment(blocks, 0)
    assert first == '文🙂' * 32 and len(spans) == 32 and offset == 64
    second, spans, offset = page_text_segment(blocks, offset)
    assert second == '文🙂' * 3 and [item.block_id for item in spans] == ['p32', 'p33', 'p34']
    assert offset is None
    with pytest.raises(ValueError):
        page_text_segment(blocks, 70)


def test_research_can_request_next_page_segment_as_distinct_operation():
    from folio.agent_runtime.research_tools import read_page as research_read_page
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.source_access import FrozenPageContent
    page_id, revision_id = uuid4(), uuid4()
    body = '资料🙂' * 40000
    block = {'id': 'p', 'type': 'paragraph', 'props': {}, 'children': [],
             'content': [{'type': 'text', 'text': body, 'styles': {}}]}
    page = FrozenPageContent(page_id=page_id, revision_id=revision_id, revision_number=1,
                             title_snapshot='大文档', blocks=(block,))
    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='读资料', dimensions=({'id': 'main', 'objective': '阅读'},)), ledger)
    async def deliver(_ctx, value): return value
    state.check_tool_result = deliver
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1,
                            SimpleNamespace(read_page=lambda *_a, **_k: page), ledger, research=state)
    ctx = SimpleNamespace(deps=deps)
    first = asyncio.run(research_read_page(ctx, page_id))
    second = asyncio.run(research_read_page(ctx, page_id, offset=first['next_offset']))
    assert second['excerpt'] == body[8000:16000]
    assert len(state.operations) == 2
    assert ledger.evidence_candidate(ledger.resolve_reference(second['source_id']),
                                     retention_basis='cited').spans[0].start_cp == 8000


def test_oversized_search_result_returns_bounded_candidates_without_false_sources():
    from folio.agent_runtime.tool_adapter import search_keywords, ToolDependencies
    first, second = uuid4(), uuid4()
    def candidate(page_id, text):
        return {'page_id': str(page_id), 'revision_id': str(uuid4()), 'title': '资料',
                'excerpt': text, 'sources': []}
    gateway = SimpleNamespace(search=lambda *_a, **_k: {'mode': 'keyword', 'complete': True,
        'candidates': [candidate(first, '很长' * 40000), candidate(second, '简短')]})
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1, gateway, ledger)
    result = asyncio.run(search_keywords(SimpleNamespace(deps=deps), '资料'))
    assert result['truncated'] is True
    assert [c['page_id'] for c in result['candidates']] == [str(second)]
    assert len(ledger.entries) == 1 and ledger.entries[0].page_id == second


def test_semantic_embedding_unavailable_returns_recoverable_result():
    from folio.agent_runtime.tool_adapter import search_semantic, ToolDependencies
    from folio.retrieval_embedding import EmbeddingUnavailable
    def search(*_args, **_kwargs):
        raise EmbeddingUnavailable('sensitive provider details')
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1,
                            SimpleNamespace(search=search), ledger)
    result = asyncio.run(search_semantic(SimpleNamespace(deps=deps), 'query'))
    assert result['mode'] == 'semantic_unavailable' and result['complete'] is False
    assert result['candidates'] == [] and not ledger.entries
    assert 'sensitive' not in str(result)


def test_semantic_search_does_not_convert_authorization_failure_to_unavailable():
    from folio.agent_runtime.tool_adapter import search_semantic, ToolDependencies
    def search(*_args, **_kwargs): raise PermissionError('denied')
    deps = ToolDependencies(SimpleNamespace(), uuid4(), uuid4(), uuid4(), 1,
                            SimpleNamespace(search=search), SourceLedger())
    with pytest.raises(PermissionError):
        asyncio.run(search_semantic(SimpleNamespace(deps=deps), 'query'))


def test_tool_view_aliases_only_trusted_source_fields():
    from folio.agent_runtime.tool_adapter import model_source_view
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    raw = {'source_id': str(source), 'blocks': [{'source_id': str(source), 'text': '用户正文'}]}
    visible = model_source_view(ledger, 'read_page', raw)
    assert ledger.resolve_reference(visible['source_id']) == source
    assert visible['source_id'] != str(source)
    assert visible['blocks'] == raw['blocks']
    assert raw['source_id'] == str(source)


def test_curator_model_receives_run_alias_from_real_toolset():
    page_id, revision_id = uuid4(), uuid4()
    gateway = SimpleNamespace(
        browse=lambda *_a, **_k: [{'page_id': page_id, 'revision_id': revision_id,
                                   'title': '目录', 'path': []}],
        browse_curator_folders=lambda *_a, **_k: [],
    )
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(),
                            uuid4(), uuid4(), 1, gateway, ledger, mode_id='curator')
    policy = SearchPolicy(mode_id='curator', scope_mode='workspace', keyword_enabled=False, semantic_enabled=False)
    model = TestModel(call_tools=['browse_knowledge_tree'], custom_output_text='done')
    agent = Agent(model, deps_type=ToolDependencies, toolsets=[build_toolset(policy, curator_enabled=True)])
    result = asyncio.run(agent.run('浏览', deps=deps))
    tool_results = [part.content for message in result.all_messages() for part in message.parts
                    if isinstance(part, ToolReturnPart) and part.tool_name == 'browse_knowledge_tree']
    assert len(tool_results) == 1
    reference = tool_results[0][0]['source_id']
    assert reference != str(ledger.entries[0].source_id)
    assert ledger.resolve_reference(reference) == ledger.entries[0].source_id


def test_editing_model_receives_run_alias_from_real_toolset():
    page_id, revision_id = uuid4(), uuid4()
    gateway = SimpleNamespace(browse=lambda *_a, **_k: [{'page_id': page_id, 'revision_id': revision_id,
                                                         'title': '目录', 'path': []}])
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(),
                            uuid4(), uuid4(), 1, gateway, ledger, mode_id='editing')
    policy = SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=False, semantic_enabled=False)
    agent = Agent(TestModel(call_tools=['browse_knowledge_tree'], custom_output_text='done'),
                  deps_type=ToolDependencies, toolsets=[build_toolset(policy)])
    result = asyncio.run(agent.run('浏览', deps=deps))
    tool_results = [part.content for message in result.all_messages() for part in message.parts
                    if isinstance(part, ToolReturnPart) and part.tool_name == 'browse_knowledge_tree']
    reference = tool_results[0][0]['source_id']
    assert reference != str(ledger.entries[0].source_id)
    assert ledger.resolve_reference(reference) == ledger.entries[0].source_id


def test_curator_function_model_reads_and_uses_only_its_run_alias():
    page_id, revision_id = uuid4(), uuid4()
    page = SimpleNamespace(page_id=page_id, revision_id=revision_id,
        model_dump=lambda **_k: {'page_id': str(page_id), 'revision_id': str(revision_id), 'blocks': []})
    gateway = SimpleNamespace(read_page=lambda *_a, **_k: page,
                              revision_number_for_source=lambda *_a, **_k: 1)
    ledger = SourceLedger()
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(),
                            uuid4(), uuid4(), 1, gateway, ledger, mode_id='curator',
                            capability_ids=('recommend_organization',))
    policy = SearchPolicy(mode_id='curator', scope_mode='workspace', keyword_enabled=False, semantic_enabled=False)
    def respond(messages, _info):
        returns = [part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)]
        if not returns:
            return ModelResponse(parts=[ToolCallPart('read_page', {'page_id': str(page_id)})])
        if len(returns) == 1:
            reference = returns[0].content['source_id']
            assert reference.startswith('s')
            return ModelResponse(parts=[ToolCallPart('recommend_organization', {
                'kind': 'suggested_tag', 'summary': '根据正文整理主题',
                'source_ids': [reference], 'suggested_value': '主题',
            })])
        return ModelResponse(parts=[TextPart('建议已形成')])
    agent = Agent(FunctionModel(respond), deps_type=ToolDependencies,
                  toolsets=[build_toolset(policy, curator_enabled=True)])
    assert asyncio.run(agent.run('整理', deps=deps)).output == '建议已形成'
    assert deps.curator_recommendations[0].sources[0].page_id == page_id


def test_tool_result_size_budget_rejects_oversized_payload():
    with pytest.raises(ValueError, match="Tool result exceeds"):
        _bounded({"content": "x" * 100_000})


def test_planned_section_rejects_compacted_history_marker_as_document():
    from folio.agent_runtime.tool_adapter import stage_markdown_section
    from folio.agent_runtime.request_budget import STAGED_SECTION_MARKER
    ledger = SourceLedger()
    plan = ResearchPlan(goal="创建指南", dimensions=({"id": "intro", "objective": "说明"},))
    build = EditingBuildState(plan, ledger)
    deps = SimpleNamespace(mode_id="editing", edit_scope="create", editing_build=build, ledger=ledger,
                           run_id=uuid4(), candidate_tool_ids=("add_editing_document_section",),
                           web_sources={}, research=None)
    result = asyncio.run(stage_markdown_section(SimpleNamespace(deps=deps), markdown=STAGED_SECTION_MARKER))
    assert result["status"] == "document_rejected"
    assert build.sections == {}


def test_new_page_citation_format_error_explains_matching_marker_contract():
    from folio.agent_runtime.tool_adapter import stage_markdown_page_draft
    deps = SimpleNamespace(mode_id='editing', edit_scope='create', editing_build=None, candidate_tool_ids=('create_page_draft_candidate',),
                           run_id=uuid4(), ledger=SourceLedger(), web_sources={})
    result = asyncio.run(stage_markdown_page_draft(
        SimpleNamespace(deps=deps), title='草稿', markdown='结论 [[cite:water]]。', citation_manifest=(),
    ))
    assert result['status'] == 'document_rejected'
    assert '[[cite:water]]' in result['reason']
    assert 'marker' in result['reason'] and 'source_ids' in result['reason']


def test_curator_tool_budget_reports_remaining_calls_without_changing_limit():
    from folio.agent_runtime.tool_adapter import curator_budget_instruction
    ctx = SimpleNamespace(usage=SimpleNamespace(tool_calls=17),
                          usage_limits=SimpleNamespace(tool_calls_limit=20))
    text = curator_budget_instruction(ctx)
    assert "3" in text
    assert ctx.usage_limits.tool_calls_limit == 20
    ctx.usage.tool_calls = 20
    assert "0" in curator_budget_instruction(ctx)


def test_markdown_section_tool_binds_only_real_run_sources_and_server_citation_ids():
    from folio.agent_runtime.tool_adapter import stage_markdown_section

    run_id, page_id, revision_id = uuid4(), uuid4(), uuid4()
    ledger = SourceLedger()
    source_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id,
        granularity="page", evidence_eligible=True,
    )
    plan = ResearchPlan(goal="Document", dimensions=({"id": "cost", "objective": "Cost model"},))
    build = EditingBuildState(plan, ledger)
    deps = SimpleNamespace(
        mode_id="editing", edit_scope="create", editing_build=build, ledger=ledger, run_id=run_id,
        candidate_tool_ids=("add_editing_document_section",), web_sources={},
        research=None,
    )
    result = asyncio.run(stage_markdown_section(
        SimpleNamespace(deps=deps), markdown="## Cost model\n\nVerified [[cite:folio]].",
        citation_manifest=[{"marker": "folio", "source_ids": [ledger.alias_for(source_id)]}],
    ))

    assert result["status"] == "section_staged"
    section = build.sections["cost"]
    citation = section.document_citations[0]
    assert citation.source_ids == (source_id,)
    assert isinstance(UUID(str(citation.citation_id)), UUID)
    anchors = [node for block in section.blocks for node in block.get("content", [])
               if node.get("type") == "folioCitation"]
    assert anchors[0]["props"]["documentCitationId"] == str(citation.citation_id)
    assert all("id" in block for block in section.blocks)


def test_markdown_section_rejects_unknown_or_mismatched_manifest_without_staging():
    from folio.agent_runtime.tool_adapter import stage_markdown_section

    ledger = SourceLedger()
    plan = ResearchPlan(goal="Document", dimensions=({"id": "cost", "objective": "Cost model"},))
    build = EditingBuildState(plan, ledger)
    deps = SimpleNamespace(mode_id="editing", edit_scope="create", editing_build=build, ledger=ledger,
                           run_id=uuid4(), candidate_tool_ids=("add_editing_document_section",),
                           web_sources={}, research=None)

    result = asyncio.run(stage_markdown_section(
        SimpleNamespace(deps=deps), markdown="Claim [[cite:invented]].",
        citation_manifest=[{"marker": "invented", "source_ids": [str(uuid4())]}],
    ))

    assert result["status"] == "document_rejected"
    assert "actual results" in result["reason"]
    assert build.sections == {}


def test_markdown_external_citation_requires_exact_web_read_quote_before_staging():
    from folio.agent_runtime.tool_adapter import stage_markdown_section

    source_text = "The fictional service stores immutable snapshots for recovery."
    ledger = SourceLedger()
    source_id = ledger.register_external(
        provider="fixture", requested_url="https://example.test/a", final_url="https://example.test/a",
        title="Fixture source", content_fingerprint="f" * 64, fetched_at=datetime.now(UTC),
    )
    plan = ResearchPlan(goal="Document", dimensions=({"id": "overview", "objective": "Overview"},))
    build = EditingBuildState(plan, ledger)
    deps = SimpleNamespace(mode_id="editing", edit_scope="create", editing_build=build, ledger=ledger,
                           run_id=uuid4(), candidate_tool_ids=("add_editing_document_section",),
                           web_sources={source_id: SimpleNamespace(text=source_text)}, research=None)

    result = asyncio.run(stage_markdown_section(
        SimpleNamespace(deps=deps), markdown="A source-backed fact [[cite:web]].",
        citation_manifest=[{"marker": "web", "source_ids": [ledger.alias_for(source_id)],
                            "external_quotes": [{"source_id": ledger.alias_for(source_id), "quote": source_text}] }],
    ))

    assert result["status"] == "section_staged"
    assert build.sections["overview"].document_citations[0].external_quotes[0].quote == source_text


def test_markdown_new_page_and_proposal_wrappers_create_candidates_without_model_block_ids():
    from folio.agent_runtime.tool_adapter import stage_markdown_page_draft, stage_markdown_page_proposal

    run_id, page_id, revision_id = uuid4(), uuid4(), uuid4()
    ledger = SourceLedger()
    draft_deps = SimpleNamespace(
        mode_id="editing", editing_build=None, ledger=ledger, run_id=run_id,
        edit_scope="create", candidate_tool_ids=("create_page_draft_candidate",), editable_target=None,
        new_page_draft_candidate=None, web_sources={}, research=None,
    )
    draft_result = asyncio.run(stage_markdown_page_draft(
        SimpleNamespace(deps=draft_deps), title="A generated page", markdown="# A generated page\n\nBody.",
    ))
    assert draft_result["status"] == "new_page_draft_saved_for_review"
    assert draft_deps.new_page_draft_candidate.blocks[0].id
    assert draft_deps.new_page_draft_candidate.blocks[0].type == "heading"

    target = SimpleNamespace(page_id=page_id, revision_id=revision_id, anchor=None)
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    actor, context_id, session_id = SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4()
    proposal_deps = SimpleNamespace(
        mode_id="editing", editing_build=None, ledger=ledger, run_id=run_id,
        edit_scope="whole", candidate_tool_ids=("create_page_proposal_candidate",), editable_target=target,
        web_sources={}, research=None, required_proposal_source_ids=(), proposal_candidates=[],
        actor=actor, context_id=context_id, session_id=session_id, fence=1,
        gateway=SimpleNamespace(read_page=lambda *_args, **_kwargs: SimpleNamespace(
            page_id=page_id, revision_id=revision_id,
        )),
    )
    proposal_result = asyncio.run(stage_markdown_page_proposal(
        SimpleNamespace(deps=proposal_deps), markdown="# Revised document\n\nRevised body.",
    ))
    assert proposal_result["status"] == "proposal_saved_for_review"
    assert proposal_deps.proposal_candidates[0].target_page_id == page_id
    assert proposal_deps.proposal_candidates[0].blocks[0].id


def test_required_internal_source_browse_of_single_scoped_page_forces_exact_read():
    from folio.agent_runtime.research_tools import browse_knowledge_tree, read_page

    page_id, revision_id = uuid4(), uuid4()
    ledger = SourceLedger()
    research = ResearchState(ResearchPlan(goal='引用内部资料', dimensions=(
        {'id': 'main', 'objective': '内部规则'},
    )), ledger)
    research.require_internal_source = True
    research.internal_search_tools = ('search_keywords',)

    research.prepare_next_model_request()
    assert research.forced_internal_tool == 'search_keywords'
    research.record('keyword', 'main', 'keyword-miss', ())
    research.prepare_next_model_request()
    assert research.forced_internal_tool == 'browse_knowledge_tree'

    gateway = SimpleNamespace(
        browse=lambda *args, **kwargs: [{
            'page_id': page_id, 'revision_id': revision_id, 'title': '版本与索引一致性', 'path': ['工程'],
        }],
        read_page=lambda *args, **kwargs: SimpleNamespace(
            page_id=page_id, revision_id=revision_id,
            model_dump=lambda mode: {
                'page_id': str(page_id), 'revision_id': str(revision_id), 'title': '版本与索引一致性',
                'blocks': [{'id': 'source-block', 'type': 'paragraph', 'content': [{'text': '内部保存约定'}]}],
            }),
    )
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=gateway, ledger=ledger,
        research=research,
    )
    class Counter:
        async def count(self, messages, settings, parameters):
            return 10

    research._request_context = (Counter(), {}, None, RequestBudget(1000, 100, 20))
    ctx = SimpleNamespace(deps=deps, tool_name='browse_knowledge_tree', tool_call_id='browse-1', messages=[])
    pages = asyncio.run(browse_knowledge_tree(ctx))

    assert len(pages) == 1
    research.prepare_next_model_request()
    assert research.forced_internal_tool == 'read_page'
    assert research.required_internal_page_ids == {page_id}

    read_ctx = SimpleNamespace(deps=deps, tool_name='read_page', tool_call_id='read-1', messages=[])
    page = asyncio.run(read_page(read_ctx, page_id=page_id))
    assert page['source_id'].startswith('s')
    source = ledger.resolve_reference(page['source_id'])
    assert research.forced_internal_tool is None
    assert research.has_verified_internal_source
    assert ledger.entry(source).evidence_eligible


def test_required_internal_source_browse_does_not_choose_from_multiple_pages():
    ledger = SourceLedger()
    research = ResearchState(ResearchPlan(goal='引用内部资料', dimensions=(
        {'id': 'main', 'objective': '内部规则'},
    )), ledger)
    research.require_internal_source = True
    research.internal_search_tools = ('search_keywords',)
    first = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                   granularity='page', evidence_eligible=False)
    second = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='page', evidence_eligible=False)

    research.begin_internal_tool('browse_knowledge_tree')
    research.record('browse', 'main', 'tree', (first, second))

    assert research.forced_internal_tool is None
    assert research.required_internal_page_ids == set()


def test_pinned_core_runs_real_folio_browse_tool_with_ledger_and_preflight(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="资料"))
    contexts = ContextApplicationService(engine)
    preview = contexts.preview_refresh(actor.owner_id, actor.workspace_id, context_id)
    contexts.refresh(actor.owner_id, actor.workspace_id, context_id, preview.expected_config_version, preview.fingerprint)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    gateway, ledger = RunToolGateway(service), SourceLedger()
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, gateway, ledger)
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    counter = DeterministicCounter(model, [10, 15])

    async def preflight():
        await asyncio.to_thread(gateway.revalidate_sources, actor, context_id, session_id, run.run_id,
                                fence=1, ledger=ledger)

    agent = Agent(BudgetedModel(model, counter, RequestBudget(100, 10, 5), preflight=preflight),
                  deps_type=ToolDependencies,
                  toolsets=[build_toolset(SearchPolicy(mode_id="research", scope_mode="workspace",
                                                       keyword_enabled=False, semantic_enabled=False))])
    result = asyncio.run(agent.run("浏览资料", deps=deps))
    assert result.output == "done"
    assert len(counter.seen) == 2
    assert len(ledger.entries) == 1 and ledger.entries[0].page_id == page.id
    with pytest.raises(ValueError):
        ledger.evidence_candidate(ledger.entries[0].source_id, retention_basis="cited")


def test_core_run_wrapper_uses_server_policy_and_native_usage_limits(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="editing", scope_mode="disabled",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [10, 10]),
                   budget=RequestBudget(100, 10, 5))
    assert asyncio.run(core.run("check")).output == "done"
    assert core.limits.request_limit == 12 and core.limits.tool_calls_limit == 20


def test_only_planned_editing_uses_finite_extended_model_request_cap():
    from folio.agent_runtime.request_budget import MAX_PLANNED_EDITING_MODEL_REQUESTS, MAX_RUN_MODEL_REQUESTS

    ledger = SourceLedger()
    plan = ResearchPlan(goal="分章节技术文档", dimensions=(
        {"id": "overview", "objective": "说明背景"},
        {"id": "design", "objective": "说明设计"},
    ))
    research = ResearchState.for_planned_editing(plan, ledger)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()),
        context_id=uuid4(), session_id=uuid4(), run_id=uuid4(), fence=1,
        gateway=SimpleNamespace(), ledger=ledger, mode_id="editing", research=research,
        edit_scope="create", editing_build=EditingBuildState(plan, ledger), candidate_tool_ids=("create_page_draft_candidate",),
    )
    model = TestModel(call_tools=[], custom_output_text="unused")
    core = CoreRun(model, policy=SearchPolicy(mode_id="editing", scope_mode="disabled",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, []), budget=RequestBudget(1000, 100, 20))
    assert core.limits.request_limit == MAX_PLANNED_EDITING_MODEL_REQUESTS

    simple_deps = ToolDependencies(
        actor=deps.actor, context_id=uuid4(), session_id=uuid4(), run_id=uuid4(), fence=1,
        gateway=SimpleNamespace(), ledger=ledger, mode_id="editing", research=ResearchState(plan, ledger),
    )
    simple_core = CoreRun(model, policy=SearchPolicy(mode_id="editing", scope_mode="disabled",
                                                     keyword_enabled=False, semantic_enabled=False),
                          deps=simple_deps, counter=DeterministicCounter(model, []),
                          budget=RequestBudget(1000, 100, 20))
    assert simple_core.limits.request_limit == MAX_RUN_MODEL_REQUESTS


def test_editing_core_can_use_registered_web_research_inside_existing_run():
    model = TestModel(call_tools=["web_search"], custom_output_text="已基于公开资料准备候选。")
    counter = DeterministicCounter(model, [10, 10, 10])
    searches = []

    class Searcher:
        async def search(self, query):
            searches.append(query)
            return "free-provider", [SimpleNamespace(title="Public source", url="https://example.org/article")]

    class Gateway:
        def revalidate_sources(self, *_args, **_kwargs):
            return None

    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=Gateway(), ledger=ledger,
        web_enabled=True, web_searcher=Searcher(), mode_id="editing",
        research=ResearchState(ResearchPlan(goal="编辑主题", dimensions=({"id": "main", "objective": "核对事实"},)), ledger),
    )
    core = CoreRun(
        model, policy=SearchPolicy(mode_id="editing", scope_mode="workspace",
                                   keyword_enabled=True, semantic_enabled=False),
        deps=deps, counter=counter, budget=RequestBudget(1000, 100, 20),
    )
    result = asyncio.run(core.run("根据公开来源补充事实"))
    assert result.output == "已基于公开资料准备候选。"
    assert searches and searches[0]
    assert any(tool.name == "web_search" for tool in counter.seen[0][1].function_tools)
    assert {"assess_research_dimension", "finish_research"}.issubset(
        {tool.name for tool in counter.seen[0][1].function_tools}
    )


def test_disabled_editing_web_run_does_not_register_or_call_provider():
    model = TestModel(call_tools=[], custom_output_text="仅使用内部知识库。")
    counter = DeterministicCounter(model, [10])
    calls = []

    class Searcher:
        async def search(self, _query):
            calls.append(True)
            raise AssertionError("Disabled public web tool must not be reachable.")

    class Gateway:
        def revalidate_sources(self, *_args, **_kwargs):
            return None

    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=Gateway(), ledger=ledger,
        web_enabled=False, web_searcher=Searcher(), mode_id="editing",
        research=ResearchState(ResearchPlan(goal="改写措辞", dimensions=({"id": "main", "objective": "整理文字"},)), ledger),
    )
    core = CoreRun(
        model, policy=SearchPolicy(mode_id="editing", scope_mode="workspace",
                                   keyword_enabled=True, semantic_enabled=False),
        deps=deps, counter=counter, budget=RequestBudget(1000, 100, 20),
    )
    assert asyncio.run(core.run("只润色语句" )).output == "仅使用内部知识库。"
    names = {tool.name for tool in counter.seen[0][1].function_tools}
    assert "web_search" not in names and "web_read" not in names
    assert not calls


def test_long_document_sections_assemble_into_one_complete_run_local_draft():
    plan = ResearchPlan(goal="技术方案说明", dimensions=(
        {"id": "overview", "objective": "介绍方案"},
        {"id": "tradeoffs", "objective": "比较取舍"},
    ), deliverable="完整文档")
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
        candidate_tool_ids=("create_page_draft_candidate",),
    )
    block = lambda block_id, text: [{
        "id": block_id, "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": text, "styles": {}}], "children": [],
    }]

    async def build():
        await add_editing_document_section(SimpleNamespace(deps=deps), section_id="overview",
                                           blocks=block("b1", "方案概述"), title="方案说明",
                                           dimension_id="overview")
        await add_editing_document_section(SimpleNamespace(deps=deps), section_id="tradeoffs",
                                           blocks=block("b2", "适用取舍"), title="方案说明")
        return await create_page_draft_candidate(SimpleNamespace(deps=deps), None, blocks=None, source_ids=[])

    assert asyncio.run(build())["status"] == "new_page_draft_saved_for_review"
    assert deps.new_page_draft_candidate.title == "方案说明"
    assert [item.type for item in deps.new_page_draft_candidate.blocks] == [
        "heading", "paragraph", "heading", "paragraph",
    ]
    assert [item.id for item in deps.new_page_draft_candidate.blocks if item.type == "paragraph"] == ["b1", "b2"]
    assert len(deps.editing_build.sections) == 2


def test_planned_sections_default_missing_id_and_assemble_in_plan_order():
    plan = ResearchPlan(goal="有序文档", dimensions=(
        {"id": "overview", "objective": "概述"}, {"id": "details", "objective": "细节"},
    ))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    first = {"id": "first", "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": "概述"}], "children": []}
    second = {"id": "second", "type": "paragraph", "props": {},
              "content": [{"type": "text", "text": "细节"}], "children": []}

    assert asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), blocks=[first], document_title="有序文档",
    ))["section_id"] == "overview"
    asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="details", blocks=[second],
    ))

    assembled, _, _ = deps.editing_build.assemble()
    assert [item["type"] for item in assembled] == ["heading", "paragraph", "heading", "paragraph"]
    assert [item["content"][0]["text"] for item in assembled if item["type"] == "heading"] == ["概述", "细节"]
    assert [item["id"] for item in assembled if item["type"] == "paragraph"] == ["first", "second"]


def test_planned_document_requires_external_citation_only_when_a_verified_web_page_was_read():
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from folio.agent_runtime.editing_operations import EditOperationRejected

    plan = ResearchPlan(goal='内外资料指南', dimensions=({'id': 'overview', 'objective': '资料准备：来源范围'},))
    ledger = SourceLedger()
    external = ledger.register_external(provider='exa', requested_url='https://source.example/a',
        final_url='https://source.example/a', title='公开资料', content_fingerprint='d' * 64,
        fetched_at=datetime.now(UTC))
    body = {'id': 'body', 'type': 'paragraph', 'props': {},
            'content': [{'type': 'text', 'text': '正文', 'styles': {}}], 'children': []}
    build = EditingBuildState(plan, ledger, require_external_source=True)
    build.add_section('overview', [body])
    with pytest.raises(EditOperationRejected, match='Citation backed by a verified Web Read'):
        build.assemble()

    cited = EditingBuildState(plan, ledger, require_external_source=True)
    cited.add_section('overview', [dict(body)], source_ids=(external,),
                      document_citations=(SimpleNamespace(source_ids=(external,)),))
    assembled, sources, citations = cited.assemble()
    assert any(block['type'] == 'heading' for block in assembled)
    assert sources == (external,)
    assert citations[0].source_ids == (external,)


def test_explicit_public_source_requirement_blocks_section_staging_until_research_finishes():
    plan = ResearchPlan(goal="内外资料指南", dimensions=({"id": "overview", "objective": "资料准备"},))
    ledger = SourceLedger()
    research = ResearchState(plan, ledger)
    research.require_external_source = True
    build = EditingBuildState(plan, ledger, require_external_source=True)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", research=research, edit_scope="create", editing_build=build,
    )
    result = asyncio.run(add_editing_document_section(SimpleNamespace(deps=deps), section_id="overview", blocks=[{
        "id": "p1", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "未核验的内容", "styles": {}}],
    }]))

    assert result["status"] == "required_public_source_missing"
    assert result["next_action"] == "search"
    assert build.sections == {}


def test_planned_document_requires_citation_to_the_requested_and_read_internal_source():
    from folio.agent_runtime.editing_operations import EditOperationRejected

    plan = ResearchPlan(goal='内部资料与网页指南', dimensions=({'id': 'overview', 'objective': '概述'},))
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    research = ResearchState(plan, ledger)
    research.require_internal_source = True
    research.record('read', 'overview', 'read-internal', (source,))
    body = {'id': 'internal-body', 'type': 'paragraph', 'props': {},
            'content': [{'type': 'text', 'text': '内部约定', 'styles': {}}], 'children': []}

    uncited = EditingBuildState(plan, ledger, require_internal_source=True, research_state=research)
    uncited.add_section('overview', [dict(body)], source_ids=(source,))
    with pytest.raises(EditOperationRejected, match='Citation backed by a read Folio Page'):
        uncited.assemble()

    cited = EditingBuildState(plan, ledger, require_internal_source=True, research_state=research)
    cited.add_section('overview', [dict(body)], source_ids=(source,),
                      document_citations=(SimpleNamespace(source_ids=(source,)),))
    _, sources, citations = cited.assemble()
    assert sources == (source,)
    assert citations[0].source_ids == (source,)


def test_unavailable_requested_internal_source_is_written_as_an_explicit_document_gap():
    plan = ResearchPlan(goal='内部资料指南', dimensions=({'id': 'overview', 'objective': '概述'},))
    ledger = SourceLedger()
    research = ResearchState(plan, ledger)
    research.require_internal_source = True
    build = EditingBuildState(plan, ledger, require_internal_source=True, research_state=research)
    build.add_section('overview', [{
        'id': 'body', 'type': 'paragraph', 'props': {},
        'content': [{'type': 'text', 'text': '通用背景', 'styles': {}}], 'children': [],
    }])

    blocks, _, _ = build.assemble()
    texts = [part.get('text', '') for block in blocks for part in block.get('content', [])]
    assert '证据缺口' in texts
    assert any('本任务要求核验内部 Folio 来源' in text for text in texts)


def test_ordinary_explicit_public_research_can_finish_after_verified_read():
    from types import SimpleNamespace
    research = SimpleNamespace(require_external_source=True, stage='exploration',
                               external_source_next_action=lambda: None)
    deps = SimpleNamespace(research=research, allow_research_strategy=False, editing_build=None)
    answer = object()
    assert validate_explicit_public_source_run(deps, answer) is answer


def test_explicit_public_source_output_cannot_bypass_research_or_candidate_staging():
    plan = ResearchPlan(goal="内外资料指南", dimensions=({"id": "overview", "objective": "资料准备"},))
    ledger = SourceLedger()
    research = ResearchState(plan, ledger)
    research.require_external_source = True
    build = EditingBuildState(plan, ledger, require_external_source=True)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", research=research, edit_scope="create", editing_build=build,
    )
    answer = object()
    with pytest.raises(ModelRetry, match="public-source research is not finished"):
        validate_explicit_public_source_run(deps, answer)

    research.record_web_leads("web_search", "overview", "public-source-check", 0)
    research.synthesize("scope_exhausted")
    with pytest.raises(ModelRetry, match="required document section"):
        validate_explicit_public_source_run(deps, answer)
    build.add_section("overview", [{
        "id": "p1", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "正文", "styles": {}}],
    }])
    deps.new_page_draft_candidate = object()
    assert validate_explicit_public_source_run(deps, answer) is answer


def test_planned_editing_requires_complete_candidate_before_final_response():
    from folio.agent_runtime.core_adapter import validate_planned_editing_output
    plan = ResearchPlan(goal="整理资料", dimensions=({"id": "overview", "objective": "概览"},
                                                  {"id": "detail", "objective": "详情"}))
    ledger = SourceLedger()
    build = EditingBuildState(plan, ledger)
    deps = SimpleNamespace(editing_build=build, new_page_draft_candidate=None, proposal_candidates=[])
    answer = object()
    assert validate_planned_editing_output(deps, answer) is answer
    build.add_section("overview", [{"id": "p1", "type": "paragraph", "props": {}, "children": [],
                                   "content": [{"type": "text", "text": "正文", "styles": {}}]}])
    with pytest.raises(ModelRetry, match="required document section"):
        validate_planned_editing_output(deps, answer)
    build.add_section("detail", [{"id": "p2", "type": "paragraph", "props": {}, "children": [],
                                 "content": [{"type": "text", "text": "正文", "styles": {}}]}])
    with pytest.raises(ModelRetry, match="document candidate"):
        validate_planned_editing_output(deps, answer)
    deps.new_page_draft_candidate = object()
    assert validate_planned_editing_output(deps, answer) is answer


def test_structured_repair_retries_are_bounded_and_task_scoped():
    assert model_retry_limit(research_answer=False, planned_editing=False) == 1
    assert model_retry_limit(research_answer=True, planned_editing=False) == 3
    assert model_retry_limit(research_answer=False, planned_editing=True) == 3


def test_unavailable_requested_public_source_is_written_as_an_explicit_document_gap():
    plan = ResearchPlan(goal="外部资料指南", dimensions=({"id": "overview", "objective": "资料准备"},))
    build = EditingBuildState(plan, SourceLedger(), require_external_source=True)
    build.add_section("overview", [{
        "id": "p1", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "已核验的内部资料结论。", "styles": {}}],
    }])

    blocks, _, _ = build.assemble()
    texts = [part.get("text", "") for block in blocks for part in block.get("content", [])]
    assert "证据缺口" in texts
    assert any("本任务要求核验公开网页来源" in text for text in texts)


def test_planned_section_without_blocks_is_idempotent_for_an_already_staged_section():
    plan = ResearchPlan(goal="已完成章节", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    build = EditingBuildState(plan, ledger)
    build.add_section("overview", [{
        "id": "overview-block", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "已写好的章节"}], "children": [],
    }])
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=build,
    )

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "duplicate-attempt", "type": "paragraph", "props": {},
            "content": [{"type": "text", "text": "重复调用不得覆盖"}], "children": [],
        }],
    ))

    assert result["status"] == "section_already_staged"
    assert tuple(build.sections) == ("overview",)
    assert any(block["id"] == "overview-block" for block in build.sections["overview"].blocks)


def test_planned_section_missing_body_returns_one_bounded_core_correction():
    plan = ResearchPlan(goal="未完成章节", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    build = EditingBuildState(plan, ledger)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=build,
    )

    first = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview",
    ))
    assert first["status"] == "section_content_missing"
    assert "complete section" in first["reason"]
    with pytest.raises(ModelRetry, match="one correction"):
        asyncio.run(add_editing_document_section(
            SimpleNamespace(deps=deps), section_id="overview",
        ))

    assert tuple(build.sections) == ()


def test_planned_section_accepts_provider_document_title_alias():
    plan = ResearchPlan(goal="标题", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    block = {"id": "b1", "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": "正文"}], "children": []}

    asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), blocks=[block], document_title="标题",
    ))

    assert deps.editing_build.title == "标题"


def test_invalid_planned_section_returns_recoverable_status_without_partial_staging():
    plan = ResearchPlan(goal="引用校验", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    block = {"id": "b1", "type": "paragraph", "props": {}, "children": [],
             "content": [{"type": "folioCitation", "props": {
                 "documentCitationId": "cite-1", "displayLabel": "1",
             }}]}

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[block],
    ))

    assert result["status"] == "section_rejected"
    assert "one source mapping" in result["reason"]
    assert deps.editing_build.sections == {}


def test_planned_section_rejects_directory_only_source_as_a_document_citation():
    plan = ResearchPlan(goal="引用来源", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    browse_id = ledger.register_formal(
        origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page", evidence_eligible=False,
    )
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    label = "overview-c1"
    blocks = [{
        "id": "p1", "type": "paragraph", "props": {}, "children": [],
        "content": [
            {"type": "text", "text": "基于资料的结论。", "styles": {}},
            {"type": "folioCitation", "props": {"documentCitationId": label, "displayLabel": "[1]"}},
        ],
    }]

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=blocks,
        source_ids=[browse_id],
        document_citations=[PlannedSectionCitationInput(citation_id=label, source_ids=(browse_id,))],
    ))

    assert result["status"] == "section_rejected"
    assert "evidence-eligible content source" in result["reason"]
    assert deps.editing_build.sections == {}


def test_planned_section_rejects_browse_identity_even_after_exact_read():
    plan = ResearchPlan(goal="引用来源", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    page_id, revision_id = uuid4(), uuid4()
    browsed_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id,
        granularity="page", evidence_eligible=False,
    )
    read_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id,
        granularity="page", evidence_eligible=True,
    )
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    label = "overview-c1"
    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "overview-p1", "type": "paragraph", "props": {}, "children": [],
            "content": [
                {"type": "text", "text": "依据已读取的页面内容。", "styles": {}},
                {"type": "folioCitation", "props": {"documentCitationId": label, "displayLabel": "[1]"}},
            ],
        }],
        document_citations=[PlannedSectionCitationInput(citation_id=label, source_ids=(browsed_id,))],
    ))

    assert result["status"] == "section_rejected"
    assert "overview" not in deps.editing_build.sections


def test_planned_section_unknown_citation_source_returns_safe_correction_feedback():
    plan = ResearchPlan(goal="未知引用", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    label = "overview-c1"
    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "overview-p1", "type": "paragraph", "props": {}, "children": [],
            "content": [
                {"type": "text", "text": "依据资料。", "styles": {}},
                {"type": "folioCitation", "props": {"documentCitationId": label, "displayLabel": "[1]"}},
            ],
        }],
        document_citations=[PlannedSectionCitationInput(citation_id=label, source_ids=(uuid4(),))],
    ))

    assert result == {
        "status": "section_rejected",
        "reason": "A Citation source must come from this Run's actual tool results.",
    }
    assert deps.editing_build.sections == {}


def test_planned_section_renders_a_verified_mapping_when_model_omits_inline_anchor():
    plan = ResearchPlan(goal="补齐引用锚点", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    read_id = ledger.register_formal(
        origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page",
    )
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    label = "overview-c1"
    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "overview-p1", "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": "依据已读取的资料说明。", "styles": {}}],
        }],
        document_citations=[PlannedSectionCitationInput(citation_id=label, source_ids=(read_id,))],
    ))

    assert result["status"] == "section_staged"
    citation_nodes = [
        node for block in deps.editing_build.sections["overview"].blocks
        for node in block.get("content", ()) if node.get("type") == "folioCitation"
    ]
    assert len(citation_nodes) == 1
    assert citation_nodes[0]["props"]["displayLabel"] == "1"


def test_planned_section_rejects_browse_and_read_identity_mixture():
    plan = ResearchPlan(goal="合并同版来源", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    page_id, revision_id = uuid4(), uuid4()
    browsed_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id, granularity="page",
        evidence_eligible=False,
    )
    read_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id, granularity="page",
    )
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    label = "overview-c1"
    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "overview-p1", "type": "paragraph", "props": {}, "children": [],
            "content": [{
                "type": "folioCitation",
                "props": {"documentCitationId": label, "displayLabel": "1"},
            }],
        }],
        document_citations=[PlannedSectionCitationInput(
            citation_id=label, source_ids=(browsed_id, read_id),
        )],
    ))

    assert result["status"] == "section_rejected"
    assert "overview" not in deps.editing_build.sections


def test_safe_draft_validation_code_reports_duplicate_source_without_content():
    from pydantic import ValidationError
    from folio.document_citation_domain import DocumentCitation, DocumentCitationSource

    source = DocumentCitationSource(
        source_id=uuid4(), source_kind="internal", page_id=uuid4(), revision_id=uuid4(),
        granularity="page",
    )
    try:
        DocumentCitation(citation_id=uuid4(), sources=(source, source))
    except ValidationError as error:
        assert _safe_draft_validation_code(error) == "duplicate_citation_source"
    else:  # pragma: no cover - fixture must remain invalid
        raise AssertionError("duplicate Citation source must fail validation")


def test_last_required_section_cannot_close_before_required_public_citation_is_staged():
    from datetime import UTC, datetime

    plan = ResearchPlan(goal="要求公开引用", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    web_id = ledger.register_external(
        provider="test-provider", requested_url="https://example.org/a",
        final_url="https://example.org/a", title="Example", content_fingerprint="hash",
        fetched_at=datetime.now(UTC),
    )
    build = EditingBuildState(plan, ledger, require_external_source=True)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=build,
        web_sources={web_id: SimpleNamespace(text="A verified public fact.")},
    )

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "id": "overview-p1", "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": "A draft conclusion.", "styles": {}}],
        }],
    ))

    assert result["status"] == "section_rejected"
    assert "public source" in result["reason"]
    assert result["available_public_sources"] == [{
        "source_id": ledger.alias_for(web_id), "title": "Example", "url": "https://example.org/a",
    }]
    assert build.sections == {}


def test_planned_sections_remap_reused_block_ids_without_changing_citations():
    plan = ResearchPlan(
        goal="章节 ID 冲突",
        dimensions=({"id": "overview", "objective": "概述"},
                   {"id": "details", "objective": "细节"}),
    )
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )

    def add(section_id, text):
        return asyncio.run(add_editing_document_section(
            SimpleNamespace(deps=deps), section_id=section_id, blocks=[{
                "id": "p1", "type": "paragraph", "props": {}, "children": [],
                "content": [{"type": "text", "text": text, "styles": {}}],
            }],
        ))

    assert add("overview", "第一节")['status'] == "section_staged"
    assert add("details", "第二节")['status'] == "section_staged"
    overview_id = deps.editing_build.sections["overview"].blocks[-1]["id"]
    details_id = deps.editing_build.sections["details"].blocks[-1]["id"]
    assert overview_id != details_id


def test_missing_section_body_gets_one_structured_correction_before_core_retry():
    plan = ResearchPlan(goal="补齐章节正文", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    ctx = SimpleNamespace(deps=deps)

    first = asyncio.run(add_editing_document_section(ctx, section_id="overview", blocks=None))
    assert first["status"] == "section_content_missing"
    assert deps.editing_build.sections == {}
    with pytest.raises(ModelRetry, match="already received its one correction"):
        asyncio.run(add_editing_document_section(ctx, section_id="overview", blocks=None))


def test_external_quote_match_allows_only_whitespace_normalization_and_returns_source_excerpt():
    from folio.agent_runtime.tool_adapter import resolve_verbatim_web_quote

    source_text = "Python official\nException hierarchy is documented here."

    excerpt = resolve_verbatim_web_quote("Python official Exception hierarchy", source_text)

    assert excerpt == "Python official\nException hierarchy"
    assert excerpt in source_text
    assert resolve_verbatim_web_quote("python official Exception hierarchy", source_text) is None
    assert resolve_verbatim_web_quote("Python lists an exception hierarchy", source_text) is None


def test_planned_section_returns_safe_field_path_for_malformed_blocknote():
    plan = ResearchPlan(goal="结构修复", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[{
            "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": "PRIVATE_SENTINEL", "styles": {}}],
        }],
    ))

    assert result["status"] == "section_rejected"
    assert "id: missing" in result["reason"]
    assert "PRIVATE_SENTINEL" not in result["reason"]
    assert deps.editing_build.sections == {}


def test_model_citation_display_title_is_ignored_and_not_persisted():
    citation = DraftDocumentCitationInput(citation_id=uuid4(), source_id=uuid4(), title="Untrusted display hint")

    assert citation.model_dump(mode="json").get("title") is None
    assert len(citation.source_ids) == 1


def test_planned_new_page_candidate_cannot_bypass_section_builder():
    plan = ResearchPlan(goal="完整技术文档", dimensions=(
        {"id": "math", "objective": "解释公式"},
        {"id": "architecture", "objective": "说明架构"},
    ))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
        candidate_tool_ids=("create_page_draft_candidate",),
    )
    blocks = [{"id": "whole", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": "模型试图一次性提交全文", "styles": {}}], "children": []}]

    result = asyncio.run(finalize_planned_page_draft(SimpleNamespace(deps=deps), "技术文档"))

    assert result['status'] == 'sections_incomplete'
    assert result['missing_section_ids'] == ['math', 'architecture']
    assert deps.new_page_draft_candidate is None
    assert deps.editing_build.sections == {}
    with pytest.raises(ModelRetry, match="assembled from staged sections"):
        asyncio.run(create_page_draft_candidate(
            SimpleNamespace(deps=deps), "技术文档", blocks=blocks, source_ids=[],
        ))


def test_planned_existing_page_proposal_cannot_bypass_section_builder():
    plan = ResearchPlan(goal="重写技术文档", dimensions=(
        {"id": "design", "objective": "说明设计"},
        {"id": "limits", "objective": "说明限制"},
    ))
    ledger = SourceLedger()
    target_page_id, revision_id = uuid4(), uuid4()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="whole", editing_build=EditingBuildState(plan, ledger),
        candidate_tool_ids=("create_page_proposal_candidate",),
        editable_target=SimpleNamespace(anchor=None, page_id=target_page_id, revision_id=revision_id),
    )
    blocks = [{"id": "whole", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": "模型试图绕过分章节", "styles": {}}], "children": []}]

    with pytest.raises(ModelRetry, match="assembled from staged sections"):
        asyncio.run(create_page_proposal_candidate(
            SimpleNamespace(deps=deps), target_page_id, revision_id, blocks=blocks, source_ids=[],
        ))

    assert deps.proposal_candidates == []
    assert deps.editing_build.sections == {}


def test_planned_candidate_with_omitted_blocks_returns_missing_sections_without_retry():
    plan = ResearchPlan(goal="完整技术文档", dimensions=(
        {"id": "overview", "objective": "介绍方案"},
        {"id": "risks", "objective": "说明风险"},
    ))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
        candidate_tool_ids=("create_page_draft_candidate",),
    )

    result = asyncio.run(finalize_planned_page_draft(SimpleNamespace(deps=deps), "技术文档"))

    assert result == {"status": "sections_incomplete", "missing_section_ids": ["overview", "risks"]}
    assert deps.new_page_draft_candidate is None


def test_planned_finalizer_schemas_do_not_accept_model_supplied_document_or_target():
    from pydantic.json_schema import GenerateJsonSchema
    from pydantic_ai._function_schema import function_schema

    draft_schema = function_schema(finalize_planned_page_draft, GenerateJsonSchema,
                                   takes_ctx=True).json_schema
    proposal_schema = function_schema(finalize_planned_page_proposal, GenerateJsonSchema,
                                      takes_ctx=True).json_schema

    assert set(draft_schema["properties"]) == {"title"}
    assert set(proposal_schema.get("properties", {})) == set()


def test_planned_section_citation_labels_are_bound_to_server_ids_and_untrusted_url_is_ignored():
    run_id, source_id = uuid4(), uuid4()
    blocks = [{"id": "p1", "type": "paragraph", "props": {}, "children": [],
               "content": [{"type": "folioCitation", "props": {
                   "documentCitationId": "anchor-c1", "displayLabel": "1",
               }}]}]
    citations = [PlannedSectionCitationInput.model_validate({
        "anchor_key": "math-source", "source_id": str(source_id),
        "url": "https://untrusted.invalid/", "title": "Untrusted title",
    })]

    normalized_blocks, normalized_citations = _bind_planned_section_citations(
        run_id, "equation", blocks, citations,
    )

    from uuid import uuid5
    expected = uuid5(run_id, "section-citation:equation:0")
    assert normalized_blocks[0]["content"][0]["props"]["documentCitationId"] == str(expected)
    assert normalized_citations[0].citation_id == expected
    assert normalized_citations[0].source_ids == (source_id,)
    assert not hasattr(normalized_citations[0], "url")


@pytest.mark.parametrize("props", [
    {"citationId": "provider-anchor", "citationTitle": "Source 1"},
    {"document_citation_id": "provider-anchor", "citation_title": "Source 1"},
])
def test_planned_section_normalizes_deepseek_inline_citation_aliases(props):
    run_id, source_id = uuid4(), uuid4()
    blocks = [{"id": "p1", "type": "paragraph", "props": {}, "children": [],
               "content": [{"type": "folioCitation", "props": {
                   **props,
               }}]}]
    citation = PlannedSectionCitationInput.model_validate({
        "citation_id": "mapping-label", "source_ids": [str(source_id)],
    })

    normalized_blocks, normalized_citations = _bind_planned_section_citations(
        run_id, "overview", blocks, [citation],
    )

    from uuid import uuid5
    props = normalized_blocks[0]["content"][0]["props"]
    assert props["documentCitationId"] == str(uuid5(run_id, "section-citation:overview:0"))
    assert props["displayLabel"] == "Source 1"
    assert "citationId" not in props and "citationTitle" not in props
    assert normalized_citations[0].source_ids == (source_id,)


def test_planned_sections_keep_the_first_valid_document_title_without_retrying_later_sections():
    plan = ResearchPlan(goal="Stable title", dimensions=(
        {"id": "overview", "objective": "Overview"}, {"id": "details", "objective": "Details"},
    ))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )

    def paragraph(block_id):
        return {"id": block_id, "type": "paragraph", "props": {}, "children": [],
                "content": [{"type": "text", "text": block_id}]}

    asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[paragraph("p1")],
        title="Folio Technical Plan",
    ))
    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="details", blocks=[paragraph("p2")],
        title="Implementation Details",
    ))

    assert result["status"] == "section_staged"
    assert deps.editing_build.title == "Folio Technical Plan"
    assert tuple(deps.editing_build.sections) == ("overview", "details")


def test_planned_section_prefers_canonical_title_when_provider_sends_conflicting_aliases():
    plan = ResearchPlan(goal="Title aliases", dimensions=({"id": "overview", "objective": "Overview"},))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    block = {"id": "p1", "type": "paragraph", "props": {}, "children": [],
             "content": [{"type": "text", "text": "Complete section"}]}

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[block],
        title="Folio Main Title", document_title="Provider Section Heading",
    ))

    assert result["status"] == "section_staged"
    assert result["title_note"] == "The first accepted document title remains authoritative."
    assert deps.editing_build.title == "Folio Main Title"


def test_planned_section_citation_accepts_equal_legacy_and_canonical_labels():
    source_id = uuid4()
    citation = PlannedSectionCitationInput.model_validate({
        "citation_id": "anchor-c1", "anchor_key": "anchor-c1",
        "source_ids": [str(source_id)],
    })
    assert citation.citation_id == "anchor-c1"
    assert citation.source_ids == (source_id,)


def test_planned_section_citation_merges_single_and_multiple_source_fields():
    first, second = uuid4(), uuid4()
    citation = PlannedSectionCitationInput.model_validate({
        "citation_id": "anchor", "source_id": str(first), "source_ids": [str(second), str(first)],
    })
    assert citation.source_ids == (second, first)


def test_planned_section_normalizes_single_citation_alias_and_tracks_its_source():
    plan = ResearchPlan(goal="单引用章节", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    source_id = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(),
                                        granularity="page", evidence_eligible=True)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    block = {"id": "b1", "type": "paragraph", "props": {}, "children": [],
             "content": [{"type": "folioCitation", "props": {
                 "documentCitationId": "source-citation", "displayLabel": "1",
             }}]}

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), blocks=[block], citation_id="source-citation",
        source_ids=[source_id],
    ))

    assert result["status"] == "section_staged"
    staged = deps.editing_build.sections["overview"]
    assert staged.source_ids == (source_id,)
    assert staged.document_citations[0].source_ids == (source_id,)


def test_planned_section_ignores_redundant_top_level_labels_when_mapping_is_complete():
    plan = ResearchPlan(goal="多章节文档", dimensions=({"id": "overview", "objective": "概述"},))
    ledger = SourceLedger()
    source_id = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(),
                                        granularity="page", evidence_eligible=True)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", editing_build=EditingBuildState(plan, ledger),
    )
    block = {"id": "b1", "type": "paragraph", "props": {}, "children": [],
             "content": [{"type": "folioCitation", "props": {
                 "documentCitationId": "anchor-c1", "displayLabel": "1",
             }}]}

    result = asyncio.run(add_editing_document_section(
        SimpleNamespace(deps=deps), section_id="overview", blocks=[block],
        citation_id="anchor-c1", source_ids=[source_id],
        document_citations=[PlannedSectionCitationInput(
            citation_id="anchor-c1", source_ids=(source_id,),
        )],
    ))

    assert result["status"] == "section_staged"
    assert deps.editing_build.sections["overview"].source_ids == (source_id,)


def test_core_run_uses_native_cancellation_token(run_admission_db, monkeypatch):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    gateway, entered, release = RunToolGateway(service), Event(), Event()

    def delayed(*_args, **_kwargs):
        entered.set()
        release.wait(timeout=5)
        return ()

    monkeypatch.setattr(gateway, "browse", delayed)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, gateway, SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5))

    async def scenario():
        task = asyncio.create_task(core.run("test"))
        assert await asyncio.to_thread(entered.wait, 4)
        core.cancel()
        release.set()
        with pytest.raises(RunCancelled):
            await task

    asyncio.run(scenario())


def test_core_stops_when_heartbeat_loses_fence(run_admission_db, monkeypatch):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    gateway, entered, release = RunToolGateway(service), Event(), Event()

    def delayed(*_args, **_kwargs):
        entered.set()
        release.wait(timeout=5)
        return ()

    monkeypatch.setattr(gateway, "browse", delayed)
    def lost_after_tool_started(*_args, **_kwargs):
        entered.wait(timeout=4)
        return False

    monkeypatch.setattr(service, "heartbeat", lost_after_tool_started)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, gateway, SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5))
    core.heartbeat_seconds = 0.02

    async def scenario():
        task = asyncio.create_task(core.run("test"))
        assert await asyncio.to_thread(entered.wait, 4)
        try:
            with pytest.raises(RunCancelled):
                await asyncio.wait_for(task, timeout=4)
            assert core.fence_lost
        finally:
            release.set()

    asyncio.run(scenario())


def test_native_core_dispatches_exact_read_and_tracks_actual_formal_source(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="数据"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=make_blocks("formal content")))
    contexts = ContextApplicationService(engine)
    preview = contexts.preview_refresh(actor.owner_id, actor.workspace_id, context_id)
    contexts.refresh(actor.owner_id, actor.workspace_id, context_id, preview.expected_config_version, preview.fingerprint)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("read_page",))
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())

    def respond(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            return ModelResponse(parts=[TextPart(content="done")])
        return ModelResponse(parts=[ToolCallPart(tool_name="read_page", args={"page_id": str(page.id)})])

    model = FunctionModel(respond, model_name="test-function")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5))
    assert asyncio.run(core.run("read")).output == "done"
    assert len(deps.ledger.entries) == 1
    source = deps.ledger.evidence_candidate(deps.ledger.entries[0].source_id, retention_basis="cited")
    assert source.page_id == page.id and source.granularity == "page"


def test_proposal_automatically_binds_visible_metadata_without_creating_citations():
    page_id, revision_id = uuid4(), uuid4()
    metadata_page, metadata_revision = uuid4(), uuid4()
    ledger = SourceLedger()
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    ledger.register_formal(origin='tool', page_id=metadata_page, revision_id=metadata_revision,
                           granularity='page', evidence_eligible=False, metadata_only=True)
    class Gateway:
        def read_page(self, *_args, **_kwargs):
            return SimpleNamespace(page_id=page_id, revision_id=revision_id)
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=Gateway(), ledger=ledger,
        mode_id="editing", edit_scope="whole", candidate_tool_ids=('create_page_proposal_candidate',),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot='Target'))
    asyncio.run(create_page_proposal_candidate(SimpleNamespace(deps=deps), page_id, revision_id,
                                               make_blocks('draft')))
    candidate = deps.proposal_candidates[0]
    assert {(x.page_id, x.revision_id) for x in candidate.required_sources} == {
        (page_id, revision_id), (metadata_page, metadata_revision)}
    assert not candidate.document_citations


def test_evidence_tool_accepts_only_aliases_owned_by_this_run():
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    deps = ToolDependencies(actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        candidate_tool_ids=('create_evidence_candidate',))
    ctx = SimpleNamespace(deps=deps)
    result = asyncio.run(create_evidence_candidate(ctx, ledger.alias_for(source), 'cited'))
    assert result['status'] == 'candidate_saved_for_review'
    assert deps.evidence_candidates[0].page_id == ledger.entry(source).page_id
    foreign = SourceLedger()
    foreign_source = foreign.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    with pytest.raises(ModelRetry):
        asyncio.run(create_evidence_candidate(ctx, foreign.alias_for(foreign_source), 'cited'))
    metadata = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                      granularity='page', evidence_eligible=False)
    with pytest.raises(ModelRetry):
        asyncio.run(create_evidence_candidate(ctx, ledger.alias_for(metadata), 'cited'))


def test_candidate_tools_keep_records_run_local_and_reject_transient_derivations():
    page_id, revision_id = uuid4(), uuid4()
    ledger = SourceLedger()
    formal_source = ledger.register_formal(origin="tool", page_id=page_id, revision_id=revision_id,
                                           granularity="page")
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="whole", candidate_tool_ids=("create_evidence_candidate", "create_page_proposal_candidate"),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot="Target"),
    )
    ctx = SimpleNamespace(deps=deps)

    async def create_candidates():
        result = await create_evidence_candidate(ctx, formal_source, "cited")
        proposal = await create_page_proposal_candidate(
            ctx, page_id, revision_id, make_blocks("draft"),
            [formal_source], rationale="source-bound change",
        )
        return result, proposal

    class Gateway:
        def read_page(self, *_args, **_kwargs):
            return SimpleNamespace(page_id=page_id, revision_id=revision_id)

    deps.gateway = Gateway()
    evidence_result, proposal_result = asyncio.run(create_candidates())
    assert evidence_result["status"] == "candidate_saved_for_review"
    assert proposal_result["status"] == "proposal_saved_for_review"
    assert len(deps.evidence_candidates) == 1 and len(deps.proposal_candidates) == 1
    assert deps.proposal_candidates[0].base_revision_id == revision_id
    with pytest.raises(ModelRetry, match="already has a Page candidate"):
        asyncio.run(create_page_proposal_candidate(
            ctx, page_id, revision_id, make_blocks("second candidate"),
            [formal_source], rationale="must not create a competing draft",
        ))
    other_page, other_revision = uuid4(), uuid4()

    async def reject_readable_source_as_target():
        with pytest.raises(ModelRetry, match="separately frozen editable Page"):
            await create_page_proposal_candidate(
                ctx, other_page, other_revision, make_blocks("source is not writable"),
                [formal_source], rationale="must be rejected",
            )

    asyncio.run(reject_readable_source_as_target())
    with pytest.raises(ModelRetry, match="not valid Folio BlockNote"):
        asyncio.run(create_page_proposal_candidate(
            ctx, page_id, revision_id,
            [{"id": "plugin", "type": "unregisteredWidget", "props": {}, "content": [], "children": []}],
            [formal_source], rationale="must not persist",
        ))
    transient_source = ledger.register_nonretainable(source_class="transient", origin="user_input")
    unlocatable_source = ledger.register_formal(
        origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page",
        evidence_eligible=False,
    )
    external_source = ledger.register_external(
        provider="free-test", requested_url="https://example.org/source",
        final_url="https://example.org/source", title="Public source",
        content_fingerprint="a" * 64, fetched_at=datetime.now(UTC),
    )

    async def reject_transient():
        with pytest.raises(ModelRetry, match="eligible Folio Page sources"):
            await create_evidence_candidate(ctx, transient_source, "cited")
        with pytest.raises(ModelRetry, match="public web source"):
            await create_evidence_candidate(ctx, external_source, "cited")
        with pytest.raises(ModelRetry, match="no eligible durable locator"):
            await create_evidence_candidate(ctx, unlocatable_source, "cited")
        with pytest.raises(ValueError, match="non-retainable"):
            await create_page_proposal_candidate(
                ctx, page_id, revision_id, make_blocks("tainted"),
                [formal_source], rationale="must not persist",
            )

    asyncio.run(reject_transient())
    assert len(deps.evidence_candidates) == 1 and len(deps.proposal_candidates) == 1


def test_proposal_requires_frozen_target_body_not_just_reference_page():
    page_id, revision_id = uuid4(), uuid4()
    ledger = SourceLedger()
    ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    gateway = SimpleNamespace(read_page=lambda *_args, **_kwargs:
                              SimpleNamespace(page_id=page_id, revision_id=revision_id))
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=gateway, ledger=ledger,
        mode_id="editing", edit_scope="whole", candidate_tool_ids=('create_page_proposal_candidate',),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot='Target'))
    with pytest.raises(ModelRetry, match='read.*target'):
        asyncio.run(create_page_proposal_candidate(SimpleNamespace(deps=deps), page_id, revision_id,
                                                   make_blocks('reference is not target')))
    assert not deps.proposal_candidates
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=uuid4(), granularity='page')
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page',
                           metadata_only=True, evidence_eligible=False)
    with pytest.raises(ModelRetry, match='read.*target'):
        asyncio.run(create_page_proposal_candidate(SimpleNamespace(deps=deps), page_id, revision_id,
                                                   make_blocks('metadata is not target body')))
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    result = asyncio.run(create_page_proposal_candidate(SimpleNamespace(deps=deps), page_id, revision_id,
                                                        make_blocks('uses frozen target')))
    assert result['status'] == 'proposal_saved_for_review'


def test_proposal_uses_server_verified_editable_target_when_model_omits_source_ids():
    page_id, revision_id = uuid4(), uuid4()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=SourceLedger(),
        mode_id="editing", edit_scope="whole", candidate_tool_ids=("create_page_proposal_candidate",),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot="Target"),
    )

    class Gateway:
        def read_page(self, *_args, **_kwargs):
            return SimpleNamespace(page_id=page_id, revision_id=revision_id)

    deps.gateway = Gateway()
    deps.ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    result = asyncio.run(create_page_proposal_candidate(
        SimpleNamespace(deps=deps), page_id, revision_id, make_blocks("grounded on frozen target"),
        rationale="the target is the server-verified basis",
    ))

    assert result["status"] == "proposal_saved_for_review"
    assert len(deps.proposal_candidates) == 1
    assert [(item.page_id, item.revision_id) for item in deps.proposal_candidates[0].required_sources] == [
        (page_id, revision_id),
    ]
    assert deps.proposal_candidates[0].base_revision_id == revision_id


def test_page_draft_citation_mapping_error_is_actionable_without_echoing_candidate_body():
    page_id, revision_id, source_id = uuid4(), uuid4(), uuid4()
    ledger = SourceLedger()
    source_id = ledger.register_formal(origin="tool", page_id=page_id, revision_id=revision_id,
                                       granularity="page")
    anchor_id = uuid4()
    mapping_id = uuid4()
    blocks = [{
        "id": "draft-body", "type": "paragraph", "props": {}, "children": [],
        "content": [
            {"type": "text", "text": "PRIVATE_SYNTHETIC_SENTINEL", "styles": {}},
            {"type": "folioCitation", "props": {"documentCitationId": str(anchor_id),
                                                     "displayLabel": "[1]"}},
        ],
    }]
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", candidate_tool_ids=("create_page_draft_candidate",),
    )
    citation = DraftDocumentCitationInput(citation_id=mapping_id, source_ids=(source_id,))

    # Providers sometimes emit a singular source key for a one-source citation;
    # the tool contract should normalize it without weakening ledger validation.
    assert DraftDocumentCitationInput(
        citation_id=uuid4(), source_id=source_id,
    ).source_ids == (source_id,)

    with pytest.raises(ModelRetry) as raised:
        asyncio.run(create_page_draft_candidate(
            SimpleNamespace(deps=deps), "草稿", blocks=blocks, source_ids=[source_id],
            document_citations=[citation],
        ))

    assert "citation_id" in str(raised.value) and "documentCitationId" in str(raised.value)
    assert "input_value" not in str(raised.value)
    assert "PRIVATE_SYNTHETIC_SENTINEL" not in str(raised.value)
    assert deps.new_page_draft_candidate is None


def test_page_draft_provenance_covers_readable_sources_but_excludes_browse_only_leads():
    page_id, revision_id = uuid4(), uuid4()
    supporting_page_id, supporting_revision_id = uuid4(), uuid4()
    ledger = SourceLedger()
    browse_only_id = ledger.register_formal(
        origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page",
        evidence_eligible=False,
    )
    read_source_id = ledger.register_formal(
        origin="tool", page_id=page_id, revision_id=revision_id, granularity="page",
    )
    uncited_read_source_id = ledger.register_formal(
        origin="tool", page_id=supporting_page_id, revision_id=supporting_revision_id, granularity="page",
    )
    citation_id = uuid4()
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=ledger,
        mode_id="editing", edit_scope="create", candidate_tool_ids=("create_page_draft_candidate",),
    )
    blocks = [{
        "id": "used-source", "type": "paragraph", "props": {}, "children": [],
        "content": [
            {"type": "text", "text": "The read source supports this statement.", "styles": {}},
            {"type": "folioCitation", "props": {"documentCitationId": str(citation_id),
                                                     "displayLabel": "[1]"}},
        ],
    }]
    citation = DraftDocumentCitationInput(citation_id=citation_id, source_ids=(read_source_id,))

    result = asyncio.run(create_page_draft_candidate(
        SimpleNamespace(deps=deps), "Grounded draft", blocks=blocks,
        source_ids=[read_source_id], document_citations=[citation],
    ))

    assert result["status"] == "new_page_draft_saved_for_review"
    assert {(item.page_id, item.revision_id) for item in deps.new_page_draft_candidate.formal_sources} == {
        (page_id, revision_id), (supporting_page_id, supporting_revision_id),
    }
    # Citation 映射只包含模型明确引用的来源；普通目录浏览不是正文证据。
    assert browse_only_id not in {item.source_id for citation in deps.new_page_draft_candidate.document_citations
                                   for item in citation.sources}
    assert uncited_read_source_id not in {item.source_id for citation in deps.new_page_draft_candidate.document_citations
                                          for item in citation.sources}


def test_apply_frozen_edit_creates_only_an_in_memory_proposal_for_the_locked_selection():
    page_id, revision_id = uuid4(), uuid4()
    source_text = "前原文后"
    block = {"id": "edit-block", "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": source_text, "styles": {}}], "children": []}
    anchor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(
        TextAnchorSegment(block_path=(0,), block_id="edit-block", text_path=("content", 0, "text"),
                          start_cp=1, end_cp=3, expected_text="原文",
                          expected_hash=sha256("原文".encode("utf-8")).hexdigest()),
    ))
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=None, ledger=SourceLedger(),
        mode_id="editing", edit_scope="selection", candidate_tool_ids=("apply_frozen_edit",),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot="Target", anchor=anchor),
    )
    deps.gateway = SimpleNamespace(read_page=lambda *_args, **_kwargs: SimpleNamespace(
        page_id=page_id, revision_id=revision_id, blocks=[block],
    ))

    result = asyncio.run(apply_frozen_edit(SimpleNamespace(deps=deps), "replace_text", replacement_text="新文本"))

    assert result["status"] == "proposal_saved_for_review"
    assert block["content"][0]["text"] == source_text
    assert len(deps.proposal_candidates) == 1
    candidate = deps.proposal_candidates[0]
    assert candidate.target_page_id == page_id and candidate.base_revision_id == revision_id
    assert candidate.blocks[0].content[0]["text"] == "前新文本后"
    assert candidate.required_sources[0].page_id == page_id
    target, = deps.ledger.entries
    assert target.revision_id == revision_id
    assert deps.ledger.citable_formal_source(target.source_id) is None

    stale_block = {**block, "content": [{"type": "text", "text": "前改过了后", "styles": {}}]}
    deps.gateway = SimpleNamespace(read_page=lambda *_args, **_kwargs: SimpleNamespace(
        page_id=page_id, revision_id=revision_id, blocks=[stale_block],
    ))
    deps.proposal_candidates.clear()
    with pytest.raises(ModelRetry, match="frozen selection could not be applied"):
        asyncio.run(apply_frozen_edit(SimpleNamespace(deps=deps), "replace_text", replacement_text="must not overwrite"))
    assert deps.proposal_candidates == []
    assert stale_block["content"][0]["text"] == "前改过了后"


def test_exact_local_edit_preserves_unmodified_blocks_and_rejects_ambiguous_text():
    from folio.agent_runtime.tool_adapter import replace_exact_page_text
    page_id, revision_id = uuid4(), uuid4()
    blocks = [
        {'id': 'p', 'type': 'paragraph', 'props': {'textAlignment': 'center'},
         'content': [{'type': 'text', 'text': '😀原句保留', 'styles': {'bold': True}},
                     {'type': 'folioCitation', 'props': {'documentCitationId': str(uuid4()),
                                                          'displayLabel': '[1]'}}],
         'children': [{'id': 'child', 'type': 'paragraph', 'props': {},
                       'content': [{'type': 'text', 'text': '嵌套正文', 'styles': {}}], 'children': []}]},
        {'id': 'code', 'type': 'codeBlock', 'props': {'language': 'python'},
         'content': [{'type': 'text', 'text': 'print(1)\n', 'styles': {}}], 'children': []},
    ]
    ledger = SourceLedger()
    ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, ledger=ledger,
        gateway=SimpleNamespace(read_page=lambda *_a, **_kw: SimpleNamespace(
            page_id=page_id, revision_id=revision_id, blocks=blocks)),
        mode_id='editing',
        edit_scope="page_local", candidate_tool_ids=('replace_exact_page_text',),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot='Target'))
    result = asyncio.run(replace_exact_page_text(SimpleNamespace(deps=deps), '原句', '新句'))
    assert result['status'] == 'proposal_saved_for_review'
    candidate = [block.model_dump(mode='json', exclude_unset=True) for block in deps.proposal_candidates[0].blocks]
    assert candidate[0]['id'] == 'p' and candidate[0]['props'] == blocks[0]['props']
    assert candidate[0]['content'][0] == {'type': 'text', 'text': '😀新句保留', 'styles': {'bold': True}}
    assert candidate[0]['content'][1] == blocks[0]['content'][1]
    assert candidate[0]['children'] == blocks[0]['children']
    assert candidate[1] == blocks[1]
    assert blocks[0]['content'][0]['text'] == '😀原句保留'
    deps.proposal_candidates.clear()
    with pytest.raises(ModelRetry, match='unique'):
        asyncio.run(replace_exact_page_text(SimpleNamespace(deps=deps), '不存在', 'x'))
    assert not deps.proposal_candidates
    blocks[1]['content'][0]['text'] = '原句\n'
    with pytest.raises(ModelRetry, match='unique'):
        asyncio.run(replace_exact_page_text(SimpleNamespace(deps=deps), '原句', 'x'))
    assert not deps.proposal_candidates
    deps.mode_id = 'research'
    with pytest.raises(PermissionError):
        asyncio.run(replace_exact_page_text(SimpleNamespace(deps=deps), '嵌套正文', 'x'))


def test_core_exposes_and_executes_unique_local_edit_for_editing_mode():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{'id': 'p', 'type': 'paragraph', 'props': {},
               'content': [{'type': 'text', 'text': '原句', 'styles': {}}], 'children': []}]
    ledger = SourceLedger()
    ledger.register_formal(origin='focus', page_id=page_id, revision_id=revision_id, granularity='page')
    class Gateway:
        runs = SimpleNamespace(heartbeat=lambda *_args, **_kwargs: True)
        def read_page(self, *_args, **_kwargs):
            return SimpleNamespace(page_id=page_id, revision_id=revision_id, blocks=blocks)
        def revalidate_sources(self, *_args, **_kwargs): pass
    deps = ToolDependencies(actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()),
                            context_id=uuid4(), session_id=uuid4(), run_id=uuid4(), fence=1,
                            gateway=Gateway(), ledger=ledger, mode_id='editing',
                            edit_scope="page_local", candidate_tool_ids=('replace_exact_page_text',),
                            editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                                                 revision_number=1, title_snapshot='Target'))
    calls = 0
    def respond(_messages, _info):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name='replace_exact_page_text',
                args={'original_text': '原句', 'replacement_text': '新句'})])
        return ModelResponse(parts=[TextPart(content='提案待审核')])
    model = FunctionModel(respond, model_name='local-edit-test')
    core = CoreRun(model, policy=SearchPolicy(mode_id='editing', scope_mode='disabled',
                                             keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [10, 10]),
                   budget=RequestBudget(100, 10, 5), allow_candidates=True,
                   candidate_tool_ids=('replace_exact_page_text',))
    assert asyncio.run(core.run('改写这句话')).output == '提案待审核'
    assert deps.proposal_candidates[0].blocks[0].content[0]['text'] == '新句'


def test_local_edit_uses_real_frozen_revision_and_gateway(run_admission_db):
    from folio.agent_runtime.tool_adapter import read_page, replace_exact_page_text
    engine, actor, context_id, session_id, runs = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='目标'))
    blocks = [{'id': 'p', 'type': 'paragraph', 'props': {'textAlignment': 'center'},
               'content': [{'type': 'text', 'text': '原句🙂', 'styles': {'bold': True}}], 'children': []},
              {'id': 'code', 'type': 'codeBlock', 'props': {'language': 'python'},
               'content': [{'type': 'text', 'text': 'print(1)\n', 'styles': {}}], 'children': []}]
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=blocks))
    runs.sessions.set_mode(actor, context_id, session_id, expected_config_version=1, mode_id='editing')
    admitted = runs.admit(actor, context_id, session_id, uuid4(), capability_ids=('read_page',),
                          editable_target_page_id=page.id)
    start_run(runs, actor, context_id, session_id, admitted.run_id)
    deps = ToolDependencies(actor, context_id, session_id, admitted.run_id, 1,
                            RunToolGateway(runs), SourceLedger(), mode_id='editing',
                            edit_scope="page_local", candidate_tool_ids=('replace_exact_page_text',),
                            editable_target=admitted.basis.editable_target)
    ctx = SimpleNamespace(deps=deps)
    result = asyncio.run(read_page(ctx, page.id))
    assert result['revision_id'] == str(admitted.basis.editable_target.revision_id)
    assert asyncio.run(replace_exact_page_text(ctx, '原句', '新句'))['status'] == 'proposal_saved_for_review'
    candidate = [block.model_dump(mode='json', exclude_unset=True) for block in deps.proposal_candidates[0].blocks]
    assert candidate[1] == blocks[1]
    assert candidate[0]['id'] == 'p' and candidate[0]['props'] == blocks[0]['props']
    assert candidate[0]['content'][0]['text'] == '新句🙂'
    assert tree.read_page(actor.owner_id, actor.workspace_id, page.id).blocks == blocks


def test_editing_gateway_rejects_page_created_outside_frozen_run(run_admission_db):
    from folio.agent_runtime.tool_adapter import read_page
    from folio.run_tool_gateway import SourceUnavailable

    engine, actor, context_id, session_id, runs = run_admission_db
    tree = KnowledgeTreeService(engine)
    target = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='目标'))
    runs.sessions.set_mode(actor, context_id, session_id, expected_config_version=1, mode_id='editing')
    admitted = runs.admit(actor, context_id, session_id, uuid4(), capability_ids=('read_page',),
                          editable_target_page_id=target.id)
    start_run(runs, actor, context_id, session_id, admitted.run_id)
    # 运行冻结后新增的页面不属于冻结范围，也不是编辑目标。
    outside = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='新页面'))
    deps = ToolDependencies(actor, context_id, session_id, admitted.run_id, 1,
                            RunToolGateway(runs), SourceLedger(), mode_id='editing',
                            editable_target=admitted.basis.editable_target)
    ctx = SimpleNamespace(deps=deps)
    result = asyncio.run(read_page(ctx, target.id))
    assert result['revision_id'] == str(admitted.basis.editable_target.revision_id)
    with pytest.raises(SourceUnavailable):
        asyncio.run(read_page(ctx, outside.id))


def test_core_registers_selection_tool_only_for_explicit_editing_run():
    page_id, revision_id = uuid4(), uuid4()
    text = "原文"
    block = {"id": "selected", "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": text, "styles": {}}], "children": []}
    segment = TextAnchorSegment(
        block_path=(0,), block_id="selected", text_path=("content", 0, "text"),
        start_cp=0, end_cp=len(text), expected_text=text,
        expected_hash=sha256(text.encode("utf-8")).hexdigest(),
    )
    anchor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(segment,))

    class Gateway:
        runs = SimpleNamespace(heartbeat=lambda *_args, **_kwargs: True)

        def read_page(self, *_args, **_kwargs):
            return SimpleNamespace(page_id=page_id, revision_id=revision_id, blocks=[block])

        def revalidate_sources(self, *_args, **_kwargs):
            return None

    deps = ToolDependencies(
        actor=SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), context_id=uuid4(),
        session_id=uuid4(), run_id=uuid4(), fence=1, gateway=Gateway(), ledger=SourceLedger(),
        mode_id="editing", edit_scope="selection", candidate_tool_ids=("apply_frozen_edit",),
        editable_target=FrozenEditableTarget(page_id=page_id, revision_id=revision_id,
                                             revision_number=1, title_snapshot="Target", anchor=anchor),
    )
    source = deps.ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
                                          granularity='page')
    calls = 0

    def respond(messages, _info):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name="apply_frozen_edit", args={
                "operation_kind": "replace_text", "replacement_text": "替换",
                "source_ids": [deps.ledger.alias_for(source)],
            })])
        return ModelResponse(parts=[TextPart(content="已准备修改提案")])

    model = FunctionModel(respond, model_name="selection-edit-test")
    policy = SearchPolicy(mode_id="editing", scope_mode="disabled",
                          keyword_enabled=False, semantic_enabled=False)
    core = CoreRun(model, policy=policy, deps=deps, counter=DeterministicCounter(model, [10, 10]),
                   budget=RequestBudget(100, 10, 5), allow_candidates=True,
                   candidate_tool_ids=("apply_frozen_edit",))
    result = asyncio.run(core.run("替换所选内容"))
    assert result.output == "已准备修改提案"
    assert block["content"][0]["text"] == text
    assert len(deps.proposal_candidates) == 1
