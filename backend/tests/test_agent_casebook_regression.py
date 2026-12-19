"""Offline regressions from the 30-case MiniMax casebook. No network provider."""
from pydantic_ai import Tool

from folio.agent_runtime.tool_adapter import create_evidence_candidate


def test_p08_retention_basis_is_not_free_text():
    schema = Tool(create_evidence_candidate).tool_def.parameters_json_schema
    basis = schema["properties"]["retention_basis"]
    assert basis.get("enum") == ["retained", "cited"]
    assert basis["default"] == "retained"


def test_n02_wrong_case_id_retry_shows_actual_alias(tmp_path):
    from tests.test_online_agent_cases import CASES, CaseModel, case_pages, isolated_app, run
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart

    class Replay(CaseModel):
        feedback = None

        def _request(self, messages, settings, parameters):
            reads = [p.content for m in messages for p in m.parts
                     if isinstance(p, ToolReturnPart) and p.tool_name == 'read_page']
            if reads:
                if not hasattr(self, "marker"):
                    self.marker = f"[[cite:{reads[0]['source_id']}]]"
                    return ModelResponse([ToolCallPart(parameters.output_tools[0].name,
                                          {"text": "四颗。[[cite:N02]]"})])
                self.feedback = str(messages[-1])
            return super()._request(messages, settings, parameters)

    case = next(c for c in CASES if c["id"] == "N02")
    with isolated_app(tmp_path) as (client, selected):
        ws, page, note = case_pages(client, case)
        selected["model"] = model = Replay("research", page["id"], note["id"], case["tag"], title=case["title"])
        _, status, _ = run(client, ws, model, case["question"], [page["id"]])
        assert status == 'succeeded'
        assert model.marker in model.feedback


def test_h03_partial_preflight_serializes_retry_history():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai.models import ModelRequestParameters
    from pydantic_ai.models.openai import OpenAIResponsesModel
    from pydantic_ai.providers.openai import OpenAIProvider
    from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, RetryFeedbackPart, RetryInfo
    from folio.agent_runtime.request_budget import MiniMaxResponsesCounter

    model = OpenAIResponsesModel("MiniMax-M2.7", provider=OpenAIProvider(
        base_url="https://api.minimax.cn/v1", api_key="offline-only"))
    async def offline_count(messages, settings, params):
        await model._build_responses_request_params(messages, settings or {}, params, model.profile)
        return SimpleNamespace(input_tokens=50)

    model.count_tokens = offline_count
    history = [
        ModelResponse([]),
        ModelRequest([RetryFeedbackPart(content="Invalid citation", retry=RetryInfo("model_retry"))]),
        ModelResponse([ToolCallPart("read_page", {}, tool_call_id="reading")]),
        ModelRequest([ToolReturnPart("read_page", "body", tool_call_id="reading")]),
    ]
    count = asyncio.run(MiniMaxResponsesCounter(model).count_partial(history, None, ModelRequestParameters()))
    assert isinstance(history[1].parts[0], RetryFeedbackPart)
    assert count == 562


def test_delivery_budget_does_not_omit_first_result_or_force_synthesis():
    import asyncio
    from types import SimpleNamespace
    from tests.test_research_strategy import setup_state
    from tests.test_online_agent_cases import LocalCounter
    from folio.agent_runtime.request_budget import RequestBudget

    _, state = setup_state()
    budget = RequestBudget(192000, 128000, 512)
    state.before_model_request(4600, budget, counter=LocalCounter())
    result = {"status": "page_read", "body": "full"}
    ctx = SimpleNamespace(messages=[], tool_call_id="1", tool_name="read_page")
    assert asyncio.run(state.check_tool_result(ctx, result)) == result
    state.prepare_next_model_request()
    assert state.stage == "exploration"
    assert state.soft_context_target(4600, budget) is None


def test_cumulative_input_binds_next_tool_before_n01_hard_failure():
    import asyncio
    from types import SimpleNamespace
    from tests.test_research_strategy import setup_state
    from folio.agent_runtime.request_budget import RequestBudget

    class Counter:
        async def count(self, *_):
            return 5100

    _, state = setup_state()
    budget = RequestBudget(24000, 4096, 512)
    state.before_model_request(4200, budget, counter=Counter())
    # Enough for one synthesis with the current result, not another tool round and synthesis.
    state.settled_tokens = 12500
    ctx = SimpleNamespace(messages=[], tool_call_id="1", tool_name="read_page")
    result = {"status": "page_read", "body": "last useful evidence"}
    assert asyncio.run(state.check_tool_result(ctx, result)) == result
    state.prepare_next_model_request()
    assert state.stage == "synthesis" and state.stop_reason == "exploration_budget"


