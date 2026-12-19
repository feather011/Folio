from uuid import uuid4
from datetime import UTC, datetime
from types import SimpleNamespace
from hashlib import sha256

import pytest

from folio.agent_runtime.final_output import (
    AnswerCitation, ExternalCitationQuote, StructuredAnswer, resolve_answer_citations,
    resolve_document_external_sources,
)
from folio.document_citation_domain import DocumentCitation, DocumentCitationSource
from folio.agent_runtime.source_ledger import SourceLedger
from folio.agent_runtime.core_adapter import curator_model_settings


def test_inline_research_sources_are_selected_and_positioned_without_model_mapping():
    from folio.agent_runtime.final_output import ResearchInlineAnswer, resolve_inline_research_answer
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    alias = ledger.alias_for(source)
    answer = resolve_inline_research_answer(ResearchInlineAnswer(text=f'😀结论[[cite:{alias}]]，再次引用[[cite:{alias}]]'), ledger, {})
    assert answer.text == '😀结论，再次引用'
    assert [citation.offset_cp for citation in answer.citations] == [3, 8]
    assert all(citation.source_ids == (source,) for citation in answer.citations)
    assert len(resolve_answer_citations(answer, ledger)[0]) == 1


def test_inline_research_rejects_unknown_or_metadata_identity():
    from folio.agent_runtime.final_output import ResearchInlineAnswer, resolve_inline_research_answer
    ledger = SourceLedger()
    metadata = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                      granularity='page', metadata_only=True)
    for alias in ('sunknown', ledger.alias_for(metadata)):
        with pytest.raises(ValueError):
            resolve_inline_research_answer(ResearchInlineAnswer(text=f'结论[[cite:{alias}]]'), ledger, {})


def test_inline_research_public_quote_requires_exact_delivered_excerpt():
    from folio.agent_runtime.final_output import ResearchInlineAnswer, resolve_inline_research_answer
    ledger = SourceLedger()
    source = ledger.register_external(provider='fixture', requested_url='https://example.test',
        final_url='https://example.test', title='资料', content_fingerprint='a' * 64, fetched_at=datetime.now(UTC))
    alias = ledger.alias_for(source)
    pages = {source: SimpleNamespace(text='第一段公开原文。')}
    answer = ResearchInlineAnswer(text=f'结论[[cite:{alias}]]', external_quotes=[{'source_id': alias, 'quote': '公开原文'}])
    resolved = resolve_inline_research_answer(answer, ledger, pages)
    assert resolved.citations[0].external_quotes[0].quote == '公开原文'
    with pytest.raises(ValueError):
        resolve_inline_research_answer(ResearchInlineAnswer(text=answer.text), ledger, pages)
    with pytest.raises(ValueError):
        resolve_inline_research_answer(answer.model_copy(update={'external_quotes': (
            ExternalCitationQuote(source_id=alias, quote='伪造内容'),)}), ledger, pages)


def test_inline_research_rejects_quote_outside_delivered_web_excerpt():
    from folio.agent_runtime.final_output import ResearchInlineAnswer, resolve_inline_research_answer
    from folio.agent_runtime.web_research import MAX_MODEL_EXCERPT_CHARS
    ledger = SourceLedger()
    source = ledger.register_external(provider='fixture', requested_url='https://example.test',
        final_url='https://example.test', title='资料', content_fingerprint='a' * 64, fetched_at=datetime.now(UTC))
    alias = ledger.alias_for(source)
    page = SimpleNamespace(text='甲' * MAX_MODEL_EXCERPT_CHARS + '未交付的原文')
    answer = ResearchInlineAnswer(text=f'结论[[cite:{alias}]]',
        external_quotes=[{'source_id': alias, 'quote': '未交付的原文'}])
    with pytest.raises(ValueError):
        resolve_inline_research_answer(answer, ledger, {source: page})


