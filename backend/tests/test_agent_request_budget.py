import asyncio
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import RequestUsage
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.tools import ToolDefinition
from tokenizers import Tokenizer, models, pre_tokenizers

from folio.agent_runtime.request_budget import (
    BudgetedModel, DeepSeekResponsesCounter, OpenAIResponsesCounter, RequestBudget,
    RequestBudgetExceeded, RequestBudgetUnavailable,
)


def test_bounded_history_preserves_tool_protocol_and_original_messages():
    from folio.agent_runtime.request_budget import fit_tool_result_history

    messages = [ModelRequest(parts=[UserPromptPart(content='question')]),
                ModelResponse(parts=[ToolCallPart(tool_name='read_page', args={}, tool_call_id='call-1')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='read_page', content={'body': 'x' * 200},
                                                   tool_call_id='call-1')]),
                ModelResponse(parts=[ToolCallPart(tool_name='read_page', args={}, tool_call_id='call-2')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='read_page', content={'body': 'recent'},
                                                   tool_call_id='call-2')])]

    class Counter:
        async def count(self, current, settings, params):
            return sum(len(str(getattr(p, 'content', ''))) for m in current for p in m.parts)

    bounded, count = asyncio.run(fit_tool_result_history(messages, Counter(), None, None,
                                                         RequestBudget(200, 10, 5)))
    assert count + 15 <= 200
    assert bounded[2].parts[0].tool_call_id == 'call-1'
    assert 'omitted' in str(bounded[2].parts[0].content).lower()
    assert bounded[4].parts[0].content == {'body': 'recent'}
    assert messages[2].parts[0].content == {'body': 'x' * 200}
    assert bounded[1] == messages[1] and bounded[3] == messages[3]


def test_bounded_history_fails_when_nonreplaceable_content_exceeds_budget():
    from folio.agent_runtime.request_budget import fit_tool_result_history

    class Counter:
        async def count(self, messages, settings, params):
            return 200

    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(fit_tool_result_history([ModelRequest(parts=[UserPromptPart(content='question')])],
                                            Counter(), None, None, RequestBudget(100, 10, 5)))


def test_real_core_continues_tool_loop_after_old_result_omitted():
    from uuid import uuid4
    from pydantic_ai.messages import TextPart
    from pydantic_ai.models.function import FunctionModel
    from folio.agent_runtime.source_ledger import SourceLedger

    ledger = SourceLedger()
    identities = []
    observed = []
    pages = [(uuid4(), uuid4()), (uuid4(), uuid4())]
    def respond(messages, _info):
        returned = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        observed.append(returned)
        if len(returned) < 2:
            return ModelResponse(parts=[ToolCallPart(tool_name='read_page',
                args={'number': len(returned)}, tool_call_id=f'call-{len(returned)}')])
        if len(returned) == 2:
            return ModelResponse(parts=[ToolCallPart(tool_name='read_page',
                args={'number': 0}, tool_call_id='call-2')])
        return ModelResponse(parts=[TextPart(content='complete')])
    model = FunctionModel(respond, model_name='context-protocol-test')
    class Counter:
        protocol_version = 'test'
        validated_model_id = model.model_name
        async def count(self, messages, _settings, _parameters):
            return sum(len(str(getattr(p, 'content', ''))) for m in messages for p in m.parts)
    guarded = BudgetedModel(model, Counter(), RequestBudget(800, 10, 5), preflight=safe_preflight)
    agent = Agent(guarded)
    @agent.tool_plain
    def read_page(number: int):
        page_id, revision_id = pages[number]
        identity = ledger.register_formal(origin='tool', page_id=page_id, revision_id=revision_id,
                                          granularity='page')
        identities.append(identity)
        return {'source_id': str(identity), 'body': 'a' * 300, 'number': number}
    assert asyncio.run(agent.run('question')).output == 'complete'
    assert observed[-1][0].tool_call_id == 'call-0'
    assert observed[-1][0].content['status'] == 'omitted_from_context'
    assert observed[-1][2].tool_call_id == 'call-2'
    assert observed[-1][2].content['source_id'] == str(identities[2])
    original = ledger.evidence_candidate(identities[0], retention_basis='cited')
    reread = ledger.evidence_candidate(identities[2], retention_basis='cited')
    assert (original.page_id, original.revision_id) == (reread.page_id, reread.revision_id) == pages[0]


class DeterministicCounter:
    protocol_version = "test-only-1"

    def __init__(self, model, counts):
        self.validated_model_id = model.model_name
        self.counts = iter(counts)
        self.seen = []

    async def count(self, messages, model_settings, model_request_parameters):
        self.seen.append((list(messages), model_request_parameters))
        return next(self.counts)


async def safe_preflight():
    return None


