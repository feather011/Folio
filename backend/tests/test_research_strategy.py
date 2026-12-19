from uuid import uuid4

import pytest

from folio.agent_runtime.research_strategy import ResearchState, DimensionAssessment, ResearchAnswer
from folio.agent_runtime.research_plans import ResearchPlan
from folio.agent_runtime.source_ledger import SourceLedger


def setup_state():
    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='比较成本', dimensions=[{'id': 'cost', 'objective': '成本'}]), ledger)
    return ledger, state


def test_first_body_read_after_discovery_counts_as_new_progress():
    ledger, state = setup_state()
    page_id, revision_id = uuid4(), uuid4()
    discovered = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
        granularity='page', evidence_eligible=False, metadata_only=True)
    read = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
        granularity='page')
    state.record('browse', 'cost', 'browse', [discovered])
    state.record('read', 'cost', 'read', [read])
    assert state.operations[-1]['new_sources'] == 1


def test_omitted_body_does_not_consume_first_delivered_read():
    ledger, state = setup_state()
    page_id, revision_id = uuid4(), uuid4()
    discovery = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
        granularity='page', evidence_eligible=False, metadata_only=True)
    omitted = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    delivered = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    repeated = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id, granularity='page')
    state.record('browse', 'cost', 'browse', [discovery])
    state.record('read', 'cost', 'omitted', [omitted], delivered=False)
    assert state.operations[-1]['new_sources'] == 0
    state.record('read', 'cost', 'delivered', [delivered])
    assert state.operations[-1]['new_sources'] == 1
    state.record('read', 'cost', 'repeated', [repeated])
    assert state.operations[-1]['new_sources'] == 0


def test_distinct_evidence_locators_are_separate_progress():
    from folio.evidence_domain import EvidenceSpan
    ledger, state = setup_state()
    page_id, revision_id = uuid4(), uuid4()
    def fragment(start):
        return ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
            granularity='fragment', spans=(EvidenceSpan(block_id='one', block_path=(0,),
                text_path=('text',), start_cp=start, end_cp=start + 1, fragment_hash='a' * 64),))
    state.record('semantic', 'cost', 'one', [fragment(0)])
    state.record('semantic', 'cost', 'two', [fragment(1)])
    assert state.operations[-1]['new_sources'] == 1
    state.record('semantic', 'cost', 'repeat', [fragment(1)])
    assert state.operations[-1]['new_sources'] == 0


def test_omitted_search_result_cannot_force_read_of_hidden_page():
    ledger, state = setup_state()
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords',)
    hidden = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='page', evidence_eligible=False)
    state.record('keyword', 'cost', 'hidden', [hidden], delivered=False, discovery_delivered=False)
    assert not state.required_internal_page_ids
    assert state.forced_internal_tool != 'read_page'


def test_single_assessment_source_is_normalized_but_unknown_identity_is_rejected():
    _, state = setup_state()
    assessment = DimensionAssessment(dimension_id='cost', status='covered', source_ids='forged-source',
                                     relevance='相关', quality='合成资料', consistency='无冲突')
    assert assessment.source_ids == ('forged-source',)
    with pytest.raises(ValueError):
        state.assess(assessment)


def test_deepseek_research_synthesis_receives_explicit_reasoning_setting():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import DeepSeekResponsesCounter, RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.stage = 'synthesis'
    state.validate_output = lambda answer: answer
    settings_seen = []
    def respond(_messages, info):
        settings_seen.append(info.model_settings)
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name,
            args={'text': 'answer', 'outcome': 'partial'})])
    model = FunctionModel(respond, model_name='test-deepseek')
    class Counter(DeepSeekResponsesCounter):
        def __init__(self):
            self.model = model
            self.validated_model_id = model.model_name
            self.invalidated = False
        async def count(self, *_args):
            return 1
        def verify_reported_usage(self, *_args, **_kwargs):
            pass
    gateway = SimpleNamespace(revalidate_sources=lambda *_args, **_kwargs: None)
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(),
                            uuid4(), 1, gateway, ledger, research=state, validate_research_answer=True)
    core = CoreRun(model, policy=SearchPolicy(mode_id='research', scope_mode='disabled',
                       keyword_enabled=False, semantic_enabled=False), deps=deps,
                   counter=Counter(), budget=RequestBudget(100, 10, 5), output_type=ResearchAnswer)
    asyncio.run(core.agent.run('question', deps=deps, usage_limits=core.limits))
    assert settings_seen[-1]['openai_reasoning_effort'] == 'none'
    assert settings_seen[-1]['max_tokens'] == 10


def test_state_rejects_fabricated_operation_and_unassessed_completion():
    ledger, state = setup_state()
    with pytest.raises(ValueError):
        state.assess(DimensionAssessment(dimension_id='cost', status='covered', source_ids=[uuid4()],
                                        relevance='相关', quality='合成资料', consistency='无冲突'))
    with pytest.raises(ValueError):
        state.synthesize('sufficient_evidence')


def test_actual_evidence_assessment_stops_search_and_gates_output():
    ledger, state = setup_state()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('read', 'cost', 'read-one', [source])
    state.assess(DimensionAssessment(dimension_id='cost', status='covered', source_ids=[source],
                                    relevance='直接回答成本', quality='来自确切正文', consistency='无冲突'))
    state.synthesize('sufficient_evidence')
    with pytest.raises(ValueError):
        state.before_operation('cost', 'keyword', '更多查询')
    with pytest.raises(ValueError):
        state.validate_output(ResearchAnswer(text='结论', outcome='partial', gaps=[]))


def test_verified_web_read_sources_can_support_assessment_and_conflict():
    from datetime import UTC, datetime

    ledger, state = setup_state()
    first = ledger.register_external(provider='tavily', requested_url='https://one.example/a',
        final_url='https://one.example/a', title='观点 A', content_fingerprint='a' * 64,
        fetched_at=datetime.now(UTC))
    second = ledger.register_external(provider='exa', requested_url='https://two.example/b',
        final_url='https://two.example/b', title='观点 B', content_fingerprint='b' * 64,
        fetched_at=datetime.now(UTC))
    # Search leads alone do not become sources; only IDs emitted by successful
    # Web Read operations are eligible for dimension assessment and citations.
    state.record_web_leads('web_search', 'cost', 'query-one', 2)
    state.record_web_leads('web_read', 'cost', 'read-one', 1, source_ids=(first,))
    state.record_web_leads('web_read', 'cost', 'read-two', 1, source_ids=(second,))
    state.assess(DimensionAssessment(dimension_id='cost', status='conflicted',
        source_ids=[first, second], conflict_sources=[first, second], relevance='互相矛盾',
        quality='两个已读取的公开网页', consistency='来源观点不一致'))
    state.synthesize('sufficient_evidence')
    answer = ResearchAnswer(text='两个公开来源对该问题有不同结论。', outcome='complete', citations=[{
        'anchor_key': 'conflict', 'offset_cp': 0, 'source_ids': [first, second],
        'external_quotes': [{'source_id': first, 'quote': '观点 A 原文'},
                            {'source_id': second, 'quote': '观点 B 原文'}],
    }])
    assert state.validate_output(answer).outcome == 'complete'


def test_unread_web_lead_cannot_support_a_dimension():
    ledger, state = setup_state()
    lead = ledger.register_nonretainable(source_class='external_lead', origin='tool')
    state.record_web_leads('web_search', 'cost', 'query', 1)
    with pytest.raises(ValueError, match='Assessment contains a source'):
        state.assess(DimensionAssessment(dimension_id='cost', status='covered', source_ids=[lead],
            relevance='相关', quality='只有搜索摘要', consistency='未知'))


