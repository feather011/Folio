from uuid import uuid4

from folio.agent_runtime.source_ledger import SourceLedger
from folio.agent_runtime.curator_coverage import CuratorRunCoverage
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from tests.test_agent_run_admission import run_admission_db  # noqa: F401


def test_coverage_counts_only_delivered_current_run_results_and_deduplicates():
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    source = ledger.register_formal(origin='tool', page_id=page, revision_id=revision, granularity='page')
    alias = ledger.alias_for(source)
    coverage = CuratorRunCoverage(ledger)
    full = {'page_id': str(page), 'source_id': alias, 'blocks': [{'id': 'p'}]}
    coverage.prepare('read_page', 'one', full)
    assert coverage.snapshot()['full_pages'] == 0
    coverage.observe([ModelRequest(parts=[ToolReturnPart('read_page', full, tool_call_id='one')])])
    coverage.prepare('read_page', 'two', full)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('read_page', full, tool_call_id='two')])])
    assert coverage.snapshot()['full_pages'] == 1
    # A modified or compacted return is not proof that the original body was delivered.
    coverage.prepare('read_page', 'three', full)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('read_page', {'status': 'omitted'}, tool_call_id='three')])])
    assert coverage.snapshot()['full_pages'] == 1


def test_coverage_distinguishes_inspection_excerpts_full_and_unrecognized_history():
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    source = ledger.register_formal(origin='tool', page_id=page, revision_id=revision, granularity='page')
    alias = ledger.alias_for(source)
    coverage = CuratorRunCoverage(ledger)
    inspection = {'coverage': {'scope_page_count': 3, 'inspected_page_count': 3,
                               'unavailable_page_count': 0, 'status': 'complete', 'stop_reason': 'none'},
                  'findings': []}
    excerpt = {'pages': [{'source_id': alias, 'excerpt': 'some text'}]}
    coverage.prepare('inspect_knowledge', 'inspection', inspection)
    coverage.prepare_inspection('inspection', [(uuid4(), uuid4()) for _ in range(3)])
    coverage.prepare('compare_pages', 'compare', excerpt)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('inspect_knowledge', inspection, tool_call_id='inspection'),
                                          ToolReturnPart('compare_pages', excerpt, tool_call_id='compare')])])
    result = coverage.snapshot()
    assert result['structural_pages'] == 3
    assert result['excerpt_pages'] == 1
    assert result['full_pages'] == 0
    coverage.observe([ModelRequest(parts=[ToolReturnPart('compare_pages', excerpt, tool_call_id='old-run')])])
    assert coverage.snapshot() == result


def test_excerpt_and_full_categories_are_independent_and_revision_scoped():
    from hashlib import sha256
    from folio.evidence_domain import EvidenceSpan
    ledger = SourceLedger()
    page, old_revision, new_revision = uuid4(), uuid4(), uuid4()
    span = EvidenceSpan(block_id='a', block_path=(0,), text_path=('content', 0, 'text'),
                        start_cp=0, end_cp=1, fragment_hash=sha256('甲'.encode()).hexdigest())
    first = ledger.register_formal(origin='tool', page_id=page, revision_id=old_revision,
                                   granularity='fragment', spans=(span,))
    second = ledger.register_formal(origin='tool', page_id=page, revision_id=new_revision,
                                    granularity='page')
    excerpt = {'pages': [{'source_id': ledger.alias_for(first), 'excerpt': '甲'}]}
    body = {'source_id': ledger.alias_for(second), 'blocks': [{'id': 'a'}]}
    coverage = CuratorRunCoverage(ledger)
    coverage.prepare('compare_pages', 'one', excerpt)
    coverage.prepare('read_page', 'two', body)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('compare_pages', excerpt, tool_call_id='one'),
                                          ToolReturnPart('read_page', body, tool_call_id='two')])])
    assert coverage.snapshot()['excerpt_pages'] == 1
    assert coverage.snapshot()['full_pages'] == 1
    assert (page, old_revision) in coverage.excerpts and (page, new_revision) in coverage.full


def test_multiple_fragments_on_one_revision_count_one_page():
    from hashlib import sha256
    from folio.evidence_domain import EvidenceSpan
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    coverage = CuratorRunCoverage(ledger)
    for index, value in enumerate(('甲', '乙')):
        span = EvidenceSpan(block_id=f'b{index}', block_path=(index,), text_path=('content', 0, 'text'),
                            start_cp=0, end_cp=1, fragment_hash=sha256(value.encode()).hexdigest())
        identity = ledger.register_formal(origin='tool', page_id=page, revision_id=revision,
                                          granularity='fragment', spans=(span,))
        output = {'pages': [{'source_id': ledger.alias_for(identity), 'excerpt': value}]}
        call = f'c{index}'
        coverage.prepare('compare_pages', call, output)
        coverage.observe([ModelRequest(parts=[ToolReturnPart('compare_pages', output, tool_call_id=call)])])
    assert coverage.snapshot()['excerpt_pages'] == 1


def test_search_candidates_do_not_count_as_delivered_evidence():
    from hashlib import sha256
    from folio.evidence_domain import EvidenceSpan
    ledger = SourceLedger()
    span = EvidenceSpan(block_id='a', block_path=(0,), text_path=('content', 0, 'text'),
                        start_cp=0, end_cp=1, fragment_hash=sha256('甲'.encode()).hexdigest())
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='fragment', spans=(span,))
    output = {'candidates': [{'source_id': ledger.alias_for(source), 'text': '甲'}]}
    coverage = CuratorRunCoverage(ledger)
    coverage.prepare('search_keywords', 'search', output)
    coverage.observe([ModelRequest(parts=[ToolReturnPart('search_keywords', output, tool_call_id='search')])])
    assert coverage.snapshot()['excerpt_pages'] == 0