def test_minimax_counter_counts_tool_schema_and_rejects_unapproved_endpoints():
    from folio.agent_runtime.request_budget import MiniMaxResponsesCounter
    model = OpenAIResponsesModel('MiniMax-M2.7', provider=OpenAIProvider(
        base_url='https://api.minimax.cn/v1', api_key='test-only'))
    model.count_tokens = AsyncMock(return_value=SimpleNamespace(input_tokens=400))
    counter = MiniMaxResponsesCounter(model)
    result = asyncio.run(counter.count([ModelRequest(parts=[UserPromptPart(content='question')])],
                                      None, ModelRequestParameters()))
    assert result >= 400 + 512
    assert model.count_tokens.await_count == 1
    with pytest.raises(RequestBudgetUnavailable):
        MiniMaxResponsesCounter(OpenAIResponsesModel('MiniMax-M2.7', provider=OpenAIProvider(
            base_url='https://unapproved.example/v1', api_key='test-only')))
    with pytest.raises(RequestBudgetUnavailable):
        MiniMaxResponsesCounter(OpenAIResponsesModel('other-model', provider=OpenAIProvider(
            base_url='https://api.minimax.cn/v1', api_key='test-only')))


def test_minimax_missing_or_underestimated_usage_fails_closed():
    from folio.agent_runtime.request_budget import MiniMaxResponsesCounter
    model = OpenAIResponsesModel('MiniMax-M2.7', provider=OpenAIProvider(
        base_url='https://api.minimax.cn/v1', api_key='test-only'))
    counter = MiniMaxResponsesCounter(model)
    counter.verify_reported_usage(1000, SimpleNamespace(input_tokens=999))
    with pytest.raises(RequestBudgetUnavailable):
        counter.verify_reported_usage(1000, SimpleNamespace(input_tokens=1001))
    assert counter.invalidated
    counter = MiniMaxResponsesCounter(model)
    with pytest.raises(RequestBudgetUnavailable):
        counter.verify_reported_usage(1000, SimpleNamespace(input_tokens=None))


def test_minimax_partial_tool_batch_is_counted_without_modifying_actual_messages():
    from folio.agent_runtime.request_budget import MiniMaxResponsesCounter
    model = OpenAIResponsesModel('MiniMax-M2.7', provider=OpenAIProvider(
        base_url='https://api.minimax.cn/v1', api_key='test-only'))
    captured = []
    async def count_tokens(messages, _settings, _parameters):
        captured.extend(messages)
        return SimpleNamespace(input_tokens=100)
    model.count_tokens = count_tokens
    counter = MiniMaxResponsesCounter(model)
    original = [ModelResponse(parts=[ToolCallPart(tool_name='first', args={}, tool_call_id='a'),
                                     ToolCallPart(tool_name='second', args={}, tool_call_id='b')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='first', content='done', tool_call_id='a')])]
    count = asyncio.run(counter.count_partial(original, None, ModelRequestParameters()))
    assert count == 612
    assert [part.tool_call_id for part in captured[-1].parts] == ['a', 'b']
    assert len(original[-1].parts) == 1 and original[-1].parts[0].content == 'done'
    wrong = [original[0], ModelRequest(parts=[ToolReturnPart(tool_name='wrong', content='done', tool_call_id='other')])]
    with pytest.raises(RequestBudgetUnavailable):
        asyncio.run(counter.count_partial(wrong, None, ModelRequestParameters()))
    wrong_name = [original[0], ModelRequest(parts=[ToolReturnPart(tool_name='wrong', content='done', tool_call_id='a')])]
    with pytest.raises(RequestBudgetUnavailable):
        asyncio.run(counter.count_partial(wrong_name, None, ModelRequestParameters()))
    duplicate = [ModelResponse(parts=[ToolCallPart(tool_name='first', args={}, tool_call_id='a'),
                                      ToolCallPart(tool_name='second', args={}, tool_call_id='a')]), original[1]]
    with pytest.raises(RequestBudgetUnavailable):
        asyncio.run(counter.count_partial(duplicate, None, ModelRequestParameters()))


def test_core_tool_loop_checks_each_complete_request_before_dispatch():
    model = TestModel(call_tools=["lookup"], custom_output_text="done")
    counter = DeterministicCounter(model, [4, 200])
    wrapped = BudgetedModel(model, counter, RequestBudget(100, 10, 5), preflight=safe_preflight)
    agent = Agent(wrapped)
    seen = []

    @agent.tool_plain
    def lookup() -> str:
        seen.append("called")
        return "tool data"

    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(agent.run("question"))
    assert seen == ["called"]
    assert len(counter.seen) == 2
    assert counter.seen[0][1].function_tools
    assert any(getattr(part, "tool_name", None) == "lookup" for message in counter.seen[1][0]
               for part in message.parts)


def test_budgeted_model_emits_content_free_request_diagnostics():
    model = TestModel(custom_output_text="private answer")
    counter = DeterministicCounter(model, [4])
    diagnostics = []
    wrapped = BudgetedModel(
        model, counter, RequestBudget(100, 10, 5), preflight=safe_preflight,
        diagnostic_context=lambda: {"stage": "synthesis", "purpose": "planned_section"},
        diagnostic_observer=diagnostics.append,
    )

    asyncio.run(Agent(wrapped).run("secret prompt must never enter diagnostics"))

    assert [event["event"] for event in diagnostics] == ["model_request_started", "model_request_completed"]
    started, completed = diagnostics
    assert started["stage"] == "synthesis"
    assert started["purpose"] == "planned_section"
    assert started["estimated_input_tokens"] == 4
    assert started["cumulative_estimated_input_tokens"] == 4
    assert completed["result"] == "response"
    assert completed["cumulative_provider_input_tokens"] == completed["provider_input_tokens"]
    assert completed["cumulative_provider_output_tokens"] == completed["provider_output_tokens"]
    serialized = str(diagnostics)
    assert "secret prompt" not in serialized
    assert "private answer" not in serialized
    assert "api_key" not in serialized.lower()