def test_no_new_evidence_soft_stop_preserves_explicit_gap():
    _, state = setup_state()
    state.record('keyword', 'cost', 'one', [])
    state.record('keyword', 'cost', 'two', [])
    state.assess(DimensionAssessment(dimension_id='cost', status='unsupported', gap='知识库没有成本数据',
                                    relevance='未命中', quality='没有资料', consistency='未知'))
    state.synthesize('no_new_sources')
    state.validate_output(ResearchAnswer(text='资料不足', outcome='partial', gaps=['知识库没有成本数据']))


def test_planned_research_reserves_public_read_before_freezing_to_synthesis():
    _, state = setup_state()
    state.require_external_source = True
    state.record_web_leads('web_search', 'cost', 'public-query', 2)
    state.request_count = state.max_exploration_requests
    state.stop_before_next_request = 'exploration_budget'

    state.prepare_next_model_request()

    assert state.stage == 'exploration'
    assert state.forced_external_action == 'read'
    assert state.stop_before_next_request == 'exploration_budget'


def test_explicit_public_source_starts_with_search_before_context_growth():
    _, state = setup_state()
    state.require_external_source = True

    state.prepare_next_model_request()

    assert state.stage == 'exploration'
    assert state.forced_external_action == 'search'


def test_explicit_public_source_run_initially_exposes_only_search_tool():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    _, state = setup_state()
    state.require_external_source = True
    model = TestModel(call_tools=[], custom_output_text='continue')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False), editing_mode=True, web_enabled=True,
    )])

    asyncio.run(agent.run('continue', deps=SimpleNamespace(research=state, editing_build=None)))

    assert state.forced_external_action == 'search'
    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'web_search'}
    assert state.model_settings_for_request({})['tool_choice'] == ['web_search']


def test_explicit_public_source_sequence_resets_forced_action_and_preserves_stop():
    _, state = setup_state()
    state.require_external_source = True
    state.stop_before_next_request = 'exploration_budget'
    state.request_count = state.max_exploration_requests

    state.prepare_next_model_request()
    assert state.forced_external_action == 'search'
    state.record_web_leads('web_search', 'cost', 'public-query', 2)
    assert state.forced_external_action == 'read'

    state.prepare_next_model_request()
    assert state.stage == 'exploration'
    assert state.forced_external_action == 'read'
    for attempt in range(3):
        url = f'https://public.example/{attempt}'
        _, read_key = state.before_operation('cost', 'web_read', url)
        state.record_web_leads('web_read', 'cost', read_key, 0)
        if attempt < 2:
            state.prepare_next_model_request()
            assert state.stage == 'exploration'
            assert state.forced_external_action == 'read'

    state.prepare_next_model_request()
    assert state.stage == 'synthesis'
    assert state.stop_reason == 'exploration_budget'


def test_repeated_failed_web_read_returns_recoverable_status_without_model_retry():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import web_read

    ledger, state = setup_state()
    url = 'https://example.org/guide'
    _, key = state.before_operation('cost', 'web_read', url)
    state.record_web_leads('web_read', 'cost', key, 0)
    state.check_tool_result = lambda _ctx, value: asyncio.sleep(0, result=value)
    provider_calls = []

    class Reader:
        async def read(self, _url):
            provider_calls.append(_url)
            raise AssertionError('A duplicate failed URL must not trigger another network request.')

    deps = SimpleNamespace(research=state, web_enabled=True, web_reader=Reader(), ledger=ledger,
                           web_sources={}, web_candidates={})
    result = asyncio.run(web_read(SimpleNamespace(deps=deps), target=url, dimension_id='cost'))

    assert result['status'] == 'already_attempted'
    assert not provider_calls


def test_budget_transition_exposes_only_the_reserved_public_read_tool():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.require_external_source = True
    state.record_web_leads('web_search', 'cost', 'public-query', 2)
    state.request_count = state.max_exploration_requests
    state.stop_before_next_request = 'exploration_budget'
    deps = SimpleNamespace(research=state, editing_build=None)
    model = TestModel(call_tools=[], custom_output_text='continue')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False), editing_mode=True, web_enabled=True,
    )])

    asyncio.run(agent.run('continue', deps=deps))

    assert state.stage == 'exploration'
    assert state.forced_external_action == 'read'
    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'web_read'}
    assert state.model_settings_for_request({})['tool_choice'] == ['web_read']


def test_explicit_public_source_request_requires_a_verified_read_or_reports_the_gap():
    from datetime import UTC, datetime

    from folio.agent_runtime.research_plans import explicitly_requests_public_sources

    prompt = '请结合团队笔记和至少一篇权威公开网页写指南。'
    assert explicitly_requests_public_sources(prompt)
    assert explicitly_requests_public_sources('请结合团队资料和 Python 官方教程中的公开内容写指南。')
    assert explicitly_requests_public_sources('请参考 Python 官方异常处理教程。')
    assert explicitly_requests_public_sources('请参考权威网站中的公开资料。')
    assert not explicitly_requests_public_sources('请润色这段文字，保持语义不变。')

    ledger, state = setup_state()
    state.require_external_source = True
    assert state.external_source_next_action() == 'search'
    state.record_web_leads('web_search', 'cost', 'query-one', 2)
    assert state.external_source_next_action() == 'read'

    web_source = ledger.register_external(provider='exa', requested_url='https://public.example/a',
        final_url='https://public.example/a', title='公开资料', content_fingerprint='c' * 64,
        fetched_at=datetime.now(UTC))
    state.record_web_leads('web_read', 'cost', 'read-one', 1, source_ids=(web_source,))
    assert state.external_source_next_action() is None
    assert state.has_verified_external_source


def test_explicit_internal_source_request_is_detected_without_matching_editing_language():
    from folio.agent_runtime.research_plans import explicitly_requests_internal_sources

    assert explicitly_requests_internal_sources(
        '请结合团队内部笔记与 Python 官方教程中的公开内容写一份入门指南。',
    )
    assert explicitly_requests_internal_sources(
        '请结合团队内部关于页面保存、索引更新与冲突处理的笔记。',
    )
    assert explicitly_requests_internal_sources('请参考 Folio 知识库中的团队资料。')
    assert not explicitly_requests_internal_sources('请润色这段文字，保留原意。')


def test_required_internal_search_reads_a_result_then_marks_the_source_verified():
    ledger, state = setup_state()
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords', 'search_semantic')

    state.prepare_next_model_request()
    assert state.forced_internal_tool == 'search_keywords'

    page_id, revision_id = uuid4(), uuid4()
    search_source = ledger.register_formal(
        origin='tool', page_id=page_id, revision_id=revision_id,
        granularity='page', evidence_eligible=False,
    )
    state.record('keyword', 'cost', 'internal-search', [search_source])
    assert state.forced_internal_tool == 'read_page'
    assert not state.has_verified_internal_source

    read_source = ledger.register_formal(
        origin='tool', page_id=page_id, revision_id=revision_id,
        granularity='page', evidence_eligible=True,
    )
    state.record('read', 'cost', 'internal-read', [read_source])
    assert state.forced_internal_tool is None
    assert state.has_verified_internal_source


def test_required_internal_search_uses_one_bounded_semantic_fallback_when_keyword_misses():
    _, state = setup_state()
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords', 'search_semantic')
    state.prepare_next_model_request()
    assert state.forced_internal_tool == 'search_keywords'

    state.record('keyword', 'cost', 'keyword-miss', [])
    state.prepare_next_model_request()
    assert state.forced_internal_tool == 'search_semantic'

    state.record('semantic', 'cost', 'semantic-miss', [])
    state.prepare_next_model_request()
    assert state.forced_internal_tool == 'browse_knowledge_tree'
    state.begin_internal_tool('browse_knowledge_tree')
    state.record('browse', 'cost', 'tree', [])
    state.prepare_next_model_request()
    assert state.forced_internal_tool is None