def test_inline_research_output_runs_in_pydantic_agent_and_yields_verified_citation():
    import asyncio
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.final_output import ResearchInlineAnswer
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from tests.test_agent_tool_adapter import DeterministicCounter
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    attempts = []
    def respond(_messages, info):
        attempts.append(info)
        text = '结论' if len(attempts) == 1 else f'结论[[cite:{ledger.alias_for(source)}]]'
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
            {'text': text})])
    model = FunctionModel(respond, model_name='inline-research')
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(),
        uuid4(), 1, SimpleNamespace(revalidate_sources=lambda *_a, **_k: None), ledger, mode_id='research')
    core = CoreRun(model, policy=SearchPolicy(mode_id='research', scope_mode='disabled',
        keyword_enabled=False, semantic_enabled=False), deps=deps,
        counter=DeterministicCounter(model, [10] * 4), budget=RequestBudget(100, 10, 5),
        output_type=ResearchInlineAnswer)
    answer = asyncio.run(core.agent.run('问题', deps=deps, usage_limits=core.limits)).output
    assert len(attempts) == 2
    assert isinstance(answer, StructuredAnswer)
    assert answer.citations[0].source_ids == (source,)


def test_editing_final_citation_resolves_selected_alias_before_validation():
    import asyncio
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from tests.test_agent_tool_adapter import DeterministicCounter

    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    alias = ledger.alias_for(source)
    def respond(_messages, info):
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args={
            'text': '结论', 'citations': [{'anchor_key': 'a', 'offset_cp': 0, 'source_ids': [alias]}],
        })])
    model = FunctionModel(respond, model_name='editing-citation-alias')
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(),
                            uuid4(), 1, SimpleNamespace(revalidate_sources=lambda *_a, **_k: None),
                            ledger, mode_id='editing')
    core = CoreRun(model, policy=SearchPolicy(mode_id='editing', scope_mode='disabled',
                   keyword_enabled=False, semantic_enabled=False), deps=deps,
                   counter=DeterministicCounter(model, [10] * 4), budget=RequestBudget(100, 10, 5),
                   output_type=StructuredAnswer)
    answer = asyncio.run(core.agent.run('编辑', deps=deps, usage_limits=core.limits)).output
    assert answer.citations[0].source_ids == (source,)


def test_research_citation_offset_is_derived_from_unicode_marker():
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    source = uuid4()
    answer = ResearchAnswer.model_validate({
        'text': '资料😀[[cite:a]]结论', 'outcome': 'partial',
        'citations': [{'anchor_key': 'a', 'source_ids': [str(source)]}],
    })
    normalized = normalize_research_citation_markers(answer)
    assert normalized.text == '资料😀结论'
    assert normalized.citations[0].offset_cp == 3
    assert normalized.citations[0].source_ids == (str(source),)


def test_curator_receipt_uses_only_the_staged_plan_and_its_chosen_sources():
    from folio.agent_runtime.final_output import finish_curator_answer
    from folio.curation_domain import CurationActionCandidate, CurationPlanCandidate
    from folio.curator_domain import CuratorSourceRef

    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    selected = ledger.register_formal(origin="tool", page_id=page, revision_id=revision, granularity="page")
    ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    source = CuratorSourceRef(page_id=page, revision_id=revision, revision_number=2)
    action = CurationActionCandidate(action_id=uuid4(), action_type="set_tag", target_id=page,
                                    operation={"tag_name": "园艺", "present": True}, target_basis={},
                                    sources=(source,))
    plan = CurationPlanCandidate(plan_id=uuid4(), summary="按笔记内容补充园艺标签",
                                 actions=(action,), scope_basis=(source,))
    answer = finish_curator_answer("没有任何方案。[[cite:unknown]]", plan, ledger)
    assert answer.outcome == "plan"
    assert "待审核" in answer.text and "按笔记内容补充园艺标签" in answer.text
    assert "没有任何方案" not in answer.text
    assert answer.citations[0].source_ids == (selected,)
    assert resolve_answer_citations(answer, ledger)[0][0].revision_id == revision