def test_budgeted_model_accumulates_reported_token_usage_without_message_content():
    from folio.agent_runtime.request_budget import _safe_usage_value

    model = TestModel(custom_output_text="private answer")
    diagnostics = []
    wrapped = BudgetedModel(model, DeterministicCounter(model, [4]), RequestBudget(100, 10, 5),
                            preflight=safe_preflight, diagnostic_observer=diagnostics.append)
    wrapped._emit_diagnostic("model_request_completed", usage=SimpleNamespace(input_tokens=7, output_tokens=3))
    wrapped._emit_diagnostic("model_request_completed", usage=SimpleNamespace(input_tokens=5, output_tokens=2))
    assert wrapped._diagnostic_provider_input_total == 12
    assert wrapped._diagnostic_provider_output_total == 5
    assert diagnostics[-1]["cumulative_provider_input_tokens"] == 12
    assert diagnostics[-1]["cumulative_provider_output_tokens"] == 5
    assert _safe_usage_value(SimpleNamespace(input_tokens=-1), "input_tokens") is None


def test_budgeted_stream_records_content_free_request_completion():
    model = TestModel(custom_output_text="private answer")
    counter = DeterministicCounter(model, [4])
    diagnostics = []
    guarded = BudgetedModel(
        model, counter, RequestBudget(100, 10, 5), preflight=safe_preflight,
        diagnostic_context=lambda: {"stage": "exploration", "purpose": "research_exploration"},
        diagnostic_observer=diagnostics.append,
    )

    async def consume():
        async with Agent(guarded).run_stream_events("private prompt") as events:
            async for _ in events:
                pass

    asyncio.run(consume())

    assert diagnostics[0]["event"] == "model_request_started"
    assert diagnostics[-1]["event"] == "model_request_completed"
    assert diagnostics[-1]["result"] == "stream_completed"
    assert all("private" not in str(item) for item in diagnostics)


def test_execution_diagnostics_write_jsonl_only_to_explicit_local_path(tmp_path, monkeypatch):
    import json
    from folio.agent_runtime.diagnostics import emit_execution_diagnostic

    path = tmp_path / "agent-diagnostics.jsonl"
    monkeypatch.setenv("FOLIO_AGENT_DIAGNOSTICS_PATH", str(path))
    emit_execution_diagnostic({"kind": "tool", "event": "tool_result", "tool": "read_page",
                               "result": "completed", "request_index": 2})

    record = json.loads(path.read_text(encoding="utf-8").strip())
    assert record == {"kind": "tool", "event": "tool_result", "tool": "read_page",
                      "result": "completed", "request_index": 2}
    assert "private prompt" not in path.read_text(encoding="utf-8")


def test_missing_or_mismatched_counter_fails_closed_before_model_request():
    model = TestModel(custom_output_text="must not execute")
    for counter in (None, DeterministicCounter(TestModel(model_name="different"), [1])):
        agent = Agent(BudgetedModel(model, counter, RequestBudget(100, 10, 5), preflight=safe_preflight))
        with pytest.raises(RequestBudgetUnavailable):
            asyncio.run(agent.run("question"))


def test_core_stream_is_guarded_before_provider_dispatch():
    model = TestModel(custom_output_text="hello")
    counter = DeterministicCounter(model, [200])
    agent = Agent(BudgetedModel(model, counter, RequestBudget(100, 10, 5), preflight=safe_preflight))

    async def consume():
        async with agent.run_stream_events("question") as events:
            async for _ in events:
                pass

    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(consume())
    assert len(counter.seen) == 1


def test_source_revocation_after_count_stops_provider_dispatch():
    model = TestModel(custom_output_text="must not execute")
    counter = DeterministicCounter(model, [1])
    checks = []

    async def revoked():
        checks.append(True)
        if len(checks) == 2:
            raise PermissionError("source unavailable")

    agent = Agent(BudgetedModel(model, counter, RequestBudget(100, 10, 5), preflight=revoked))
    with pytest.raises(PermissionError):
        asyncio.run(agent.run("question"))
    assert len(checks) == 2


def test_request_settings_transform_is_budgeted_and_applied_to_provider_call():
    model = TestModel(custom_output_text="done")
    counter = DeterministicCounter(model, [4])
    counted_settings = []
    provider_settings = []
    original_count = counter.count
    original_request = model.request

    async def capture_count(messages, settings, parameters):
        counted_settings.append(dict(settings or {}))
        return await original_count(messages, settings, parameters)

    async def capture_request(messages, settings, parameters):
        provider_settings.append(dict(settings or {}))
        return await original_request(messages, settings, parameters)

    counter.count = capture_count
    model.request = capture_request
    guarded = BudgetedModel(
        model, counter, RequestBudget(100, 20, 5), preflight=safe_preflight,
        settings_transform=lambda current: {**current, "max_tokens": 12},
    )

    asyncio.run(Agent(guarded, model_settings={"max_tokens": 20}).run("question"))

    assert counted_settings == [{"max_tokens": 12}]
    assert provider_settings == [{"max_tokens": 12}]