def test_required_internal_source_forces_search_tool_only_before_model_can_answer():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    _, state = setup_state()
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords', 'search_semantic')
    model = TestModel(call_tools=[], custom_output_text='attempted answer')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=True), editing_mode=True,
    )])

    asyncio.run(agent.run('Please use Folio material.', deps=SimpleNamespace(research=state)))

    assert state.forced_internal_tool == 'search_keywords'
    assert {tool.name for tool in model.last_model_request_parameters.function_tools} == {'search_keywords'}
    assert state.model_settings_for_request({})['tool_choice'] == ['search_keywords']


def test_direct_editing_answer_cannot_claim_an_explicitly_requested_internal_source():
    from types import SimpleNamespace
    from pydantic_ai import ModelRetry
    from folio.agent_runtime.core_adapter import validate_explicit_internal_source_run
    from folio.agent_runtime.final_output import StructuredAnswer

    _, state = setup_state()
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords',)
    answer = StructuredAnswer(text='Done.')

    with pytest.raises(ModelRetry, match='explicitly requested Folio material'):
        validate_explicit_internal_source_run(SimpleNamespace(research=state), answer)

    state.prepare_next_model_request()
    state.internal_source_exhausted = True
    assert validate_explicit_internal_source_run(SimpleNamespace(research=state), answer) is answer
    assert state.internal_source_exhausted


def test_failed_public_source_attempt_forces_partial_gap_instead_of_claiming_complete():
    ledger, state = setup_state()
    state.require_external_source = True
    internal_source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                               granularity='page')
    state.record('read', 'cost', 'internal-read', [internal_source])
    state.record_web_leads('web_search', 'cost', 'query-empty', 0)
    assert state.external_source_next_action() is None
    assert not state.complete()
    state.assess(DimensionAssessment(dimension_id='cost', status='partial', source_ids=(internal_source,),
        relevance='内部资料覆盖了部分内容', quality='尚缺公开来源', consistency='无冲突',
        gap='没有可用于外部核对的公开材料。'))
    state.synthesize('scope_exhausted')
    result = state.validate_output(ResearchAnswer(text='内部资料结论', outcome='partial', gaps=[]))
    assert result.outcome == 'partial'
    assert any('公开网页' in gap for gap in result.gaps)


def test_final_answer_must_attempt_public_source_before_reporting_it_unavailable():
    ledger, state = setup_state()
    state.require_external_source = True
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('read', 'cost', 'internal-read', [source])
    state.assess(DimensionAssessment(dimension_id='cost', status='covered', source_ids=(source,),
        relevance='相关', quality='正文', consistency='无冲突'))
    state.synthesize('scope_exhausted')
    with pytest.raises(ValueError, match='explicitly requested a public source'):
        state.validate_output(ResearchAnswer(text='内部结论', outcome='partial', gaps=['公开资料不足']))


def test_discovered_dimension_is_bounded_and_has_an_existing_parent():
    from folio.agent_runtime.research_plans import ResearchDimension
    _, state = setup_state()
    new = ResearchDimension(id='maintenance', objective='原成本目标中的维护成本')
    with pytest.raises(ValueError):
        state.discover(new, 'invented-parent', '相关')
    state.discover(new, 'cost', '属于原目标的维护成本')
    assert 'maintenance' in state.dimensions and not state.complete()
    with pytest.raises(ValueError):
        state.discover(new, 'cost', '重复')
    state.synthesize('exploration_budget')
    with pytest.raises(ValueError):
        state.discover(ResearchDimension(id='next', objective='更多'), 'cost', '相关')


def test_duplicate_query_and_fabricated_conflict_are_rejected():
    _, state = setup_state()
    dimension, key = state.before_operation('cost', 'keyword', '重复 查询')
    state.record('keyword', dimension, key, [])
    with pytest.raises(ValueError):
        state.before_operation('cost', 'keyword', '重复   查询')
    with pytest.raises(ValueError):
        state.assess(DimensionAssessment(dimension_id='cost', status='conflicted', source_ids=[],
            relevance='模型猜测', quality='未知', consistency='不确定', conflict_sources=[]))


def test_assessment_accepts_single_limitation_string_without_retrying_provider_schema():
    assessment = DimensionAssessment.model_validate({
        'dimension_id': 'cost', 'status': 'covered', 'source_ids': [],
        'relevance': '回答了目标', 'quality': '来源已检查', 'consistency': '无冲突',
        'limitations': '没有做生产环境压测',
    })

    assert assessment.limitations == ('没有做生产环境压测',)


def test_assessment_tool_uses_flat_provider_schema():
    from pydantic.json_schema import GenerateJsonSchema
    from pydantic_ai._function_schema import function_schema
    from folio.agent_runtime.research_tools import assess_research_dimension

    schema = function_schema(assess_research_dimension, GenerateJsonSchema,
                             takes_ctx=True).json_schema

    assert 'assessment' not in schema['properties']
    assert {'dimension_id', 'status', 'source_ids', 'relevance', 'quality',
            'consistency', 'gap', 'limitations', 'conflict_sources'} <= set(schema['properties'])
    # Provider enum drift must reach the handler, which returns bounded feedback
    # instead of triggering Core's repeated schema-validation requests.
    assert {'type': 'string'} in schema['properties']['status']['anyOf']
    assert not any('enum' in branch for branch in schema['properties']['status']['anyOf'])


def test_planned_editing_bounds_assessment_and_section_retries():
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    toolset = research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'),
        planned_build=True,
    )

    assert toolset.wrapped.tools['assess_research_dimension'].max_retries == 1
    assert toolset.wrapped.tools['add_editing_document_section'].max_retries == 1
    assert toolset.wrapped.tools['create_page_draft_candidate'].max_retries == 1


def test_planned_section_schema_uses_markdown_and_manifest_not_blocknote_json():
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    tool = research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True, candidate_tool_ids=('add_editing_document_section',), planned_build=True,
    ).wrapped.tools['add_editing_document_section']

    schema = tool.function_schema.json_schema
    properties = schema['properties']
    assert 'markdown' in schema['required']
    assert properties['markdown']['type'] == 'string'
    assert 'blocks' not in properties and 'section_id' not in properties and 'source_ids' not in properties
    assert 'citation_manifest' in properties
    manifest_entry = properties['citation_manifest']['items']['$ref'].split('/')[-1]
    citation_schema = schema['$defs'][manifest_entry]['properties']
    assert set(citation_schema) == {'marker', 'source_ids', 'external_quotes'}
    assert 'citation_id' not in str(schema)


def test_full_document_generation_schemas_hide_blocknote_and_persistent_ids():
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    toolset = research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=True),
        editing_mode=True,
        candidate_tool_ids=('create_page_draft_candidate', 'create_page_proposal_candidate'),
    )
    draft = toolset.wrapped.tools['create_page_draft_candidate'].function_schema.json_schema
    proposal = toolset.wrapped.tools['create_page_proposal_candidate'].function_schema.json_schema
    assert set(draft['properties']) == {'title', 'markdown', 'citation_manifest'}
    assert set(proposal['properties']) == {'markdown', 'citation_manifest', 'rationale'}
    assert 'blocks' not in str(draft) + str(proposal)
    assert 'target_page_id' not in str(proposal) and 'base_revision_id' not in str(proposal)
    assert 'citation_id' not in str(draft) + str(proposal)


def test_planned_section_tool_is_a_compact_markdown_action():
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    tool = research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True, candidate_tool_ids=('add_editing_document_section',), planned_build=True,
    ).wrapped.tools['add_editing_document_section']

    assert tool.max_retries == 1
    assert 'Markdown' in tool.function_schema.description