def test_curator_mixed_task_keeps_recommendations_and_authoritative_plan():
    from folio.agent_runtime.final_output import finish_curator_answer
    from folio.curation_domain import CurationActionCandidate, CurationPlanCandidate
    from folio.curator_domain import CuratorRecommendation, CuratorSourceRef
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    selected = ledger.register_formal(origin='tool', page_id=page, revision_id=revision, granularity='page')
    source = CuratorSourceRef(page_id=page, revision_id=revision, revision_number=2)
    action = CurationActionCandidate(action_id=uuid4(), action_type='set_tag', target_id=page,
                                     operation={'tag_name': '主题', 'present': True}, target_basis={}, sources=(source,))
    plan = CurationPlanCandidate(plan_id=uuid4(), summary='待审操作', actions=(action,), scope_basis=(source,))
    recommendation = CuratorRecommendation(recommendation_id=uuid4(), kind='suggested_tag',
                                             summary='可补充分类理由', suggested_value='主题', sources=(source,))
    answer = finish_curator_answer('模型不拥有方案状态', plan, ledger, (recommendation,))
    assert answer.outcome == 'plan' and '待审核' in answer.text
    assert '可补充分类理由' in answer.text
    assert all(c.source_ids == (selected,) for c in answer.citations)


def test_curator_no_plan_status_and_citations_are_validated_in_native_text_output():
    import asyncio
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from tests.test_agent_request_budget import DeterministicCounter

    calls = []
    def respond(_messages, info):
        calls.append(1)
        assert not info.output_tools
        text = '整理依据。[[cite:unknown]]' if len(calls) == 1 else 'INSUFFICIENT_MATERIAL'
        return ModelResponse(parts=[TextPart(text)])
    model = FunctionModel(respond, model_name='curator-plan-status-test')
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(),
                            uuid4(), 1, SimpleNamespace(revalidate_sources=lambda *_a, **_k: None),
                            SourceLedger(), mode_id='curator')
    core = CoreRun(model, policy=SearchPolicy(mode_id='curator', scope_mode='disabled',
                   keyword_enabled=False, semantic_enabled=False), deps=deps,
                   counter=DeterministicCounter(model, [1] * 5), budget=RequestBudget(100, 10, 5),
                   output_type=StructuredAnswer)
    answer = asyncio.run(core.agent.run('检查资料', deps=deps, usage_limits=core.limits)).output
    assert answer.outcome == 'insufficient_material'
    assert answer.text == '资料不足，本轮没有生成可审核的整理方案。'
    assert len(calls) == 2


def test_curator_analysis_uses_inline_sources_with_server_owned_status():
    from folio.agent_runtime.final_output import finish_curator_answer
    ledger = SourceLedger()
    source = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    second = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    answer = finish_curator_answer(f"适合加上园艺标签。[[cite:{source}]][[cite:{second}]]", None, ledger)
    assert answer.text.startswith("本轮没有生成可审核的整理方案。")
    assert answer.text.endswith("适合加上园艺标签。")
    assert len(answer.citations) == 1
    assert answer.citations[0].source_ids == (source, second)
    assert answer.citations[0].offset_cp == len(answer.text)
    assert resolve_answer_citations(answer, ledger)[2][0].message_offset == len(answer.text)


def test_curator_only_reports_verified_recommendations_when_no_plan_was_staged():
    from folio.agent_runtime.final_output import finish_curator_answer
    from folio.curator_domain import CuratorRecommendation, CuratorSourceRef

    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    source = ledger.register_formal(origin="tool", page_id=page, revision_id=revision, granularity="page")
    recommendation = CuratorRecommendation(
        recommendation_id=uuid4(), kind="suggested_tag", summary="笔记记录了浇水时段。",
        suggested_value="浇水", sources=(CuratorSourceRef(page_id=page, revision_id=revision, revision_number=2),),
    )
    answer = finish_curator_answer("标签方案（已暂存，供审核）", None, ledger, (recommendation,))
    assert answer.text.startswith("本轮没有生成可审核的整理方案。")
    assert "已暂存" not in answer.text
    assert "笔记记录了浇水时段。" in answer.text
    assert answer.citations[0].source_ids == (source,)


def test_research_ignores_model_supplied_offset_and_uses_marker():
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    answer = ResearchAnswer.model_validate({
        'text': '甲[[cite:a]]乙', 'outcome': 'partial',
        'citations': [{'anchor_key': 'a', 'offset_cp': 999, 'source_ids': [str(uuid4())]}],
    })
    assert normalize_research_citation_markers(answer).citations[0].offset_cp == 1