def test_planned_section_history_compaction_preserves_tool_protocol_and_original_history():
    from folio.agent_runtime.request_budget import STAGED_SECTION_MARKER, compact_planned_section_history

    large_args = {'markdown': 'x' * 20_000,
                  'citation_manifest': [{'marker': 'ref', 'source_ids': ['source-id'],
                                         'external_quotes': [{'quote': 'large mapping'}]}]}
    call = ToolCallPart('add_editing_document_section', large_args, tool_call_id='section-1')
    returned = ToolReturnPart('add_editing_document_section',
                              {'status': 'section_staged', 'section_id': 'mvcc', 'staged_sections': 1},
                              tool_call_id='section-1')
    other_call = ToolCallPart('read_page', {'page_id': 'page-1'}, tool_call_id='read-1')
    messages = [ModelRequest(parts=[UserPromptPart('write')]),
                ModelResponse(parts=[call, other_call]),
                ModelRequest(parts=[returned, ToolReturnPart('read_page', {'source_id': 'source-1'},
                                                              tool_call_id='read-1')])]

    compacted = compact_planned_section_history(messages)

    compact_call = compacted[1].parts[0]
    assert compact_call.args_as_dict() == {
        'markdown': STAGED_SECTION_MARKER, 'citation_manifest': [],
    }
    assert 'only in model context' in STAGED_SECTION_MARKER
    assert 'stored on the server' in STAGED_SECTION_MARKER
    assert compact_call.tool_call_id == 'section-1'
    assert compacted[1].parts[1].args_as_dict() == {'page_id': 'page-1'}
    assert compacted[2].parts == messages[2].parts
    assert messages[1].parts[0].args_as_dict() == large_args


def test_rejected_section_is_not_marked_as_staged_in_model_history():
    from folio.agent_runtime.request_budget import compact_planned_section_history
    call = ToolCallPart('add_editing_document_section', {'markdown': '真实正文', 'citation_manifest': []},
                        tool_call_id='rejected-section')
    returned = ToolReturnPart('add_editing_document_section',
                              {'status': 'document_rejected', 'reason': 'invalid'},
                              tool_call_id='rejected-section')
    messages = [ModelResponse(parts=[call]), ModelRequest(parts=[returned])]
    assert compact_planned_section_history(messages)[0].parts[0].args_as_dict()['markdown'] == '真实正文'


@pytest.mark.parametrize('counts,should_compact', [([10], False), ([90, 10], True)])
def test_planned_section_history_is_compacted_only_when_budget_requires_it(counts, should_compact):
    from folio.agent_runtime.request_budget import STAGED_SECTION_MARKER, compact_planned_section_history
    model = TestModel(custom_output_text='done')
    counter = DeterministicCounter(model, counts)
    captured = []
    original = model.request
    async def request(messages, settings, params):
        captured.extend(messages)
        return await original(messages, settings, params)
    model.request = request
    messages = [ModelRequest(parts=[UserPromptPart('write')]),
                ModelResponse(parts=[ToolCallPart('add_editing_document_section',
                    {'markdown':'已生成的完整正文','citation_manifest':[]}, tool_call_id='section-1')]),
                ModelRequest(parts=[ToolReturnPart('add_editing_document_section',
                    {'status':'section_staged'}, tool_call_id='section-1')])]
    guarded = BudgetedModel(model, counter, RequestBudget(100, 20, 5), preflight=safe_preflight,
                            messages_transform=compact_planned_section_history,
                            defer_messages_transform=True)
    asyncio.run(Agent(guarded).run('continue', message_history=messages))
    sent = next(part.args_as_dict()['markdown'] for message in captured for part in message.parts
                if isinstance(part, ToolCallPart) and part.tool_call_id == 'section-1')
    assert sent == (STAGED_SECTION_MARKER if should_compact else '已生成的完整正文')


def test_planned_section_still_fails_closed_when_compaction_cannot_fit():
    model = TestModel(custom_output_text='done')
    counter = DeterministicCounter(model, [90, 90])
    guarded = BudgetedModel(model, counter, RequestBudget(100, 20, 5), preflight=safe_preflight,
                            messages_transform=lambda messages: list(messages), defer_messages_transform=True)
    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(Agent(guarded).run('continue'))


def test_budgeted_model_counts_and_sends_the_same_transformed_messages():
    model = TestModel(custom_output_text='done')
    counter = DeterministicCounter(model, [4])
    provider_messages = []
    original_request = model.request

    async def capture(messages, settings, parameters):
        provider_messages.extend(messages)
        return await original_request(messages, settings, parameters)

    model.request = capture
    guarded = BudgetedModel(model, counter, RequestBudget(100, 20, 5), preflight=safe_preflight,
                            messages_transform=lambda _messages: [
                                ModelRequest(parts=[UserPromptPart('compacted')])
                            ])

    asyncio.run(Agent(guarded).run('original prompt'))

    counted = counter.seen[0][0]
    assert counted[0].parts[0].content == 'compacted'
    assert provider_messages[0].parts[0].content == 'compacted'