def test_planned_section_model_submits_one_markdown_body_without_schema_correction():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, ledger)
    deps = SimpleNamespace(
        mode_id='editing', edit_scope='create', research=state, editing_build=build, ledger=ledger,
        web_sources={}, run_id=uuid4(),
        new_page_draft_candidate=None, candidate_tool_ids=('add_editing_document_section',),
    )
    calls = {'count': 0}

    def respond(_messages, _info):
        calls['count'] += 1
        if calls['count'] == 1:
            return ModelResponse(parts=[ToolCallPart(
                tool_name='add_editing_document_section', args={'markdown': '成本边界如下。'},
            )])
        return ModelResponse(parts=[TextPart(content='章节已完整写入候选。')])

    model = FunctionModel(respond, model_name='bounded-section-body-correction')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True, candidate_tool_ids=('add_editing_document_section',), planned_build=True,
    )])
    result = asyncio.run(agent.run('完成当前章节', deps=deps))

    assert result.output == '章节已完整写入候选。'
    assert calls['count'] == 2
    assert tuple(build.sections) == ('cost',)
    assert build.sections['cost'].blocks[0]['type'] == 'heading'
    assert build.sections['cost'].blocks[1]['type'] == 'paragraph'


def test_planned_section_rejection_diagnostics_use_safe_citation_reason_codes():
    from folio.agent_runtime.research_tools import _planned_outcome_reason_code

    assert _planned_outcome_reason_code(
        'Each unique inline Citation needs exactly one source mapping in the same order; found 2 unique inline anchors and 1 mappings.'
    ) == 'citation_anchor_mapping_anchors_2_mappings_1'
    assert _planned_outcome_reason_code(
        'A public Citation requires its exact quote from a verified Web Read source.'
    ) == 'citation_external_quote'
    assert _planned_outcome_reason_code(
        'Every external document citation requires exactly one verified quote.'
    ) == 'citation_external_quote'
    assert _planned_outcome_reason_code('Document citation IDs must be unique.') == 'citation_duplicate_id'
    assert _planned_outcome_reason_code('A Citation cannot repeat a source.') == 'citation_duplicate_source'
    assert _planned_outcome_reason_code(
        'Document citation references a Page outside the draft source set.'
    ) == 'citation_source_mapping'
    assert _planned_outcome_reason_code(
        'The user explicitly requested a public source; include a Citation backed by a verified Web Read.'
    ) == 'required_external_citation_missing'
    assert _planned_outcome_reason_code(
        'The user explicitly requested internal Folio material; include a Citation backed by a read Folio Page.'
    ) == 'required_internal_citation_missing'
    assert _planned_outcome_reason_code('BlockNote document invalid at blocks[0].id: missing') == 'blocknote_schema'
    assert _planned_outcome_reason_code(
        'Block IDs must be unique across document sections.'
    ) == 'duplicate_block_id'
    assert _planned_outcome_reason_code(
        'Generated document does not match the BlockNote block structure (blocks[0].content: missing).'
    ) == 'blocknote_missing_content'
    assert _planned_outcome_reason_code('Arbitrary content must never be logged') == 'other'


def test_planned_editing_forces_writer_then_final_output_after_candidate():
    from folio.agent_runtime.editing_build import EditingBuildState

    _, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, state.ledger)
    state.planned_editing_build = build

    assert state.model_settings_for_request({}, deepseek=True)['tool_choice'] == ['add_editing_document_section']

    build.candidate_staged = True
    assert state.model_settings_for_request({}, deepseek=True)['tool_choice'] == 'none'


def test_planned_editing_forces_the_finalizer_only_after_all_sections_are_staged():
    from folio.agent_runtime.editing_build import EditingBuildSection, EditingBuildState

    _, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, state.ledger, finalizer_tool_id='create_page_draft_candidate')
    build.sections['cost'] = EditingBuildSection(
        ({'id': 'b1', 'type': 'paragraph', 'props': {}, 'content': [], 'children': []},), (), (),
    )
    state.planned_editing_build = build
    assert state.model_settings_for_request({}, deepseek=True)['tool_choice'] == ['create_page_draft_candidate']


def test_soft_exploration_reserve_and_hard_deadline_are_distinct():
    from folio.agent_runtime.request_budget import RequestBudget, RequestBudgetExceeded
    _, state = setup_state()
    state.request_count = state.max_exploration_requests - 1
    state.before_model_request(400, RequestBudget(1000, 200, 50))
    assert state.stage == 'exploration'
    state.prepare_next_model_request()
    assert state.stage == 'synthesis' and state.stop_reason == 'exploration_budget'
    state.validate_output(ResearchAnswer(text='缺少成本资料', outcome='partial', gaps=['成本未覆盖']))
    state.deadline = 0
    with pytest.raises(RequestBudgetExceeded):
        state.before_model_request(400, RequestBudget(1000, 200, 50))


def test_low_request_cap_reserves_the_final_request_before_forced_research_tools():
    _, state = setup_state()
    state.max_model_requests = 2
    state.max_exploration_requests = 8
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords',)

    # 第一次请求可以做一次受限探索；第二次必须留给最终综合。
    state.prepare_next_model_request()
    assert state.forced_internal_tool == 'search_keywords'
    state.request_count = 1
    state.stop_before_next_request = 'exploration_budget'
    state.prepare_next_model_request()

    assert state.stage == 'synthesis'
    assert state.stop_reason == 'exploration_budget'
    assert state.forced_internal_tool is None


def test_single_request_cap_starts_in_synthesis_without_advertising_tools():
    _, state = setup_state()
    state.max_model_requests = 1
    state.max_exploration_requests = 8
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords',)

    state.prepare_next_model_request()

    assert state.stage == 'synthesis'
    assert state.forced_internal_tool is None


def test_single_request_cap_marks_unavailable_required_sources_before_partial_synthesis():
    from folio.agent_runtime.research_strategy import ResearchAnswer

    _, state = setup_state()
    state.max_model_requests = 1
    state.max_exploration_requests = 8
    state.require_internal_source = True
    state.internal_search_tools = ('search_keywords',)
    state.require_external_source = True

    state.prepare_next_model_request()

    assert state.stage == 'synthesis'
    assert state.forced_internal_tool is None
    assert state.forced_external_action is None
    assert state.internal_source_exhausted
    assert state.public_read_exhausted
    result = state.validate_output(ResearchAnswer(text='资料不足', outcome='partial', gaps=[]))
    assert any('内部资料' in gap for gap in result.gaps)
    assert any('公开网页' in gap for gap in result.gaps)


def test_planned_editing_reserves_model_requests_for_sections_candidate_and_final_review():
    from folio.agent_runtime.request_budget import MAX_PLANNED_EDITING_MODEL_REQUESTS, RequestBudget
    from folio.agent_runtime.research_strategy import ResearchState
    from folio.agent_runtime.source_ledger import SourceLedger

    plan = ResearchPlan(goal="完整技术方案", dimensions=(
        {"id": "design", "objective": "说明设计"},
        {"id": "limits", "objective": "说明限制"},
    ))
    state = ResearchState.for_planned_editing(plan, SourceLedger())

    assert state.dimension('main') == 'design'

    assert state.max_model_requests == MAX_PLANNED_EDITING_MODEL_REQUESTS
    assert state.max_exploration_requests == 8
    state.request_count = state.max_exploration_requests - 1
    state.before_model_request(400, RequestBudget(1000, 200, 50))

    assert state.stage == "exploration"
    assert state.stop_before_next_request == "exploration_budget"
    state.prepare_next_model_request()
    assert state.stage == "synthesis"
    assert state.stop_reason == "exploration_budget"
    # The remaining slots cover both sections, candidate submission, final review,
    # ordinary correction, and bounded tool-schema recovery under the planned hard cap.
    assert state.request_count == state.max_exploration_requests