def test_p08_only_final_output_after_valid_local_proposal(tmp_path, monkeypatch):
    from tests import test_online_agent_cases as suite
    from pydantic_ai.messages import ToolReturnPart

    observed = []
    class Observe(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            if self.mode == "editing" and any(isinstance(p, ToolReturnPart) and
                    p.tool_name == "replace_exact_page_text" for m in messages for p in m.parts):
                observed.append([tool.name for tool in parameters.function_tools])
            return super()._request(messages, settings, parameters)

    monkeypatch.setattr(suite, "CaseModel", Observe)
    case = next(c for c in suite.CASES if c["id"] == "P08")
    with suite.isolated_app(tmp_path) as app:
        suite.exercise_case(app, case, suite.new_case(case))
    assert observed == [[]]


def test_n07_curator_retry_only_exposes_delivered_target_alias():
    import asyncio
    from types import SimpleNamespace
    from uuid import uuid4
    import pytest
    from pydantic_ai import ModelRetry
    from folio.agent_runtime.source_ledger import SourceLedger
    from folio.agent_runtime.tool_adapter import stage_curation_plan
    from folio.curation_domain import CurationActionRequest

    ledger = SourceLedger()
    target, revision = uuid4(), uuid4()

    def alias(page, rev, metadata=False):
        return ledger.alias_for(ledger.register_formal(origin="tool", page_id=page, revision_id=rev,
            granularity="page", metadata_only=metadata, evidence_eligible=not metadata))

    good = alias(target, revision)
    excluded = [alias(target, revision, True), alias(uuid4(), revision), alias(target, uuid4())]
    deps = SimpleNamespace(ledger=ledger, mode_id="curator", capability_ids=("stage_curation_plan",),
        curation_plan_candidate=None, frozen_sources=[SimpleNamespace(page_id=target, revision_id=revision)])
    for mistaken in (str(target), *excluded[:1]):
        action = CurationActionRequest(action_type="add_tag", target_id=target, value="space", source_ids=[mistaken])
        with pytest.raises(ModelRetry) as rejected:
            asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), "整理", (action,)))
        assert good in str(rejected.value)
        assert all(item not in str(rejected.value) for item in excluded)
        assert deps.curation_plan_candidate is None