def test_responses_counter_refuses_remote_state_and_uses_core_count_api(monkeypatch):
    model = OpenAIResponsesModel("gpt-4.1-mini", provider=OpenAIProvider(api_key="test-only"))
    count = AsyncMock(return_value=RequestUsage(input_tokens=17))
    monkeypatch.setattr(model, "count_tokens", count)
    counter = OpenAIResponsesCounter(model)
    assert asyncio.run(counter.count(["message"], {}, object())) == 17
    assert count.await_count == 1
    for settings in ({"openai_previous_response_id": "id"}, {"openai_conversation_id": "id"},
                     {"openai_context_management": [{"type": "compaction"}]},
                     {"openai_truncation": "auto"}, {"extra_body": {"unvalidated": True}}):
        with pytest.raises(RequestBudgetUnavailable):
            asyncio.run(counter.count(["message"], settings, object()))
    assert count.await_count == 1


def test_responses_counter_rejects_unverified_openai_compatible_provider():
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    with pytest.raises(RequestBudgetUnavailable, match="provider"):
        OpenAIResponsesCounter(model)


def test_deepseek_counter_uses_pinned_tokenizer_on_complete_core_request(tmp_path):
    tokenizer = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    path = tmp_path / "tokenizer.json"
    path.write_text(tokenizer.to_str(), encoding="utf-8")
    digest = sha256(path.read_bytes()).hexdigest()
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    counter = DeepSeekResponsesCounter(model, path, expected_sha256=digest)
    messages = [ModelRequest(parts=[UserPromptPart(content="Frozen source text")])]
    params = ModelRequestParameters(function_tools=[ToolDefinition(
        name="lookup_internal_tool", description="lookup unique source material",
        parameters_json_schema={"type": "object", "properties": {"query": {"type": "string"}}},
    )])

    no_tools = asyncio.run(counter.count(messages, {"max_tokens": 256}, ModelRequestParameters()))
    with_tools = asyncio.run(counter.count(messages, {"max_tokens": 256}, params))
    request, _ = asyncio.run(model._prepare_responses_create(
        messages, {"max_tokens": 256, "openai_reasoning_effort": "none"}, params,
    ))

    assert counter.validated_model_id == "deepseek-flash"
    assert with_tools > no_tools
    assert with_tools >= counter.protocol_allowance_tokens
    assert request["reasoning"]["effort"] == "none"


def test_deepseek_live_usage_calibrates_a_small_underestimate_for_following_requests(tmp_path):
    tokenizer = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
    path = tmp_path / "tokenizer.json"
    path.write_text(tokenizer.to_str(), encoding="utf-8")
    digest = sha256(path.read_bytes()).hexdigest()
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    counter = DeepSeekResponsesCounter(model, path, expected_sha256=digest)

    counter.verify_reported_usage(100, SimpleNamespace(input_tokens=99, unmeasured_requests=0))
    assert counter.invalidated is False
    before = asyncio.run(counter.count([], {"max_tokens": 256}, ModelRequestParameters()))
    counter.verify_reported_usage(100, SimpleNamespace(input_tokens=101, unmeasured_requests=0))
    after = asyncio.run(counter.count([], {"max_tokens": 256}, ModelRequestParameters()))
    assert counter.invalidated is False
    assert after > before


def test_deepseek_live_usage_still_fails_when_actual_request_exceeds_hard_budget(tmp_path):
    from folio.agent_runtime.request_budget import RequestBudgetExceeded

    tokenizer = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
    path = tmp_path / "tokenizer.json"
    tokenizer.save(str(path))
    digest = sha256(path.read_bytes()).hexdigest()
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    counter = DeepSeekResponsesCounter(model, path, expected_sha256=digest)
    with pytest.raises(RequestBudgetExceeded, match="actual request usage"):
        counter.verify_reported_usage(100, SimpleNamespace(input_tokens=101, unmeasured_requests=0),
                                      budget=RequestBudget(200, 100, 50))
    assert counter.invalidated is False


@pytest.mark.parametrize("usage", [
    SimpleNamespace(input_tokens=0, unmeasured_requests=0),
    SimpleNamespace(input_tokens=50, unmeasured_requests=1),
    SimpleNamespace(unmeasured_requests=0),
])
def test_deepseek_counter_is_invalidated_when_usage_is_missing_or_unmeasured(tmp_path, usage):
    tokenizer = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
    path = tmp_path / "tokenizer.json"
    path.write_text(tokenizer.to_str(), encoding="utf-8")
    digest = sha256(path.read_bytes()).hexdigest()
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    counter = DeepSeekResponsesCounter(model, path, expected_sha256=digest)
    with pytest.raises(RequestBudgetUnavailable):
        counter.verify_reported_usage(100, usage)
    assert counter.invalidated is True


def test_deepseek_counter_rejects_unpinned_tokenizer_and_endpoint(tmp_path):
    path = tmp_path / "tokenizer.json"
    Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]")).save(str(path))
    model = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.deepseek.com"),
    )
    with pytest.raises(RequestBudgetUnavailable, match="pinned artifact"):
        DeepSeekResponsesCounter(model, path)
    wrong_endpoint = OpenAIResponsesModel(
        "deepseek-flash",
        provider=OpenAIProvider(api_key="test-only", base_url="https://api.openai.com/v1"),
    )
    digest = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(RequestBudgetUnavailable, match="provider"):
        DeepSeekResponsesCounter(wrong_endpoint, path, expected_sha256=digest)