def test_editing_build_reserve_scales_to_required_sections_without_increasing_run_limit():
    from folio.agent_runtime.request_budget import MAX_PLANNED_EDITING_MODEL_REQUESTS
    from folio.agent_runtime.research_strategy import ResearchState
    from folio.agent_runtime.source_ledger import SourceLedger

    plan = ResearchPlan(goal="多章节文档", dimensions=tuple(
        {"id": f"section-{index}", "objective": f"章节 {index}"} for index in range(1, 9)
    ))

    state = ResearchState.for_planned_editing(plan, SourceLedger())

    assert state.max_exploration_requests == min(8, MAX_PLANNED_EDITING_MODEL_REQUESTS - 14)
    assert state.max_exploration_requests >= 1
    assert state.max_model_requests == MAX_PLANNED_EDITING_MODEL_REQUESTS
    assert state.request_count == 0


def test_simple_research_state_retains_original_hard_request_limit():
    from folio.agent_runtime.request_budget import MAX_RUN_MODEL_REQUESTS
    _, state = setup_state()
    assert state.max_model_requests == MAX_RUN_MODEL_REQUESTS


def test_research_tool_definitions_follow_policy_and_synthesis_stage():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy
    _, state = setup_state()
    deps = SimpleNamespace(research=state)
    for keyword, semantic in [(True, False), (False, True), (False, False)]:
        model = TestModel(call_tools=[], custom_output_text='registration check')
        agent = Agent(model, toolsets=[research_toolset(SearchPolicy(mode_id='research', scope_mode='workspace',
                                      keyword_enabled=keyword, semantic_enabled=semantic))])
        asyncio.run(agent.run('inspect registered capabilities', deps=deps))
        names = {t.name for t in model.last_model_request_parameters.function_tools}
        assert ('search_keywords' in names) == keyword
        assert ('search_semantic' in names) == semantic
        assert 'create_page_proposal_candidate' not in names
    state.synthesize('exploration_budget')
    asyncio.run(agent.run('synthesis only', deps=deps))
    assert not model.last_model_request_parameters.function_tools


def test_research_web_read_and_scoped_tools_require_explicit_target_and_dimension():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    _, state = setup_state()
    model = TestModel(call_tools=[], custom_output_text='schema check')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='research', scope_mode='workspace', keyword_enabled=True, semantic_enabled=True),
        web_enabled=True,
    )])
    asyncio.run(agent.run('Check required arguments.', deps=SimpleNamespace(research=state)))

    schemas = {tool.name: tool.parameters_json_schema for tool in model.last_model_request_parameters.function_tools}
    assert 'target' not in schemas['web_read'].get('required', [])
    assert 'url' not in schemas['web_read'].get('required', [])
    assert 'target' in schemas['web_read']['properties']
    assert 'url' in schemas['web_read']['properties']
    assert schemas['read_page']['required'] == ['page_id']
    assert schemas['search_keywords']['required'] == ['query']
    assert schemas['search_semantic']['required'] == ['query']


def test_planned_editing_filters_research_tools_after_freeze():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, ledger)
    state.planned_editing_build = build
    model = TestModel(call_tools=[], custom_output_text='Candidate reviewed.')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True, semantic_enabled=True),
        editing_mode=True, web_enabled=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'),
        planned_build=True,
    )])

    asyncio.run(agent.run('Build the planned document.', deps=SimpleNamespace(
        research=state, editing_build=build,
    )))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'add_editing_document_section'}
    assert state.model_settings_for_request({})['tool_choice'] == ['add_editing_document_section']


def test_planned_editing_sends_phase_specific_instructions_after_freeze():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import RunContext
    from pydantic_ai.usage import RunUsage
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    plan = ResearchPlan(goal='planned doc', dimensions=(
        {'id': 'first', 'objective': 'first'}, {'id': 'second', 'objective': 'second'},
    ))
    ledger, state = setup_state()
    state.plan = plan
    state.synthesize('exploration_budget')
    deps = SimpleNamespace(research=state, editing_build=EditingBuildState(plan, ledger))
    model = TestModel(call_tools=[], custom_output_text='section output')
    toolset = research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True, semantic_enabled=False),
        editing_mode=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'),
    )
    ctx = RunContext(deps=deps, model=model, usage=RunUsage())

    instructions = asyncio.run(toolset.wrapped.get_instructions(ctx))

    assert any('research phase is frozen' in part.content.lower()
               and 'one planned document section per response' in part.content.lower()
               and 'the section tool selects the next one automatically' in part.content.lower()
               and 'first, second' in part.content.lower()
               for part in instructions)

    paragraph = ({'id': 'first-block', 'type': 'paragraph', 'props': {}, 'content': [], 'children': []},)
    deps.editing_build.add_section('first', list(paragraph))
    instructions = asyncio.run(toolset.wrapped.get_instructions(ctx))
    assert any('second' in part.content.lower()
               for part in instructions)


def test_unknown_document_section_id_returns_expected_ids_without_core_retry():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.tool_adapter import add_editing_document_section

    plan = ResearchPlan(goal='planned doc', dimensions=(
        {'id': 'first', 'objective': 'first'}, {'id': 'second', 'objective': 'second'},
    ))
    build = EditingBuildState(plan, SourceLedger())
    ctx = SimpleNamespace(deps=SimpleNamespace(mode_id='editing', edit_scope='create', editing_build=build))

    result = asyncio.run(add_editing_document_section(ctx, section_id='invented', blocks=[]))

    assert result == {
        'status': 'section_rejected', 'reason': 'Section ID is outside the frozen plan.',
        'valid_section_ids': ['first', 'second'], 'missing_required_section_ids': ['first', 'second'],
    }


def test_planned_editing_hides_candidate_tools_while_research_is_open():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    plan = ResearchPlan(goal='planned doc', dimensions=(
        {'id': 'first', 'objective': 'first'}, {'id': 'second', 'objective': 'second'},
    ))
    ledger, state = setup_state()
    state.plan = plan
    deps = SimpleNamespace(research=state, editing_build=EditingBuildState(plan, ledger))
    model = TestModel(call_tools=[], custom_output_text='research phase')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True, semantic_enabled=False),
        editing_mode=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'),
        planned_build=True,
    )])

    asyncio.run(agent.run('research', deps=deps))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert state.stage == 'exploration'
    assert names.isdisjoint({'add_editing_document_section', 'create_page_draft_candidate'})
    assert {'read_page', 'search_keywords', 'finish_research'}.issubset(names)


def test_planned_editing_hides_document_writers_until_research_is_frozen():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    plan = ResearchPlan(goal='planned doc', dimensions=(
        {'id': 'first', 'objective': 'first'}, {'id': 'second', 'objective': 'second'},
    ))
    ledger, state = setup_state()
    state.plan = plan
    state.stop_before_next_request = 'exploration_budget'
    deps = SimpleNamespace(research=state, editing_build=EditingBuildState(plan, ledger))
    model = TestModel(call_tools=[], custom_output_text='section phase')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True, semantic_enabled=False),
        editing_mode=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'),
    )])

    asyncio.run(agent.run('continue', deps=deps))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert state.stage == 'synthesis'
    assert names == {'add_editing_document_section'}
    section_tool = next(tool for tool in model.last_model_request_parameters.function_tools
                        if tool.name == 'add_editing_document_section')
    assert section_tool.sequential is True


def test_planned_editing_registers_finalizer_after_required_sections_are_staged():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildSection, EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    plan = ResearchPlan(goal='planned doc', dimensions=(
        {'id': 'first', 'objective': 'first'}, {'id': 'second', 'objective': 'second'},
    ))
    ledger, state = setup_state()
    state.plan = plan
    state.synthesize('exploration_budget')
    build = EditingBuildState(plan, ledger)
    paragraph = ({'id': 'b1', 'type': 'paragraph', 'props': {}, 'content': [], 'children': []},)
    build.sections['first'] = EditingBuildSection(paragraph, (), ())
    build.sections['second'] = EditingBuildSection((
        {'id': 'b2', 'type': 'paragraph', 'props': {}, 'content': [], 'children': []},
    ), (), ())
    state.planned_editing_build = build
    deps = SimpleNamespace(research=state, editing_build=build, candidate_tool_ids=('create_page_draft_candidate',),
                           new_page_draft_candidate=None)
    model = TestModel(call_tools=[], custom_output_text='final')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True, semantic_enabled=False),
        editing_mode=True, candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'), planned_build=True,
    )])

    asyncio.run(agent.run('continue', deps=deps))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'create_page_draft_candidate'}
    assert state.model_settings_for_request({})['tool_choice'] == ['create_page_draft_candidate']


