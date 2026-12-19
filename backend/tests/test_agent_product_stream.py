import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import TypeAdapter
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.test import TestModel

from folio.agent_runtime.core_adapter import CoreRun
from folio.agent_runtime.product_stream import _RecoveryNotice, _interleave_recovery_events, stream_product_run
from folio.agent_runtime.product_stream import _safe_failure_validation_summary, _safe_retry_reason_category
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.source_ledger import SourceLedger
from folio.agent_runtime.tool_adapter import ToolDependencies
from folio.context_domain import SearchPolicy
from folio.run_tool_gateway import RunToolGateway
from tests.test_agent_request_budget import DeterministicCounter
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401


def test_tool_validation_diagnostics_include_only_safe_schema_path_and_error_type():
    try:
        TypeAdapter(dict[str, int]).validate_python({"blocks": "PRIVATE_BODY_SENTINEL"})
    except Exception as validation_error:
        error = UnexpectedModelBehavior("tool arguments invalid")
        error.__cause__ = validation_error
    else:  # pragma: no cover - the fixture must remain invalid
        raise AssertionError("expected a Pydantic validation error")

    summary = _safe_failure_validation_summary(error)

    assert summary == "validation=blocks:int_parsing"
    assert "PRIVATE_BODY_SENTINEL" not in summary


def test_retry_reason_diagnostic_uses_only_bounded_categories():
    assert _safe_retry_reason_category("retried", "returned") == "model_requested_retry"
    assert _safe_retry_reason_category("success", "section_rejected") == "section_validation_rejected"
    assert _safe_retry_reason_category("success", "section_content_missing") == "section_content_missing"
    assert _safe_retry_reason_category("success", "custom secret text") is None


def test_recovery_event_is_visible_while_model_stream_is_waiting():
    async def scenario():
        recovery_events = asyncio.Queue()
        release_model = asyncio.Event()

        async def model_events():
            await release_model.wait()
            yield "model event"

        await recovery_events.put({"type": "run-recovering", "attempt": 1})
        merged = _interleave_recovery_events(model_events(), recovery_events)
        try:
            recovery = await asyncio.wait_for(anext(merged), timeout=0.2)
            assert recovery == _RecoveryNotice("run-recovering", 1)
            release_model.set()
            assert await asyncio.wait_for(anext(merged), timeout=0.2) == "model event"
            with pytest.raises(StopAsyncIteration):
                await anext(merged)
        finally:
            await merged.aclose()

    asyncio.run(scenario())


def test_stream_completion_is_emitted_only_after_durable_success(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5))
    state = {"status": "running", "committed": False}

    async def commit(_result):
        state["committed"] = True
        state["status"] = "succeeded"

    async def failure():
        state["status"] = "failed"

    async def cancel():
        state["status"] = "cancelled"

    async def status():
        return state["status"]

    async def collect():
        output = []
        async for line in stream_product_run(core, "question", run.run_id, commit_result=commit,
                                             fail_run=failure, cancel_run=cancel, persisted_status=status):
            event = json.loads(line)
            if event["type"] == "run-completed":
                assert state["committed"]
            output.append(event)
        return output

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-completed"
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert [event["type"] for event in events[:2]] == ["tool-started", "tool-completed"]
    assert events[0]["payload"]["args"] == {}
    assert events[1]["payload"]["result"] == {"status": "completed"}
    from sqlalchemy.orm import Session
    from folio.run_models import AgentRunRow
    with Session(_engine) as db:
        counters = db.get_one(AgentRunRow, run.run_id).usage_counters
        assert counters["model_requests"] == 2
        assert counters["estimated_input_tokens"] == 2
        assert counters["output_tokens"] + counters["reserved_output_tokens"] <= 20
        assert sum(counters["model_output_reservations"].values()) == counters["reserved_output_tokens"]


def test_stream_reports_partial_only_after_durable_candidate_commit(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=[], custom_output_text="not valid structured output")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1]),
                   budget=RequestBudget(100, 10, 5))
    state = {"status": "running", "persisted": False}

    async def commit(_result):
        raise ValueError("structured output rejected")

    async def persist_partial():
        state["persisted"] = True
        state["status"] = "partial"

    async def cancel():
        state["status"] = "cancelled"

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", run.run_id, commit_result=commit,
            fail_run=persist_partial, cancel_run=cancel, persisted_status=status,
        )]

    events = asyncio.run(collect())
    assert state["persisted"] is True
    assert events[-1]["type"] == "run-partial"
    assert "run-failed" not in [event["type"] for event in events]