def test_research_soft_compaction_preserves_read_evidence_and_source_index():
    from folio.agent_runtime.request_budget import compact_research_discovery
    messages = [ModelResponse(parts=[ToolCallPart(tool_name='browse_knowledge_tree', args={}, tool_call_id='browse')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='browse_knowledge_tree', tool_call_id='browse',
                    content=[{'page_id':'p1', 'source_id':'s1', 'title':'Title', 'path':'long-path-' * 80}])]),
                ModelResponse(parts=[ToolCallPart(tool_name='read_page', args={}, tool_call_id='read')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='read_page', tool_call_id='read',
                    content={'source_id':'read-id', 'body':'critical evidence'})])]
    class Counter:
        async def count(self, messages, settings, params):
            return sum(len(str(getattr(p, 'content', ''))) for m in messages for p in m.parts)
    bounded, count = asyncio.run(compact_research_discovery(messages, Counter(), None, None, 300))
    assert count < 300
    assert bounded[1].parts[0].tool_call_id == 'browse'
    assert 's1' in str(bounded[1].parts[0].content) and 'p1' in str(bounded[1].parts[0].content)
    assert bounded[-1] == messages[-1]
    assert messages[1].parts[0].content[0]['path'].startswith('long-path')


def test_research_soft_compaction_keeps_latest_and_falls_back_without_dropping_evidence():
    from folio.agent_runtime.request_budget import compact_research_discovery
    messages = [ModelRequest(parts=[ToolReturnPart(tool_name='read_page', tool_call_id='r', content='evidence'),
                                    ToolReturnPart(tool_name='browse_knowledge_tree', tool_call_id='b', content=[{'page_id':'p'}])])]
    class Counter:
        async def count(self, messages, settings, params): return 500
    bounded, count = asyncio.run(compact_research_discovery(messages, Counter(), None, None, 100))
    assert bounded == messages and count == 500


def test_research_soft_compaction_is_reused_across_requests_without_losing_read_body():
    from folio.agent_runtime.research_strategy import ResearchState
    from folio.agent_runtime.research_plans import ResearchPlan
    from folio.agent_runtime.source_ledger import SourceLedger
    model = TestModel()
    class Counter:
        protocol_version = 'test'
        validated_model_id = model.model_name
        async def count(self, messages, settings, params):
            return sum(len(str(getattr(p, 'content', ''))) for m in messages for p in m.parts)
    state = ResearchState(ResearchPlan(goal='compare', dimensions=[{'id':'main','objective':'compare'}]), SourceLedger())
    wrapped = BudgetedModel(model, Counter(), RequestBudget(1500, 300, 50), preflight=safe_preflight,
                            request_guard=state.before_model_request, soft_context_target=state.soft_context_target)
    messages = [ModelResponse(parts=[ToolCallPart(tool_name='browse_knowledge_tree', args={}, tool_call_id='b')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='browse_knowledge_tree', tool_call_id='b',
                    content=[{'page_id':'p','source_id':'s','title':'T','path':'x'*850}])]),
                ModelResponse(parts=[ToolCallPart(tool_name='read_page', args={}, tool_call_id='r')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='read_page', tool_call_id='r', content={'body':'evidence'})])]
    async def run():
        _, _, first, _ = await wrapped._check(messages, None, ModelRequestParameters())
        _, _, second, _ = await wrapped._check(messages, None, ModelRequestParameters())
        changed = list(messages)
        changed[1] = ModelRequest(parts=[ToolReturnPart(tool_name='browse_knowledge_tree', tool_call_id='b',
            content=[{'page_id':'new-page', 'source_id':'new-source', 'title':'New'}])])
        _, _, third, _ = await wrapped._check(changed, None, ModelRequestParameters())
        return first, second, third
    first, second, third = asyncio.run(run())
    assert state.soft_compaction_attempted and state.stop_before_next_request is None
    assert first[1].parts[0].content == second[1].parts[0].content
    assert first[1].parts[0].content['sources'][0]['source_id'] == 's'
    assert second[-1].parts[0].content == {'body':'evidence'}
    assert third[1].parts[0].content[0]['source_id'] == 'new-source'
    assert messages[1].parts[0].content[0]['path'] == 'x'*850


def test_hard_compaction_can_protect_read_evidence_and_fail_closed():
    from folio.agent_runtime.request_budget import fit_tool_result_history
    messages = [ModelRequest(parts=[ToolReturnPart(tool_name='read_page', tool_call_id='a', content='evidence'*100),
                                    ToolReturnPart(tool_name='read_page', tool_call_id='b', content='new')])]
    class Counter:
        async def count(self, values, settings, params):
            return sum(len(str(getattr(p, 'content', ''))) for m in values for p in m.parts)
    with pytest.raises(RequestBudgetExceeded):
        asyncio.run(fit_tool_result_history(messages, Counter(), None, None, RequestBudget(100,10,5),
                                            protected_tool_names=frozenset({'read_page'})))
    assert messages[0].parts[0].content == 'evidence'*100