def test_planned_synthesis_exposes_only_the_next_legal_section_action():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, ledger)
    state.planned_editing_build = build
    deps = SimpleNamespace(research=state, editing_build=build, candidate_tool_ids=(
        'create_page_draft_candidate', 'add_editing_document_section',
    ), new_page_draft_candidate=None)
    model = TestModel(call_tools=[], custom_output_text='continue drafting')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True, web_enabled=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'), planned_build=True,
    )])

    asyncio.run(agent.run('continue', deps=deps))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'add_editing_document_section'}


def test_planned_synthesis_exposes_finalizer_only_after_all_sections_are_staged():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger, state = setup_state()
    state.synthesize('exploration_budget')
    build = EditingBuildState(state.plan, ledger)
    for dimension in state.plan.dimensions:
        if dimension.required:
            build.add_section(dimension.id, [
                {'id': f'{dimension.id}-block', 'type': 'paragraph', 'props': {},
                 'content': [], 'children': []},
            ])
    deps = SimpleNamespace(research=state, editing_build=build, candidate_tool_ids=(
        'create_page_draft_candidate', 'add_editing_document_section',
    ), new_page_draft_candidate=None)
    model = TestModel(call_tools=[], custom_output_text='finalize')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                     semantic_enabled=False),
        editing_mode=True, web_enabled=True,
        candidate_tool_ids=('add_editing_document_section', 'create_page_draft_candidate'), planned_build=True,
    )])

    asyncio.run(agent.run('finish document', deps=deps))

    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert names == {'create_page_draft_candidate'}


def test_stale_planned_writer_calls_after_candidate_are_safe_noops():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.editing_build import EditingBuildState
    from folio.agent_runtime.tool_adapter import add_editing_document_section, finalize_planned_page_draft

    ledger, state = setup_state()
    build = EditingBuildState(state.plan, ledger, candidate_staged=True)
    deps = SimpleNamespace(
        mode_id='editing', edit_scope='create', editing_build=build, new_page_draft_candidate=object(),
    )
    ctx = SimpleNamespace(deps=deps)

    section_result, final_result = asyncio.run(_gather_section_and_finalizer(ctx))

    assert section_result['status'] == 'candidate_already_staged'
    assert final_result['status'] == 'candidate_already_staged'


async def _gather_section_and_finalizer(ctx):
    import asyncio
    from folio.agent_runtime.tool_adapter import add_editing_document_section, finalize_planned_page_draft
    return await asyncio.gather(
        add_editing_document_section(ctx, section_id='cost', blocks=[]),
        finalize_planned_page_draft(ctx),
    )


def test_same_response_search_after_finish_is_a_noop_not_a_model_retry():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import web_search

    _, state = setup_state()
    state.synthesize('exploration_budget')
    external_calls = []

    class Searcher:
        async def search(self, _query):
            external_calls.append(True)
            raise AssertionError('Frozen research must not call a provider.')

    state.check_tool_result = lambda _ctx, value: asyncio.sleep(0, result=value)
    deps = SimpleNamespace(research=state, web_enabled=True, web_searcher=Searcher())
    ctx = SimpleNamespace(deps=deps)

    result = asyncio.run(web_search(ctx, 'public topic', dimension_id='main'))

    assert result['status'] == 'research_stopped'
    assert not external_calls


def test_stale_malformed_research_assessment_after_freeze_returns_safe_noop():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import assess_research_dimension

    _, state = setup_state()
    state.synthesize('exploration_budget')
    state.check_tool_result = lambda _ctx, value: asyncio.sleep(0, result=value)
    ctx = SimpleNamespace(deps=SimpleNamespace(research=state))

    result = asyncio.run(assess_research_dimension(
        ctx, summary='stale provider form', sufficient=True, gap_note='must not be evaluated',
    ))

    assert result['status'] == 'research_stopped'
    assert state.assessments == {}


def test_invalid_research_assessment_returns_feedback_then_freezes_to_partial_synthesis():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import assess_research_dimension

    _, state = setup_state()
    state.check_tool_result = lambda _ctx, value: asyncio.sleep(0, result=value)
    ctx = SimpleNamespace(deps=SimpleNamespace(research=state), messages=[], tool_call_id='assessment-1',
                          tool_name='assess_research_dimension')

    first = asyncio.run(assess_research_dimension(
        ctx, dimension_id='cost', status='supported', source_ids=[], relevance='相关',
        quality='已检查', consistency='无冲突',
    ))
    second = asyncio.run(assess_research_dimension(
        ctx, dimension_id='cost', status='supported', source_ids=[], relevance='相关',
        quality='已检查', consistency='无冲突',
    ))

    assert first['status'] == 'assessment_rejected'
    assert first['retry_remaining'] == 1
    assert second['status'] == 'research_stopped'
    assert second['outcome'] == 'partial'
    assert state.stage == 'synthesis'
    assert state.stop_reason == 'exploration_budget'
    assert state.assessments == {}


def test_research_operation_limit_transition_returns_structured_stop_not_retry():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import web_search

    _, state = setup_state()
    state.max_operations = 0
    external_calls = []

    class Searcher:
        async def search(self, _query):
            external_calls.append(True)
            raise AssertionError('Search operation limit must stop before provider dispatch.')

    state.check_tool_result = lambda _ctx, value: asyncio.sleep(0, result=value)
    ctx = SimpleNamespace(deps=SimpleNamespace(research=state, web_enabled=True, web_searcher=Searcher()))

    result = asyncio.run(web_search(ctx, 'public topic', dimension_id='main'))

    assert result['status'] == 'research_stopped'
    assert state.stage == 'synthesis'
    assert not external_calls


def test_focused_editing_hides_research_planning_tools_but_keeps_read_and_search():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    _, state = setup_state()
    model = TestModel(call_tools=[], custom_output_text='Focused edit ready.')
    agent = Agent(model, toolsets=[research_toolset(
        SearchPolicy(mode_id='editing', scope_mode='workspace', keyword_enabled=True,
                    semantic_enabled=False),
        editing_mode=True, strategy_enabled=False,
        candidate_tool_ids=('create_page_proposal_candidate',),
    )])
    asyncio.run(agent.run('Rewrite this Page', deps=SimpleNamespace(research=state)))
    names = {tool.name for tool in model.last_model_request_parameters.function_tools}
    assert {'browse_knowledge_tree', 'read_page', 'search_keywords',
            'create_page_proposal_candidate'} <= names
    assert not {'assess_research_dimension', 'discover_research_dimension', 'finish_research'} & names


def test_final_wording_variation_preserves_actual_gaps_and_rejects_unknown_sources():
    _, state = setup_state()
    state.record('keyword', 'cost', 'actual-empty-search', [])
    state.assess(DimensionAssessment(dimension_id='cost', status='unsupported', gap='没有成本基准',
                                     relevance='未命中', quality='缺资料', consistency='未知'))
    state.synthesize('scope_exhausted')
    result = state.validate_output(ResearchAnswer(text='暂无法量化', outcome='partial', gaps=['缺少量化成本依据']))
    assert '没有成本基准' in result.text and '缺少量化成本依据' in result.text
    before = dict(state.assessments)
    with pytest.raises(ValueError):
        state.validate_output(ResearchAnswer(text='无依据结论', outcome='complete', assessments=[
            DimensionAssessment(dimension_id='cost', status='covered', source_ids=[uuid4()],
                                relevance='相关', quality='高', consistency='一致')]))
    assert state.assessments == before