def test_p08_parallel_invalid_evidence_then_recover(tmp_path, monkeypatch):
    """P08 staged a local replacement and sent invalid evidence in the same response."""
    from tests import test_online_agent_cases as suite
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart

    observed = []
    class Replay(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            response = super()._request(messages, settings, parameters)
            if self.mode == "editing":
                if any(isinstance(p, ToolCallPart) and p.tool_name == "replace_exact_page_text"
                       for p in response.parts):
                    response.parts = [*response.parts, ToolCallPart("create_evidence_candidate", {
                        "source_id": self.source_id,
                        "retention_basis": "官方资料页载明 PEP 584 字典合并中重复键取右操作数的值，用于更正工作笔记第一段事实",
                    })]
                if any(isinstance(p, ToolReturnPart) and p.tool_name == "create_evidence_candidate"
                       for p in messages[-1].parts):
                    observed.append([t.name for t in parameters.function_tools])
                    assert "literal_error" in str(messages[-1].parts)
            return response

    monkeypatch.setattr(suite, "CaseModel", Replay)
    case = next(c for c in suite.CASES if c["id"] == "P08")
    with suite.isolated_app(tmp_path) as app:
        suite.exercise_case(app, case, suite.new_case(case))
    assert observed == [[]]


def test_n01_cumulative_replay_hides_tools_on_last_affordable_request(tmp_path, monkeypatch):
    from tests import test_online_agent_cases as suite
    from folio.agent_runtime.request_budget import RequestBudget
    from pydantic_ai.messages import ToolCallPart, ModelResponse, ToolReturnPart

    # Historical complete-input estimates, per generation, including tool definitions.
    estimates = [1836, 2223, 2482, 2665, 2763, 3182, 3575]
    seen = []

    async def count(self, messages, *_):
        responses = sum(isinstance(m, ModelResponse) for m in messages)
        return estimates[min(responses, len(estimates) - 1)]

    class Replay(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            seen.append(bool(parameters.function_tools))
            if not parameters.function_tools:
                read = next(p.content for m in messages for p in m.parts
                            if isinstance(p, ToolReturnPart) and p.tool_name == "read_page")
                return ModelResponse([ToolCallPart(parameters.output_tools[0].name,
                                     {"text": "2012 年 8 月。[[cite:" + read["source_id"] + "]]"})])
            if len(seen) > 2:
                return ModelResponse([ToolCallPart("search_keywords", {"query": str(len(seen))})])
            return super()._request(messages, settings, parameters)

    monkeypatch.setattr(suite.LocalCounter, "count", count)
    monkeypatch.setattr(suite, "RequestBudget", lambda *_: RequestBudget(24000, 4096, 512))
    case = next(c for c in suite.CASES if c["id"] == "N01")
    with suite.isolated_app(tmp_path) as (client, selected):
        ws, page, note = suite.case_pages(client, case)
        selected["model"] = model = Replay("research", page["id"], note["id"], case["tag"], title=case["title"])
        _, status, _ = suite.run(client, ws, model, case["question"], [page["id"]])
        assert status == "succeeded"
        assert seen == [True] * 6 + [False]


def test_n07_rejected_page_uuid_can_be_corrected_without_repeating_reads(tmp_path, monkeypatch):
    from tests import test_online_agent_cases as suite
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart

    corrections = []

    class Replay(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            if self.mode == "curator":
                returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
                reads = [p for p in returns if p.tool_name == "read_page"]
                if reads:
                    assert len(reads) == 1
                    alias = reads[0].content["source_id"]
                    attempts = [p for p in returns if p.tool_name == "stage_curation_plan"]
                    if len(attempts) < 2:
                        if attempts:
                            corrections.append(alias in str(attempts[0].content))
                        return ModelResponse([ToolCallPart("stage_curation_plan", {
                            "summary": "依用户指定的标签提交待审操作。",
                            "actions": [{**self.curator_operation, "target_id": self.target_id,
                                         "source_ids": [alias if attempts else self.target_id]}],
                        })])
            return super()._request(messages, settings, parameters)

    monkeypatch.setattr(suite, "CaseModel", Replay)
    case = next(c for c in suite.CASES if c["id"] == "N07")
    with suite.isolated_app(tmp_path) as app:
        suite.exercise_case(app, case, suite.new_case(case))
    assert corrections == [True]


def test_real_casebook_tool_arguments_when_local_evidence_present():
    """Replay all captured parameters through the real tool's argument validator, never its body."""
    from collections import Counter
    import json
    import os
    from pathlib import Path
    from pydantic import ValidationError
    import pytest

    if not (directory := os.getenv("FOLIO_TEST_CASEBOOK_HISTORY")):
        pytest.skip("requires ignored original 30-case evidence")
    path = Path(directory)
    audit = json.loads((path / "audit.json").read_text(encoding="utf8"))
    assert len(audit["runs"]) == 75
    validator = Tool(create_evidence_candidate).function_schema.validator
    counts = Counter()
    invalid_runs = set()
    for row in audit["runs"]:
        if not row.get("raw"):
            continue
        log = json.loads((path / row["raw"]).read_text(encoding="utf8"))["log"]
        for request in log["model_inputs"]:
            for tool in request["tools"]:
                if tool.get("name") == "create_evidence_candidate":
                    assert "enum" not in tool["parameters"]["properties"]["retention_basis"]
                    counts["before"] += 1
        for tool in log["tools"]:
            if tool["type"] != "call" or tool["name"] != "create_evidence_candidate":
                continue
            args = json.loads(tool["arguments"])
            counts["calls"] += 1
            if args.get("retention_basis", "retained") in {"retained", "cited"}:
                validator.validate_python(args)
            else:
                with pytest.raises(ValidationError) as error:
                    validator.validate_python(args)
                assert any(item["loc"] == ("retention_basis",) and item["type"] == "literal_error"
                           for item in error.value.errors())
                counts["invalid"] += 1
                invalid_runs.add(row["raw"])
    assert counts == {"before": 414, "calls": 107, "invalid": 46}
    assert len(invalid_runs) == 42


def test_h01_search_tool_distinguishes_preview_from_citable_span():
    from folio.agent_runtime import research_tools
    for function in (research_tools.search_keywords, research_tools.search_semantic):
        description = Tool(function).tool_def.description or ""
        assert "sources[].text" in description and "excerpt" in description
        assert "read_page" in description


def test_curator_instructions_bound_assertions_to_authorized_scope():
    from types import SimpleNamespace
    from folio.agent_runtime.tool_adapter import curator_budget_instruction
    ctx = SimpleNamespace(usage=SimpleNamespace(tool_calls=4),
                          deps=SimpleNamespace(frozen_sources=(SimpleNamespace(page_id="p"),)),
                          usage_limits=SimpleNamespace(tool_calls_limit=80))
    message = curator_budget_instruction(ctx)
    assert "1 frozen Page" in message
    assert "preservation instructions do not prove" in message


def test_last_affordable_body_is_retained_in_delivery_profile():
    import asyncio
    from types import SimpleNamespace
    from tests.test_research_strategy import setup_state
    from folio.agent_runtime.request_budget import RequestBudget

    class Counter:
        async def count(self, messages, *_):
            return 40000 if messages[-1].parts[-1].content.get("body") else 5000

    _, state = setup_state()
    budget = RequestBudget(192000, 128000, 512)
    state.before_model_request(4600, budget, counter=Counter())
    state.settled_tokens = 5000
    ctx = SimpleNamespace(messages=[], tool_call_id="1", tool_name="read_page")
    payload = {"status": "page_read", "body": "measured"}
    assert asyncio.run(state.check_tool_result(ctx, payload)) == payload
    state.prepare_next_model_request()
    assert state.stage == "synthesis"