def test_research_accepts_single_item_list_wrapper_without_trusting_source():
    from folio.agent_runtime.final_output import normalize_research_citation_markers, resolve_research_source_aliases
    from folio.agent_runtime.research_strategy import ResearchAnswer
    answer = ResearchAnswer.model_validate({
        'text': '甲[[cite:a]]乙', 'outcome': 'partial',
        'citations': [{'anchor_key': 'a', 'source_ids': {'item': ['unknown']}}],
        'assessments': [{'dimension_id': 'a', 'status': 'partial',
                         'source_ids': {'item': ['unknown']}, 'relevance': '相关',
                         'quality': '不足', 'consistency': '未知', 'gap': '资料不足',
                         'limitations': {'item': ['缺少证据']}}],
    })
    assert answer.assessments[0].limitations == ('缺少证据',)
    with pytest.raises(ValueError):
        resolve_research_source_aliases(normalize_research_citation_markers(answer), SourceLedger())
    with pytest.raises(ValueError):
        ResearchAnswer.model_validate({'text': '甲[[cite:a]]', 'outcome': 'partial',
            'citations': [{'anchor_key': 'a', 'source_ids': {'item': ['unknown'], 'extra': 'ignored'}}]})
    with pytest.raises(ValueError):
        ResearchAnswer.model_validate({'text': '甲[[cite:a]]', 'outcome': 'partial',
            'citations': [{'anchor_key': 'a', 'source_ids': {'item': ['unknown'] * 65}}]})


def test_research_citation_markers_become_unicode_offsets():
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    a, b = uuid4(), uuid4()
    answer = ResearchAnswer(text='中文😀结论[[cite:a]]和补充[[cite:b]]', outcome='partial', gaps=[], citations=(
        AnswerCitation(anchor_key='a', offset_cp=0, source_ids=(a,)),
        AnswerCitation(anchor_key='b', offset_cp=0, source_ids=(b,)),
    ))
    normalized = normalize_research_citation_markers(answer)
    assert normalized.text == '中文😀结论和补充'
    assert [c.offset_cp for c in normalized.citations] == [5, 8]
    assert '[[cite:a]]' in answer.text


@pytest.mark.parametrize('text', [
    '结论', '结论[[cite:b]]', '结论[[cite:a]] `[[cite:a]]`',
    '结论 `[[cite:a]]`', '结论[[cite:a',
])
def test_research_citation_markers_reject_ambiguous_or_missing_anchors(text):
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    answer = ResearchAnswer(text=text, outcome='partial', gaps=[], citations=(
        AnswerCitation(anchor_key='a', offset_cp=0, source_ids=(uuid4(),)),
    ))
    with pytest.raises(ValueError):
        normalize_research_citation_markers(answer)


def test_repeated_research_marker_creates_separate_stable_anchors():
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    source = uuid4()
    answer = ResearchAnswer(text='甲[[cite:a]]乙[[cite:a]]', outcome='partial', gaps=[], citations=(
        AnswerCitation(anchor_key='a', offset_cp=0, source_ids=(source,)),
    ))
    result = normalize_research_citation_markers(answer)
    assert result.text == '甲乙'
    assert [item.offset_cp for item in result.citations] == [1, 2]
    assert [item.anchor_key for item in result.citations] == ['a', 'a:2']
    assert all(item.source_ids == (source,) for item in result.citations)


def test_research_marker_expansion_is_bounded():
    from folio.agent_runtime.final_output import normalize_research_citation_markers
    from folio.agent_runtime.research_strategy import ResearchAnswer
    answer = ResearchAnswer(text='[[cite:a]]' * 101, outcome='partial', gaps=[], citations=(
        AnswerCitation(anchor_key='a', offset_cp=0, source_ids=(uuid4(),)),
    ))
    with pytest.raises(ValueError):
        normalize_research_citation_markers(answer)