def test_default_main_dimension_is_deterministic_but_unknown_explicit_id_is_rejected():
    state = ResearchState(ResearchPlan(goal='plan', dimensions=[
        {'id': 'overview', 'objective': 'overview'}, {'id': 'tradeoffs', 'objective': 'tradeoffs'},
    ]), SourceLedger())
    assert state.dimension('main') == 'overview'
    with pytest.raises(ValueError, match="Use one of: overview, tradeoffs"):
        state.dimension('invented')


def test_missing_assessment_sources_feedback_lists_only_ids_read_for_that_dimension():
    ledger, state = setup_state()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('read', 'cost', 'read-cost', [source])
    alias = ledger.alias_for(source)
    with pytest.raises(ValueError, match=f'Use source_ids from this dimension: {alias}'):
        state.assess(DimensionAssessment(dimension_id='cost', status='covered', source_ids=[],
            relevance='相关', quality='已读', consistency='一致'))


def test_a_verified_read_can_support_two_dimensions_without_fabricating_another_read():
    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='compare', dimensions=(
        {'id': 'cache', 'objective': 'cache'}, {'id': 'index', 'objective': 'index'})), ledger)
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('read', 'cache', 'read-once', [source])
    assessment = DimensionAssessment(dimension_id='index', status='covered', source_ids=[source],
                                     relevance='same source supports both', quality='read', consistency='consistent')
    state.assess(assessment)
    assert state.assessments['index'].source_ids == (source,)
    assert len(state.operations) == 1 and state.operations[0]['method'] == 'read'
    assert any(event['action'] == 'assessment' and event.get('method') == 'shared_read'
               and event['dimension_id'] == 'index'
               for event in state.events)


def test_search_only_source_cannot_be_reused_for_a_different_dimension():
    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='compare', dimensions=(
        {'id': 'cache', 'objective': 'cache'}, {'id': 'index', 'objective': 'index'})), ledger)
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('semantic', 'cache', 'search', [source])
    with pytest.raises(ValueError, match='source not actually read/retrieved'):
        state.assess(DimensionAssessment(dimension_id='index', status='covered', source_ids=[source],
            relevance='unverified', quality='search only', consistency='unknown'))
    assert 'index' not in state.assessments


def test_shared_read_rejects_metadata_only_and_unknown_sources():
    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='compare', dimensions=(
        {'id': 'cache', 'objective': 'cache'}, {'id': 'index', 'objective': 'index'})), ledger)
    metadata = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
        granularity='page', evidence_eligible=False, metadata_only=True)
    state.record('read', 'cache', 'metadata', [metadata])
    for source in (metadata, uuid4()):
        with pytest.raises(ValueError, match='source not actually read/retrieved'):
            state.assess(DimensionAssessment(dimension_id='index', status='covered', source_ids=[source],
                relevance='invalid', quality='not a read', consistency='unknown'))
    assert 'index' not in state.assessments


def test_synthesis_instructions_show_per_dimension_verified_sources_and_gaps():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import RunContext
    from pydantic_ai.usage import RunUsage
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy

    ledger = SourceLedger()
    state = ResearchState(ResearchPlan(goal='compare', dimensions=(
        {'id': 'cost', 'objective': 'cost'}, {'id': 'risk', 'objective': 'risk'})), ledger)
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    unrelated = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    state.record('read', 'cost', 'read-cost', [source])
    state.synthesize('exploration_budget')
    toolset = research_toolset(SearchPolicy(mode_id='research', scope_mode='workspace',
        keyword_enabled=True, semantic_enabled=False))
    ctx = RunContext(deps=SimpleNamespace(research=state), model=TestModel(), usage=RunUsage())
    instructions = asyncio.run(toolset.wrapped.get_instructions(ctx))
    text = '\n'.join(part.content for part in instructions)
    assert 'cost' in text and ledger.alias_for(source) in text
    assert 'risk' in text and 'partial' in text and 'gap' in text
    assert 'do not invent sources' in text.lower()
    assert str(source) not in text and str(unrelated) not in text


def test_planned_editing_soft_stops_before_tool_results_consume_section_reserve():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.request_budget import RequestBudget

    plan = ResearchPlan(goal='长文', dimensions=(
        {'id': 'one', 'objective': '第一章'}, {'id': 'two', 'objective': '第二章'},
    ))
    state = ResearchState.for_planned_editing(plan, SourceLedger(), RequestBudget(10_000, 1_000, 100))

    class Counter:
        validated_model_id = 'test'
        protocol_version = 'test-v1'

        async def count(self, messages, _settings, _parameters):
            returned = messages[-1].parts[-1].content
            return 7_000 if returned.get('status') == 'page_read' else 200

    ctx = SimpleNamespace(messages=[], tool_call_id='call-1', tool_name='read_page')
    state._request_context = (Counter(), {}, None, RequestBudget(10_000, 1_000, 100))

    result = asyncio.run(state.check_tool_result(ctx, {'status': 'page_read', 'body': 'large'}))

    assert result['status'] == 'research_stopped'
    assert state.stage == 'synthesis'
    assert state.stop_reason == 'exploration_budget'


def test_oversized_search_result_soft_stops_when_compact_result_fits():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.request_budget import RequestBudget
    _, state = setup_state()
    class Counter:
        async def count(self, messages, _settings, _parameters):
            value = messages[-1].parts[-1].content
            return 9_500 if 'candidates' in value or value.get('status') == 'discovery_index' else 200
    state._request_context = (Counter(), {}, None, RequestBudget(10_000, 1_000, 100))
    ctx = SimpleNamespace(messages=[], tool_call_id='search', tool_name='search_semantic')
    result = asyncio.run(state.check_tool_result(ctx, {'candidates': [{'page_id': 'p'}]}))
    assert result['status'] == 'research_stopped'
    assert state.stage == 'synthesis'


def test_research_soft_stops_before_tool_result_exhausts_synthesis_budget():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.request_budget import RequestBudget

    _, state = setup_state()
    class Counter:
        async def count(self, messages, _settings, _parameters):
            result = messages[-1].parts[-1].content
            return 8_000 if result.get('status') == 'page_read' else 200

    budget = RequestBudget(10_000, 1_000, 100)
    state._request_context = (Counter(), {}, None, budget)
    ctx = SimpleNamespace(messages=[], tool_call_id='call', tool_name='read_page')
    result = asyncio.run(state.check_tool_result(ctx, {'status': 'page_read', 'body': 'large'}))
    assert result['status'] == 'research_stopped'
    assert state.stage == 'synthesis'


def test_tool_preflight_does_not_discard_read_protected_by_final_request():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai.messages import ModelRequest, ToolReturnPart
    from folio.agent_runtime.request_budget import RequestBudget, RequestBudgetExceeded

    _, state = setup_state()
    class Counter:
        async def count(self, messages, _settings, _parameters):
            contents = [part.content for message in messages for part in message.parts
                        if isinstance(part, ToolReturnPart)]
            return 90 if any(isinstance(c, dict) and c.get('body') == 'required evidence'
                             for c in contents) else 10

    budget = RequestBudget(100, 10, 5)
    state._request_context = (Counter(), {}, None, budget)
    previous = ModelRequest(parts=[ToolReturnPart('read_page', {'body': 'required evidence'}, tool_call_id='old')])
    ctx = SimpleNamespace(messages=[previous], tool_call_id='new', tool_name='search_keywords',
                          deps=SimpleNamespace(mode_id='research'))
    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(state.check_tool_result(ctx, {'status': 'empty'}))