def test_safe_provider_retry_is_visible_in_the_real_run_stream(run_admission_db, monkeypatch):
    import httpx
    from sqlalchemy.orm import Session
    from folio.run_models import AgentRunRow

    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=[], custom_output_text="done")
    original_stream = model.request_stream
    attempts = []

    @asynccontextmanager
    async def fail_once(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise httpx.ConnectError("secret transport detail")
        async with original_stream(*args, **kwargs) as response_stream:
            yield response_stream

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(model, "request_stream", fail_once)
    monkeypatch.setattr("folio.agent_runtime.request_budget.asyncio.sleep", no_wait)
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5))
    state = {"status": "running"}

    async def commit(_result):
        state["status"] = "succeeded"

    async def fail():
        state["status"] = "failed"

    async def cancel():
        state["status"] = "cancelled"

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", run.run_id, commit_result=commit,
            fail_run=fail, cancel_run=cancel, persisted_status=status,
        )]

    events = asyncio.run(collect())
    event_types = [event["type"] for event in events]
    assert attempts == [True, True]
    assert event_types[:2] == ["run-recovering", "run-recovery-completed"]
    assert event_types[-1] == "run-completed"
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    with Session(engine) as db:
        counters = db.get_one(AgentRunRow, run.run_id).usage_counters
        assert counters["model_requests"] == 2
        assert counters["estimated_input_tokens"] == 2


def test_durable_tool_budget_rejects_before_gateway_side_effect(run_admission_db, monkeypatch):
    from sqlalchemy.orm import Session
    from folio.run_models import AgentRunRow

    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    # Simulate a prior tool call (for example, before an in-process recovery).
    service.consume_usage(actor, context_id, session_id, run.run_id, fence=1, tool_calls=1,
                          max_model_requests=10, max_tool_calls=1, max_input_tokens=1000)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]),
                   budget=RequestBudget(100, 10, 5), max_model_requests=10, max_tool_calls=1)
    gateway_calls = []
    monkeypatch.setattr(deps.gateway, "browse", lambda *_args, **_kwargs: gateway_calls.append(True))
    state = {"status": "running"}

    async def commit(_result):
        state["status"] = "succeeded"

    async def fail():
        state["status"] = "failed"

    async def cancel():
        state["status"] = "cancelled"

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", run.run_id, commit_result=commit,
            fail_run=fail, cancel_run=cancel, persisted_status=status,
        )]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-failed"
    assert gateway_calls == []
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, run.run_id)
        assert row.usage_counters["tool_calls"] == 1


def test_durable_request_budget_rejects_before_model_dispatch(run_admission_db, monkeypatch):
    from sqlalchemy.orm import Session
    from folio.run_models import AgentRunRow

    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    service.consume_usage(actor, context_id, session_id, run.run_id, fence=1, model_requests=1,
                          estimated_input_tokens=7, max_model_requests=1, max_input_tokens=1000)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=[], custom_output_text="should not be requested")
    dispatched = []
    original_request = model.request

    async def tracked_request(*args, **kwargs):
        dispatched.append(True)
        return await original_request(*args, **kwargs)

    monkeypatch.setattr(model, "request", tracked_request)
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="disabled",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1]),
                   budget=RequestBudget(100, 10, 5), max_model_requests=1)
    state = {"status": "running"}

    async def commit(_result):
        state["status"] = "succeeded"

    async def fail():
        state["status"] = "failed"

    async def cancel():
        state["status"] = "cancelled"

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", run.run_id, commit_result=commit,
            fail_run=fail, cancel_run=cancel, persisted_status=status,
        )]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-failed"
    assert dispatched == []
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, run.run_id)
        assert row.usage_counters == {
            "model_requests": 1, "tool_calls": 0, "estimated_input_tokens": 7,
        }