def test_research_answer_invalid_citation_is_retried_by_native_core():
    import asyncio
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.core_adapter import CoreRun
    from folio.agent_runtime.research_strategy import ResearchAnswer
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.tool_adapter import ToolDependencies
    from folio.context_domain import SearchPolicy
    from tests.test_agent_request_budget import DeterministicCounter

    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    responses = []
    feedback = []
    def respond(messages, info):
        responses.append(len(messages))
        feedback.append(str(messages))
        citation = {'anchor_key': 'a', 'offset_cp': 0, 'source_ids': [str(source)]}
        if len(responses) == 1:
            citation['external_quotes'] = [{'source_id': str(source), 'quote': 'not external'}]
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name,
            args={'text': 'Answer[[cite:a]]', 'outcome': 'partial', 'gaps': [], 'citations': [citation]})])
    model = FunctionModel(respond, model_name='citation-retry-test')
    gateway = SimpleNamespace(revalidate_sources=lambda *_a, **_k: None)
    deps = ToolDependencies(SimpleNamespace(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(),
                            uuid4(), 1, gateway, ledger)
    core = CoreRun(model, policy=SearchPolicy(mode_id='research', scope_mode='disabled',
                       keyword_enabled=False, semantic_enabled=False), deps=deps,
                   counter=DeterministicCounter(model, [1] * 5), budget=RequestBudget(100, 10, 5),
                   output_type=ResearchAnswer)
    answer = asyncio.run(core.agent.run('question', deps=deps, usage_limits=core.limits)).output
    assert len(responses) == 2
    assert 'external_quotes must be empty for formal sources' in feedback[1]
    assert len(resolve_answer_citations(answer, ledger)[2]) == 1


def test_curator_deepseek_settings_preserve_output_limit_and_other_providers():
    original = {"max_tokens": 2048, "temperature": 0.2}
    assert curator_model_settings(original, deepseek=True) == {
        **original, "openai_reasoning_effort": "none",
    }
    assert curator_model_settings(original, deepseek=False) == original
    assert original == {"max_tokens": 2048, "temperature": 0.2}


def test_metadata_citation_rejected_even_after_read_of_same_revision():
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    metadata = ledger.register_formal(origin="tool", page_id=page, revision_id=revision,
                                      granularity="page", evidence_eligible=False)
    answer = StructuredAnswer(text="发现", citations=(AnswerCitation(anchor_key="a", offset_cp=0,
                                                                        source_ids=(metadata,)),))
    with pytest.raises(ValueError):
        resolve_answer_citations(answer, ledger)
    read = ledger.register_formal(origin="tool", page_id=page, revision_id=revision, granularity="page")
    with pytest.raises(ValueError):
        resolve_answer_citations(answer, ledger)
    selected = StructuredAnswer(text="发现", citations=(AnswerCitation(anchor_key="a", offset_cp=0,
                                                                        source_ids=(read,)),))
    evidence, _, _ = resolve_answer_citations(selected, ledger)
    assert len(evidence) == 1 and evidence[0].revision_id == revision
    both = StructuredAnswer(text="发现", citations=(AnswerCitation(anchor_key="a", offset_cp=0,
                                                                      source_ids=(metadata, read)),))
    with pytest.raises(ValueError):
        resolve_answer_citations(both, ledger)
    ledger.register_formal(origin="tool", page_id=page, revision_id=revision, granularity="page")
    with pytest.raises(ValueError):
        resolve_answer_citations(answer, ledger)


def test_structured_anchors_resolve_only_actual_ledger_sources_and_reuse_evidence():
    ledger = SourceLedger()
    first = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    second = ledger.register_formal(origin="focus", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    answer = StructuredAnswer(text="第一个结论😀，第二个结论。", citations=(
        AnswerCitation(anchor_key="a", offset_cp=5, source_ids=(first, second)),
        AnswerCitation(anchor_key="b", offset_cp=11, source_ids=(first,)),
    ))
    evidence, external, citations = resolve_answer_citations(answer, ledger)
    assert len(evidence) == 2
    assert external == ()
    assert citations[0].evidence_indexes == (0, 1) and citations[1].evidence_indexes == (0,)
    forged = StructuredAnswer(text="text", citations=(AnswerCitation(anchor_key="a", offset_cp=0,
                                                                      source_ids=(uuid4(),)),))
    with pytest.raises(ValueError):
        resolve_answer_citations(forged, ledger)


def test_external_citation_requires_exact_quote_from_a_run_read_source():
    ledger = SourceLedger()
    source = ledger.register_external(
        provider="tavily", requested_url="https://example.org/a", final_url="https://example.org/a",
        title="Example", content_fingerprint="a" * 64, fetched_at=datetime.now(UTC),
    )
    answer = StructuredAnswer(text="结论。", citations=(AnswerCitation(
        anchor_key="finding", offset_cp=0, source_ids=(source,),
        external_quotes=(ExternalCitationQuote(source_id=source, quote="模型生成的句子"),),
    ),))
    with pytest.raises(ValueError, match="exact substring"):
        resolve_answer_citations(answer, ledger, {source: SimpleNamespace(text="真实页面正文")})

    quote = "页面原文😀"
    answer = answer.model_copy(update={"citations": (AnswerCitation(
        anchor_key="finding", offset_cp=0, source_ids=(source,),
        external_quotes=(ExternalCitationQuote(source_id=source, quote=quote),),
    ),)})
    evidence, external, citations = resolve_answer_citations(
        answer, ledger, {source: SimpleNamespace(text=f"开头 {quote} 结尾")},
    )
    assert evidence == ()
    assert external[0].excerpts[0].quote == quote
    assert external[0].excerpts[0].start_cp == len("开头 ")
    assert external[0].excerpts[0].excerpt_hash == sha256(quote.encode("utf-8")).hexdigest()
    assert citations[0].external_indexes == (0,)


def test_document_candidate_citations_retain_external_sources_without_chat_citation():
    ledger = SourceLedger()
    source = ledger.register_external(
        provider="tavily", requested_url="https://example.org/a", final_url="https://example.org/a",
        title="Example", content_fingerprint="b" * 64, fetched_at=datetime.now(UTC),
    )
    quote = "文档采用分章节构建。"
    document_citation = DocumentCitation(citation_id=uuid4(), sources=(DocumentCitationSource(
        source_id=source, source_kind="external", provider="tavily", source_url="https://example.org/a",
        title="Example", excerpt=quote,
    ),))

    evidence = resolve_document_external_sources(
        (document_citation,), ledger, {source: SimpleNamespace(text=f"原文：{quote} 后续内容")},
    )

    assert len(evidence) == 1
    assert evidence[0].source_id == source
    assert evidence[0].excerpts[0].quote == quote
    assert evidence[0].excerpts[0].start_cp == len("原文：")


def test_invalid_offsets_and_duplicate_anchors_are_rejected():
    source = uuid4()
    with pytest.raises(ValueError):
        StructuredAnswer(text="x", citations=(AnswerCitation(anchor_key="a", offset_cp=2,
                                                               source_ids=(source,)),))
    with pytest.raises(ValueError):
        StructuredAnswer(text="x", citations=(AnswerCitation(anchor_key="a", offset_cp=0, source_ids=(source,)),
                                               AnswerCitation(anchor_key="a", offset_cp=1, source_ids=(source,))))


def test_research_alias_citation_maps_only_selected_eligible_run_source():
    from folio.agent_runtime.final_output import resolve_research_source_aliases, resolve_answer_citations
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    source = ledger.register_formal(origin='tool', page_id=page, revision_id=revision, granularity='page')
    alias = ledger.alias_for(source)
    answer = ResearchAnswer(text='结论[[cite:a]]', outcome='partial', citations=(
        {'anchor_key':'a', 'offset_cp':0, 'source_ids':[alias]},))
    canonical = resolve_research_source_aliases(answer, ledger)
    evidence, _, citations = resolve_answer_citations(canonical, ledger)
    assert canonical.citations[0].source_ids == (source,)
    assert evidence[0].page_id == page and citations[0].evidence_indexes == (0,)
    with pytest.raises(ValueError):
        resolve_research_source_aliases(answer, SourceLedger())


def test_alias_mapping_preserves_selected_source_even_when_claim_is_unrelated():
    """身份映射可验证选择来源，但不能代替结论与正文的语义支持判断。"""
    from folio.agent_runtime.final_output import resolve_research_source_aliases, resolve_answer_citations
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    code_page, checklist_page = uuid4(), uuid4()
    code = ledger.register_formal(origin='tool', page_id=code_page, revision_id=uuid4(), granularity='page')
    checklist = ledger.register_formal(origin='tool', page_id=checklist_page, revision_id=uuid4(), granularity='page')
    code_alias, checklist_alias = ledger.alias_for(code), ledger.alias_for(checklist)
    answer = ResearchAnswer(text='过滤私有记录[[cite:a]]', outcome='partial', citations=(
        {'anchor_key': 'a', 'offset_cp': 0, 'source_ids': [checklist_alias]},))
    canonical = resolve_research_source_aliases(answer, ledger)
    evidence, _, citations = resolve_answer_citations(canonical, ledger)
    assert ledger.resolve_reference(code_alias) == code
    assert canonical.citations[0].source_ids == (checklist,)
    assert evidence[citations[0].evidence_indexes[0]].page_id == checklist_page
    assert checklist_page != code_page


def test_research_multiple_alias_markers_preserve_model_source_order():
    """多来源和重复锚点转换时，每个引用都保留模型明确选择的页面身份。"""
    from folio.agent_runtime.final_output import (
        normalize_research_citation_markers, resolve_research_source_aliases, resolve_answer_citations,
    )
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    pages = [uuid4(), uuid4(), uuid4()]
    sources = [ledger.register_formal(origin='tool', page_id=p, revision_id=uuid4(), granularity='page')
               for p in pages]
    aliases = [ledger.alias_for(s) for s in sources]
    answer = ResearchAnswer(text='第一句[[cite:a]]第二句[[cite:b]]再次第一句[[cite:a]]', outcome='partial', citations=(
        {'anchor_key': 'a', 'offset_cp': 0, 'source_ids': [aliases[2], aliases[0]]},
        {'anchor_key': 'b', 'offset_cp': 0, 'source_ids': [aliases[1]]},
    ))
    normalized = normalize_research_citation_markers(resolve_research_source_aliases(answer, ledger))
    evidence, _, citations = resolve_answer_citations(normalized, ledger)
    assert [item.anchor_key for item in citations] == ['a', 'b', 'a:2']
    assert [[evidence[i].page_id for i in item.evidence_indexes] for item in citations] == [
        [pages[2], pages[0]], [pages[1]], [pages[2], pages[0]],
    ]


def test_research_alias_does_not_convert_unread_metadata_to_evidence():
    from folio.agent_runtime.final_output import resolve_research_source_aliases, resolve_answer_citations
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='page', evidence_eligible=False)
    answer = ResearchAnswer(text='结论[[cite:a]]', outcome='partial', citations=(
        {'anchor_key':'a', 'offset_cp':0, 'source_ids':[ledger.alias_for(source)]},))
    with pytest.raises(ValueError):
        resolve_answer_citations(resolve_research_source_aliases(answer, ledger), ledger)


def test_research_alias_and_uuid_for_same_source_are_not_two_citations():
    from folio.agent_runtime.final_output import resolve_research_source_aliases
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    answer = ResearchAnswer(text='结论[[cite:a]]', outcome='partial', citations=(
        {'anchor_key':'a', 'offset_cp':0, 'source_ids':[ledger.alias_for(source), str(source)]},))
    with pytest.raises(ValueError, match='unique'):
        resolve_research_source_aliases(answer, ledger)


def test_research_external_alias_retains_exact_quote_validation():
    from folio.agent_runtime.final_output import resolve_research_source_aliases
    from folio.agent_runtime.research_strategy import ResearchAnswer
    ledger = SourceLedger()
    source = ledger.register_external(provider='test', requested_url='https://example.org/',
        final_url='https://example.org/', title='synthetic', content_fingerprint='a'*64,
        fetched_at=datetime.now(UTC))
    alias = ledger.alias_for(source)
    answer = ResearchAnswer(text='结论[[cite:a]]', outcome='partial', citations=(
        {'anchor_key':'a', 'offset_cp':0, 'source_ids':[alias],
         'external_quotes':[{'source_id':alias, 'quote':'真实原文'}]},))
    canonical = resolve_research_source_aliases(answer, ledger)
    _, external, citations = resolve_answer_citations(canonical, ledger, {source:SimpleNamespace(text='前文真实原文后文')})
    assert external[0].excerpts[0].quote == '真实原文' and citations[0].external_indexes == (0,)
    with pytest.raises(ValueError, match='exact substring'):
        resolve_answer_citations(canonical, ledger, {source:SimpleNamespace(text='不包含引用')})