def test_research_keeps_discovery_identities_when_search_snippets_consume_reserve():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.request_budget import RequestBudget

    _, state = setup_state()
    class Counter:
        async def count(self, messages, _settings, _parameters):
            result = messages[-1].parts[-1].content
            if result.get('status') == 'discovery_index': return 500
            if 'candidates' in result: return 8_000
            return 200

    budget = RequestBudget(10_000, 1_000, 100)
    state._request_context = (Counter(), {}, None, budget)
    ctx = SimpleNamespace(messages=[], tool_call_id='search', tool_name='search_semantic')
    value = {'candidates': [{'page_id': 'page-1', 'revision_id': 'rev-1',
                             'source_id': 'source-1', 'title': 'Guide', 'text': 'large snippet'}]}
    result = asyncio.run(state.check_tool_result(ctx, value))
    assert result['status'] == 'discovery_index'
    assert result['sources'][0]['page_id'] == 'page-1'
    assert 'text' not in result['sources'][0]
    assert state.stage == 'exploration'


def test_budget_stop_does_not_promote_unreturned_page_body_to_citable_evidence(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime import research_tools

    ledger, state = setup_state()
    page_id, revision_id = uuid4(), uuid4()
    async def read(_ctx, page_id):
        source = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
                                        granularity='page')
        return {'page_id': str(page_id), 'source_id': str(source), 'body': 'unreturned content'}
    async def stop(_ctx, _value):
        return {'status': 'research_stopped'}
    monkeypatch.setattr(research_tools.tool_adapter, 'read_page', read)
    state.check_tool_result = stop
    ctx = SimpleNamespace(deps=SimpleNamespace(research=state, ledger=ledger, mode_id='editing'))
    result = asyncio.run(research_tools.read_page(ctx, page_id))
    assert result['status'] == 'research_stopped'
    assert ledger.citable_formal_source(ledger.entries[-1].source_id) is None


def test_budget_omitted_web_body_does_not_count_as_delivered_evidence():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import web_read

    ledger, state = setup_state()
    page = SimpleNamespace(requested_url='https://example.test/a', final_url='https://example.test/a',
        fingerprint='f' * 64, title='资料', fetched_at=0, text='事实')
    class Reader:
        async def read(self, _url):
            return page
    async def stop(_ctx, _value):
        return {'status': 'research_stopped'}
    state.check_tool_result = stop
    deps = SimpleNamespace(research=state, ledger=ledger, mode_id='research', web_enabled=True,
                           web_reader=Reader(), web_sources={}, web_candidates={})
    result = asyncio.run(web_read(SimpleNamespace(deps=deps), target=page.requested_url, dimension_id='cost'))
    assert result['status'] == 'research_stopped'
    assert state.operations[-1]['source_ids'] == ()
    assert state.operations[-1]['new_sources'] == 0
    assert not ledger.entries[-1].evidence_eligible and not deps.web_sources


def test_budget_omitted_web_search_does_not_force_hidden_candidate_read():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import web_search
    from folio.agent_runtime.web_research import WebSearchHit

    ledger, state = setup_state()
    state.require_external_source = True
    class Searcher:
        async def search(self, _query):
            return 'fixture', [WebSearchHit('fixture', '资料', 'https://example.test/a', '线索')]
    async def stop(_ctx, _value):
        return {'status': 'research_stopped'}
    state.check_tool_result = stop
    deps = SimpleNamespace(research=state, ledger=ledger, web_enabled=True,
                           web_searcher=Searcher(), web_candidates={})
    result = asyncio.run(web_search(SimpleNamespace(deps=deps), 'test', dimension_id='cost'))
    assert result['status'] == 'research_stopped'
    assert state.operations[-1]['candidate_count'] == 0
    assert state.forced_external_action != 'read'
    assert not deps.web_candidates


def test_planned_editing_can_read_frozen_target_after_research_stops(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime import research_tools

    ledger, state = setup_state()
    state.stage = 'synthesis'
    page_id, revision_id = uuid4(), uuid4()
    async def read(_ctx, page_id):
        source = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
                                        granularity='page')
        return {'page_id': str(page_id), 'source_id': str(source), 'body': 'frozen target'}
    async def deliver(_ctx, value):
        return value
    monkeypatch.setattr(research_tools.tool_adapter, 'read_page', read)
    state.check_tool_result = deliver
    deps = SimpleNamespace(research=state, ledger=ledger, mode_id='editing',
                           editable_target=SimpleNamespace(page_id=page_id))
    result = asyncio.run(research_tools.read_page(SimpleNamespace(deps=deps), page_id))
    assert result['body'] == 'frozen target'
    assert ledger.resolve_reference(result['source_id']) == ledger.entries[-1].source_id
    assert result['source_id'].startswith('s')
    assert ledger.citable_formal_source(ledger.entries[-1].source_id) is not None


@pytest.mark.parametrize('status', ['research_stopped', 'discovery_index'])
def test_budget_stop_does_not_leave_unreturned_search_fragment_citable(monkeypatch, status):
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime import research_tools

    ledger, state = setup_state()
    async def search(_ctx, query):
        source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                        granularity='page')
        return {'candidates': [{'source_id': str(source), 'title': 'undelivered'}]}
    async def stop(_ctx, _value):
        return {'status': status}
    monkeypatch.setattr(research_tools.tool_adapter, 'search_keywords', search)
    state.check_tool_result = stop
    deps = SimpleNamespace(research=state, ledger=ledger, mode_id='editing')
    result = asyncio.run(research_tools.search_keywords(SimpleNamespace(deps=deps), 'query'))
    assert result['status'] == status
    assert ledger.citable_formal_source(ledger.entries[-1].source_id) is None


def test_planned_editing_budget_stop_still_fails_if_compact_result_cannot_fit_hard_limit():
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.request_budget import RequestBudget, RequestBudgetExceeded

    state = ResearchState.for_planned_editing(ResearchPlan(goal='长文', dimensions=[
        {'id': 'one', 'objective': '第一章'},
    ]), SourceLedger(), RequestBudget(2_000, 1_000, 100))

    class Counter:
        validated_model_id = 'test'
        protocol_version = 'test-v1'

        async def count(self, _messages, _settings, _parameters):
            return 1_500

    ctx = SimpleNamespace(messages=[], tool_call_id='call-1', tool_name='read_page')
    state._request_context = (Counter(), {}, None, RequestBudget(2_000, 1_000, 100))

    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(state.check_tool_result(ctx, {'status': 'page_read', 'body': 'large'}))


def test_planned_editing_output_cap_only_applies_after_research_stops():
    from folio.agent_runtime.request_budget import RequestBudget

    state = ResearchState.for_planned_editing(ResearchPlan(goal='长文', dimensions=[
        {'id': 'one', 'objective': '第一章'}, {'id': 'two', 'objective': '第二章'},
    ]), SourceLedger(), RequestBudget(30_000, 6_144, 512))
    assert state.planned_section_output_tokens == 6_114
    assert state.model_settings_for_request({'max_tokens': 6_144}) == {'max_tokens': 6_144}

    state.synthesize('exploration_budget')
    settings = state.model_settings_for_request({'max_tokens': 6_144})
    assert settings['max_tokens'] == state.planned_section_output_tokens

    assert state.model_settings_for_request({'max_tokens': 6_144}, deepseek=True)[
        'openai_reasoning_effort'] == 'none'
    state.stage = 'exploration'
    assert state.model_settings_for_request({'max_tokens': 6_144}, deepseek=True)[
        'openai_reasoning_effort'] == 'low'


def test_web_read_schema_requires_a_target_and_does_not_advertise_empty_reads():
    from pydantic.json_schema import GenerateJsonSchema
    from pydantic_ai._function_schema import function_schema
    from folio.agent_runtime.research_tools import web_read

    schema = function_schema(web_read, GenerateJsonSchema, takes_ctx=True).json_schema

    assert not {'target', 'url'} & set(schema.get('required', []))
    assert {'target', 'url'} <= set(schema['properties'])