def test_provider_error_categories_distinguish_minimax_quota_without_logging_body():
    from pydantic_ai.exceptions import ModelHTTPError, ModelServerError, ModelRateLimitError, ModelQuotaExceededError
    from folio.agent_runtime.request_budget import _safe_diagnostic_error_category
    quota = ModelServerError(model_name='MiniMax-M2.7', message='sensitive',
        provider_error_code='server_error', body={'error': {'message': 'quota (2056)', 'code': 'server_error'}})
    assert _safe_diagnostic_error_category(quota) == 'provider_quota'
    assert _safe_diagnostic_error_category(ModelRateLimitError('MiniMax-M2.7', 'secret')) == 'provider_rate_limit'
    assert _safe_diagnostic_error_category(ModelQuotaExceededError('other', 'secret')) == 'provider_quota'
    assert _safe_diagnostic_error_category(ModelServerError('MiniMax-M2.7', 'secret',
        body={'error': {'message':'not quota'}})) == 'provider_server_error'
    assert _safe_diagnostic_error_category(ModelServerError('other', 'secret',
        body={'error': {'message':'quota (2056)'}})) == 'provider_server_error'
    assert _safe_diagnostic_error_category(ModelHTTPError(401, 'MiniMax-M2.7')) == 'provider_authentication'
    assert _safe_diagnostic_error_category(ModelHTTPError(400, 'MiniMax-M2.7')) == 'provider_request_error'


def test_safe_connect_failure_retries_are_each_budgeted(monkeypatch):
    import httpx
    from folio.agent_runtime.request_budget import BudgetedModel
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.models import ModelRequestParameters

    model = TestModel(call_tools=[])
    original = model.request
    attempts = []
    charges = []
    delays = []

    async def intermittent(messages, settings, parameters):
        attempts.append(True)
        if len(attempts) < 3:
            raise httpx.ConnectError("secret transport detail")
        return await original(messages, settings, parameters)

    async def no_wait(delay):
        delays.append(delay)

    monkeypatch.setattr(model, "request", intermittent)
    monkeypatch.setattr("folio.agent_runtime.request_budget.asyncio.sleep", no_wait)

    class Counter:
        protocol_version = "test"
        validated_model_id = model.model_name
        async def count(self, *_args):
            return 12

    async def guard(count, *_args, **_kwargs):
        charges.append(count)

    guarded = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5),
                            preflight=safe_preflight, request_guard=guard)
    response = asyncio.run(guarded.request(
        [ModelRequest(parts=[UserPromptPart(content="safe retry")])], None, ModelRequestParameters(),
    ))
    assert response.parts
    assert len(attempts) == len(charges) == 3
    assert 0.2 <= delays[0] <= 0.3
    assert 0.4 <= delays[1] <= 0.6


def test_safe_connect_retry_exhaustion_fails_after_charging_every_attempt(monkeypatch):
    import httpx
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    model = TestModel(call_tools=[])
    attempts = []
    charges = []

    async def unavailable(*_args, **_kwargs):
        attempts.append(True)
        raise httpx.ConnectError("private transport details")

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(model, "request", unavailable)
    monkeypatch.setattr("folio.agent_runtime.request_budget.asyncio.sleep", no_wait)

    class Counter:
        protocol_version = "test"
        validated_model_id = model.model_name
        async def count(self, *_args):
            return 12

    async def guard(_count, *_args, **_kwargs):
        charges.append(True)

    wrapped = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5),
                            preflight=safe_preflight, request_guard=guard)
    with pytest.raises(httpx.ConnectError):
        asyncio.run(wrapped.request(
            [ModelRequest(parts=[UserPromptPart(content="bounded retry")])], None, ModelRequestParameters(),
        ))
    assert len(attempts) == len(charges) == 3


def test_cancellation_during_provider_recovery_prevents_the_next_dispatch(monkeypatch):
    import httpx
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    model = TestModel(call_tools=[])
    attempts = []
    charges = []
    cancelled = False

    async def unavailable(*_args, **_kwargs):
        attempts.append(True)
        raise httpx.ConnectError("transport detail")

    async def cancelled_sleep(_delay):
        nonlocal cancelled
        cancelled = True

    async def preflight():
        if cancelled:
            raise asyncio.CancelledError

    monkeypatch.setattr(model, "request", unavailable)
    monkeypatch.setattr("folio.agent_runtime.request_budget.asyncio.sleep", cancelled_sleep)

    class Counter:
        protocol_version = "test"
        validated_model_id = model.model_name
        async def count(self, *_args):
            return 12

    async def guard(_count, *_args, **_kwargs):
        charges.append(True)

    wrapped = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5),
                            preflight=preflight, request_guard=guard)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(wrapped.request(
            [ModelRequest(parts=[UserPromptPart(content="cancel during retry")])], None,
            ModelRequestParameters(),
        ))
    assert attempts == charges == [True]