def test_response_loss_after_commit_does_not_relabel_success(run_admission_db, monkeypatch):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=[], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="disabled",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1]), budget=RequestBudget(100, 10, 5))
    state = {"status": "running"}
    diagnostics = []
    monkeypatch.setattr("folio.agent_runtime.product_stream.emit_execution_diagnostic", diagnostics.append)

    async def commit(_result):
        state["status"] = "succeeded"
        raise RuntimeError("response lost")

    async def failure():
        raise RuntimeError("cannot alter a successful Run")

    async def cancel():
        pass

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", run.run_id, commit_result=commit, fail_run=failure,
            cancel_run=cancel, persisted_status=status)]

    assert asyncio.run(collect())[-1]["type"] == "run-completed"
    failure_event = next(d for d in diagnostics if d.get("kind") == "run_failure")
    assert failure_event["error_type"] == "RuntimeError"
    assert failure_event["transaction_status"] == "succeeded"
    assert any(frame["function"] == "commit" for frame in failure_event["frames"])
    assert "response lost" not in json.dumps(failure_event)


def test_client_closing_stream_requests_cancellation(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("browse_knowledge_tree",))
    start_run(service, actor, context_id, session_id, run.run_id)
    deps = ToolDependencies(actor, context_id, session_id, run.run_id, 1, RunToolGateway(service), SourceLedger())
    model = TestModel(call_tools=["browse_knowledge_tree"], custom_output_text="done")
    core = CoreRun(model, policy=SearchPolicy(mode_id="research", scope_mode="workspace",
                                              keyword_enabled=False, semantic_enabled=False),
                   deps=deps, counter=DeterministicCounter(model, [1, 1]), budget=RequestBudget(100, 10, 5))
    cancelled = []

    async def unused(*_args):
        return None

    async def cancel():
        cancelled.append(True)

    async def status():
        return "running"

    async def close_early():
        stream = stream_product_run(core, "question", run.run_id, commit_result=unused,
                                    fail_run=unused, cancel_run=cancel, persisted_status=status)
        assert json.loads(await anext(stream))["type"] == "tool-started"
        await stream.aclose()

    asyncio.run(close_early())
    assert cancelled == [True]


def test_execution_exception_emits_terminal_failure_without_logging_exception_payload(caplog):
    class FailedAgent:
        @asynccontextmanager
        async def run_stream_events(self, *_args, **_kwargs):
            raise RuntimeError("sensitive provider response must not be logged")
            yield  # pragma: no cover - the async context manager raises on entry

    core = SimpleNamespace(
        heartbeat_scope=lambda: _async_noop_context(),
        agent=FailedAgent(), deps=SimpleNamespace(research=None),
    )
    state = {"status": "running"}

    async def unused():
        return None

    async def fail():
        state["status"] = "failed"

    async def status():
        return state["status"]

    async def collect():
        return [json.loads(line) async for line in stream_product_run(
            core, "question", uuid4(), commit_result=unused, fail_run=fail,
            cancel_run=unused, persisted_status=status,
        )]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-failed"
    assert "sensitive provider response" not in caplog.text


@asynccontextmanager
async def _async_noop_context():
    yield


def test_structured_final_text_is_published_only_after_durable_commit():
    from pydantic_ai import AgentRunResultEvent
    from folio.agent_runtime.final_output import StructuredAnswer

    class Agent:
        @asynccontextmanager
        async def run_stream_events(self, *_args, **_kwargs):
            async def events():
                yield AgentRunResultEvent(SimpleNamespace(output=StructuredAnswer(text="final")))
            yield events()

    async def preflight():
        pass

    core = SimpleNamespace(heartbeat_scope=lambda: _async_noop_context(), agent=Agent(),
                           deps=SimpleNamespace(research=None, web_sources={}), limits=None,
                           cancellation=None, preflight=preflight)

    async def run(fail_commit):
        state = {"status": "running"}
        async def commit(_result):
            if fail_commit:
                raise ValueError("commit failed")
            state["status"] = "succeeded"
        async def fail():
            state["status"] = "failed"
        async def status():
            return state["status"]
        async def noop():
            pass
        return [json.loads(line) async for line in stream_product_run(
            core, "question", uuid4(), commit_result=commit, fail_run=fail,
            cancel_run=noop, persisted_status=status,
        )]

    success = asyncio.run(run(False))
    assert [item["type"] for item in success] == ["text-delta", "run-completed"]
    assert success[0]["payload"]["delta"] == "final"
    failure = asyncio.run(run(True))
    assert [item["type"] for item in failure] == ["run-failed"]