def test_repeated_inspection_counts_distinct_page_revisions():
    coverage = CuratorRunCoverage(SourceLedger())
    first, second, revision = uuid4(), uuid4(), uuid4()
    report = {'coverage': {'scope_page_count': 2, 'inspected_page_count': 2,
                           'unavailable_page_count': 0, 'status': 'complete', 'stop_reason': 'none'},
              'findings': []}
    for call in ('a', 'b'):
        coverage.prepare_inspection(call, [(first, revision), (second, revision)])
        coverage.prepare('inspect_knowledge', call, report)
        coverage.observe([ModelRequest(parts=[ToolReturnPart('inspect_knowledge', report, tool_call_id=call)])])
    assert coverage.snapshot()['structural_pages'] == 2


def test_legacy_or_invalid_counters_are_unknown_not_zero():
    from folio.agent_runtime.curator_coverage import decode_curator_counters
    assert decode_curator_counters({}) is None
    valid = CuratorRunCoverage(SourceLedger()).counters()
    assert decode_curator_counters(valid) == valid
    assert decode_curator_counters({**valid, 'curator_full_pages': -1}) is None
    assert decode_curator_counters({**valid, 'curator_candidate_targets': 1}) is None


def test_curator_real_gateway_records_delivery_in_committed_answer(run_admission_db):
    import asyncio
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
    from folio.run_tool_gateway import RunToolGateway
    from tests.test_agent_request_budget import DeterministicCounter
    from tests.test_curator_inspection import _curator_run
    from pydantic_ai.models.test import TestModel

    engine, actor, context, session, service = run_admission_db
    KnowledgeTreeService(engine).create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='A'))
    run = _curator_run(engine, actor, context, session, service)
    deps = ToolDependencies(actor, context, session, run.run_id, 1, RunToolGateway(service), SourceLedger(),
                            capability_ids=('inspect_knowledge',), mode_id='curator')
    model = TestModel(call_tools=['inspect_knowledge'], custom_output_text='NO_RECOMMENDATIONS')
    core = CoreRun(model, policy=SearchPolicy(mode_id='curator', scope_mode='workspace',
        keyword_enabled=False, semantic_enabled=False), deps=deps,
        counter=DeterministicCounter(model, [10, 10]), budget=RequestBudget(1000, 100, 10))
    result = asyncio.run(core.run('检查结构'))
    assert deps.curator_coverage.snapshot()['structural_pages'] == 1
    assert result.output.outcome == 'no_recommendations'
    assert deps.curator_coverage.counters()['curator_full_pages'] == 0


def test_budget_rejection_does_not_count_undelivered_inspection(run_admission_db):
    import asyncio
    import pytest
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import RequestBudget, RequestBudgetExceeded
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
    from folio.run_tool_gateway import RunToolGateway
    from tests.test_agent_request_budget import DeterministicCounter
    from tests.test_curator_inspection import _curator_run
    from pydantic_ai.models.test import TestModel

    engine, actor, context, session, service = run_admission_db
    KnowledgeTreeService(engine).create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='A'))
    run = _curator_run(engine, actor, context, session, service)
    deps = ToolDependencies(actor, context, session, run.run_id, 1, RunToolGateway(service), SourceLedger(),
                            capability_ids=('inspect_knowledge',), mode_id='curator')
    model = TestModel(call_tools=['inspect_knowledge'], custom_output_text='NO_RECOMMENDATIONS')
    core = CoreRun(model, policy=SearchPolicy(mode_id='curator', scope_mode='workspace',
        keyword_enabled=False, semantic_enabled=False), deps=deps,
        counter=DeterministicCounter(model, [10, 5000]), budget=RequestBudget(1000, 100, 10))
    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(core.run('检查结构'))
    assert deps.curator_coverage.snapshot()['structural_pages'] is None


def test_selected_page_comparison_needs_no_workspace_inspection(run_admission_db):
    import asyncio
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
    from folio.run_tool_gateway import RunToolGateway
    from tests.test_agent_request_budget import DeterministicCounter
    from tests.test_curator_inspection import _curator_run
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    engine, actor, context, session, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    pages = [tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title=title))
             for title in ('A', 'B')]
    for page in pages:
        tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=[{
            'id': 'b', 'type': 'paragraph', 'props': {}, 'children': [],
            'content': [{'type': 'text', 'text': '可比较的内容', 'styles': {}}]}]))
    run = _curator_run(engine, actor, context, session, service,
                       mentions=tuple((page.id, 'page') for page in pages))
    deps = ToolDependencies(actor, context, session, run.run_id, 1, RunToolGateway(service), SourceLedger(),
                            capability_ids=('compare_pages',), mode_id='curator')
    def respond(messages, _info):
        if not any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            return ModelResponse(parts=[ToolCallPart('compare_pages', {'page_ids': [str(p.id) for p in pages]})])
        result = next(part.content for message in messages for part in message.parts
                      if isinstance(part, ToolReturnPart) and part.tool_name == 'compare_pages')
        return ModelResponse(parts=[TextPart('两篇材料可作比较。' + ''.join(
            f"[[cite:{item['source_id']}]]" for item in result['pages']))])
    model = FunctionModel(respond, model_name='curator-targeted')
    core = CoreRun(model, policy=SearchPolicy(mode_id='curator', scope_mode='workspace',
        keyword_enabled=False, semantic_enabled=False), deps=deps,
        counter=DeterministicCounter(model, [10, 10]), budget=RequestBudget(1000, 100, 10))
    answer = asyncio.run(core.run('比较所选页面'))
    assert answer.output.outcome == 'analysis'
    assert deps.curator_coverage.snapshot()['structural_pages'] is None
    assert deps.curator_coverage.snapshot()['excerpt_pages'] == 2