def test_unknown_outcome_transport_error_is_not_retried(monkeypatch):
    import httpx
    from folio.agent_runtime.request_budget import BudgetedModel
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.models import ModelRequestParameters

    model = TestModel(call_tools=[])
    attempts = []
    async def read_failure(*_args, **_kwargs):
        attempts.append(True)
        raise httpx.ReadTimeout("response state is unknown")

    monkeypatch.setattr(model, "request", read_failure)
    class Counter:
        protocol_version = "test"
        validated_model_id = model.model_name
        async def count(self, *_args):
            return 12

    guarded = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5), preflight=safe_preflight)
    with pytest.raises(httpx.ReadTimeout):
        asyncio.run(guarded.request(
            [ModelRequest(parts=[UserPromptPart(content="no replay")])], None, ModelRequestParameters(),
        ))
    assert len(attempts) == 1


def test_explicit_rate_rejection_retries_within_same_guard(monkeypatch):
    from pydantic_ai.exceptions import ModelRateLimitError
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.request_budget import BudgetedModel, _rejected_rate_limit_delay

    model = TestModel(call_tools=[])
    original = model.request
    attempts, charges, waits = [], [], []

    async def request(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise ModelRateLimitError(model.model_name, 'rejected', retry_after=0.1)
        return await original(*args, **kwargs)

    class Counter:
        protocol_version = 'test'
        validated_model_id = model.model_name

        async def count(self, *_):
            return 12

    async def guard(*args, **kwargs):
        charges.append(True)

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(model, 'request', request)
    monkeypatch.setattr('folio.agent_runtime.request_budget.asyncio.sleep', sleep)
    guarded = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5),
                            preflight=safe_preflight, request_guard=guard)
    asyncio.run(guarded.request([ModelRequest(parts=[UserPromptPart(content='test')])],
                                None, ModelRequestParameters()))
    assert len(attempts) == len(charges) == 2
    assert waits == [0.1]
    assert _rejected_rate_limit_delay(ModelRateLimitError('test', 'wait', retry_after=60), 0) is None
    assert _rejected_rate_limit_delay(ModelRateLimitError('test', 'stream', in_stream=True), 0) is None


def test_runtime_provider_disables_nested_sdk_retries_without_network_access():
    from folio.agent_runtime.runtime_service import _openai_provider_without_sdk_retries

    provider = _openai_provider_without_sdk_retries(
        api_key="offline-test-key", base_url="https://provider.invalid/v1",
    )
    try:
        assert provider.client.max_retries == 0
        assert str(provider.client.base_url) == "https://provider.invalid/v1/"
    finally:
        asyncio.run(provider.client.close())


def test_stream_retries_only_before_the_response_stream_is_yielded(monkeypatch):
    from contextlib import asynccontextmanager
    import httpx
    from folio.agent_runtime.request_budget import BudgetedModel
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models.test import TestModel

    model = TestModel(call_tools=[])
    original = model.request_stream
    attempts = []
    charges = []
    delays = []

    @asynccontextmanager
    async def intermittent(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise httpx.ConnectError("connect failed before response")
        async with original(*args, **kwargs) as stream:
            yield stream

    async def no_wait(delay):
        delays.append(delay)

    monkeypatch.setattr(model, "request_stream", intermittent)
    monkeypatch.setattr("folio.agent_runtime.request_budget.asyncio.sleep", no_wait)

    class Counter:
        protocol_version = "test"
        validated_model_id = model.model_name
        async def count(self, *_args):
            return 12

    async def guard(count, *_args, **_kwargs):
        charges.append(count)

    guarded = BudgetedModel(model, Counter(), RequestBudget(100, 10, 5),
                            preflight=safe_preflight, request_guard=guard)
    async def open_stream():
        async with guarded.request_stream(
            [ModelRequest(parts=[UserPromptPart(content="stream")])], None,
            ModelRequestParameters(),
        ) as stream:
            assert stream is not None

    asyncio.run(open_stream())
    assert len(attempts) == len(charges) == 2
    assert len(delays) == 1 and 0.2 <= delays[0] <= 0.3


def test_research_soft_budget_reuses_complete_count_when_no_compaction_needed():
    model = TestModel()
    counter = DeterministicCounter(model, [10])
    checked = []
    wrapped = BudgetedModel(model, counter, RequestBudget(1000, 100, 20), preflight=safe_preflight,
                            soft_context_target=lambda count, budget: None,
                            request_guard=lambda count, budget, **kw: checked.append(count))
    asyncio.run(wrapped._check([ModelRequest(parts=[UserPromptPart(content='question')])],
                               None, ModelRequestParameters()))
    assert checked == [10]
    assert len(counter.seen) == 1


def test_research_compacts_new_discovery_even_after_an_earlier_attempt():
    from folio.agent_runtime.research_strategy import ResearchState
    from folio.agent_runtime.research_plans import ResearchPlan
    from folio.agent_runtime.source_ledger import SourceLedger
    state = ResearchState(ResearchPlan(goal='compare', dimensions=[{'id':'main','objective':'compare'}]), SourceLedger())
    budget = RequestBudget(1000, 100, 20)
    assert state.soft_context_target(800, budget) == 760
    assert state.soft_context_target(800, budget) == 760
    state.stage = 'synthesis'
    assert state.soft_context_target(900, budget) == 880
    assert state.soft_context_target(900, budget) == 880
    assert state.soft_context_target(900, budget) is None
