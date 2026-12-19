import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai_harness import ToolBudgets
from fastapi import FastAPI
from fastapi.testclient import TestClient

from folio.agent import SampleNoteDeps, sample_demo_agent
from folio.agent_runtime.application import AgentRunApplicationService
from folio.agent_runtime.capabilities import CapabilityAllowlist
from folio.agent_runtime.contracts import (
    ActorIdentity,
    FrozenPageRevision,
    FrozenRunSnapshot,
    ModeDefinition,
    RetrievalRevisionMismatch,
    RunEvent,
    require_current_retrieval_revision,
    select_mode,
    make_event,
)
from folio.agent_runtime.router import agent_run_router
from folio.agent_runtime.stream import encode_event, stream_agent_events
from folio.knowledge import Note
from folio.auth import LocalWorkspaceAuth


def _snapshot(workspace_id=None, context_id=None):
    return FrozenRunSnapshot(
        context_id=context_id or uuid4(),
        workspace_id=workspace_id or uuid4(),
        captured_at=datetime.now(UTC),
        pages=(FrozenPageRevision(
            page_id=uuid4(), revision_id=uuid4(), revision_number=3, title_snapshot="冻结标题"
        ),),
    )


def test_frozen_contract_serialization_and_current_only_retrieval_boundary():
    snapshot = _snapshot()
    assert FrozenRunSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    page = snapshot.pages[0]
    require_current_retrieval_revision(page, page.revision_id)
    with pytest.raises(RetrievalRevisionMismatch):
        require_current_retrieval_revision(page, uuid4())


def test_mode_recommendation_and_explicit_choice_are_server_owned():
    modes = (ModeDefinition(mode_id="registered.a"), ModeDefinition(mode_id="registered.b"))
    assert select_mode(modes, "registered.a").selected_mode_id == "registered.a"
    chosen = select_mode(modes, "registered.a", "registered.b")
    assert chosen.selected_mode_id == "registered.b" and chosen.explicitly_selected
    with pytest.raises(ValueError, match="不可用"):
        select_mode(modes, "registered.a", "client.import.path")


def test_application_service_uses_verified_actor_and_checks_workspace_snapshot():
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)

    class Contexts:
        received = None

        def create_run_snapshot(self, verified_actor, requested_context):
            self.received = (verified_actor, requested_context)
            return _snapshot(workspace_id=workspace_id, context_id=context_id)

    contexts = Contexts()
    service = AgentRunApplicationService(
        contexts, (ModeDefinition(mode_id="test.mode"),),
        lambda _prompt, _modes: "test.mode",
    )
    snapshot, selected = service.prepare(actor, context_id, "question", "test.mode")
    assert contexts.received == (actor, context_id)
    assert snapshot.workspace_id == actor.workspace_id
    assert selected.selected_mode_id == "test.mode"

    bad_service = AgentRunApplicationService(
        type("BadContexts", (), {"create_run_snapshot": lambda *_: _snapshot()})(),
        (ModeDefinition(mode_id="test.mode"),), lambda *_: "test.mode",
    )
    with pytest.raises(PermissionError, match="Workspace"):
        bad_service.prepare(actor, context_id, "question")


def test_capability_allowlist_rejects_client_selected_import_and_default_is_empty():
    assert CapabilityAllowlist().resolve(()) == ()
    allowlist = CapabilityAllowlist({"test.tool_budget": lambda: ToolBudgets(total=1)})
    assert isinstance(allowlist.resolve(("test.tool_budget",))[0], ToolBudgets)
    with pytest.raises(ValueError, match="未批准"):
        allowlist.resolve(("filesystem",))


def test_real_core_and_harness_tool_loop_uses_only_allowlisted_budget():
    allowed = CapabilityAllowlist({"test.tool_budget": lambda: ToolBudgets(total=1)})
    calls = []
    agent = Agent(
        model=TestModel(call_tools=["first", "second"]),
        capabilities=allowed.resolve(("test.tool_budget",)),
    )

    @agent.tool_plain
    def first() -> str:
        calls.append("first")
        return "one"

    @agent.tool_plain
    def second() -> str:
        calls.append("second")
        return "two"

    result = asyncio.run(agent.run("test"))
    assert calls == ["first"]
    assert "no more are allowed" in result.output


def test_core_stream_adapter_emits_ordered_versioned_events_and_calls_demo_tool():
    note = Note(id="sample", title="Example", version=7, blocks=[])
    agent = sample_demo_agent(TestModel(call_tools=["read_sample_note"], custom_output_text="done"))

    async def collect():
        raw = [event async for event in stream_agent_events(
            agent, "read", SampleNoteDeps(lambda: note), tool_args_view=lambda _n, args: args,
            tool_result_view=lambda _n, _r: {
                "note_id": note.id, "title": note.title, "version": note.version,
            },
        )]
        return [json.loads(line) for line in raw]

    events = asyncio.run(collect())
    assert [event["type"] for event in events[:2]] == ["tool-started", "tool-completed"]
    assert events[-1]["type"] == "run-completed"
    assert all(event["type"] == "text-delta" for event in events[2:-1])
    assert all(event["schema_version"] == 1 for event in events)
    assert len({event["run_id"] for event in events}) == 1
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert events[1]["payload"]["result"] == {"note_id": "sample", "title": "Example", "version": 7}
    assert "read_sample_note" == events[0]["payload"]["name"]
    assert RunEvent.model_validate(events[-1]).type == "run-completed"


def test_core_stream_cancellation_stops_an_inflight_tool_and_records_terminal(caplog):
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    agent = Agent(model=TestModel(call_tools=["wait_for_release"]))

    @agent.tool_plain
    async def wait_for_release() -> str:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def scenario():
        caplog.set_level(logging.INFO, logger="folio.agent_runtime.stream")
        async def consume():
            async for _event in stream_agent_events(
                agent, "run", None, tool_args_view=lambda _n, args: args,
                tool_result_view=lambda _n, _result: None,
            ):
                pass

        task = asyncio.create_task(consume())
        await asyncio.wait_for(entered.wait(), timeout=3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(cancelled.wait(), timeout=3)

    asyncio.run(scenario())
    assert "Agent stream cancelled" in caplog.text


def test_workspace_mode_does_not_expose_sample_agent_or_workspace_agent_route(tmp_path):
    from folio.main import create_app

    with TestClient(create_app(f"sqlite:///{tmp_path / 'agent.sqlite3'}", app_mode="workspace")) as client:
        assert client.post("/api/agent/stream", json={"prompt": "x"}).status_code == 404
        assert client.get("/api/notes/sample").status_code == 404


def test_product_fastapi_adapter_uses_authenticated_owner_and_server_context_snapshot():
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    auth = LocalWorkspaceAuth(owner_id=owner_id, token="local-test-token")
    actors = []

    class Contexts:
        def create_run_snapshot(self, actor, requested_context):
            actors.append((actor, requested_context))
            if actor.owner_id != owner_id or requested_context != context_id:
                raise PermissionError
            return _snapshot(workspace_id=workspace_id, context_id=context_id)

    application = AgentRunApplicationService(
        Contexts(), (ModeDefinition(mode_id="test.mode"),), lambda *_: "test.mode",
    )

    async def streamer(actor, snapshot, mode_id, prompt):
        yield encode_event(
            make_event(uuid4(), 1, "run-completed", mode_id=mode_id, prompt=prompt,
                       owner_id=str(actor.owner_id), context_id=str(snapshot.context_id))
        )

    app = FastAPI()
    app.include_router(agent_run_router(auth, application, streamer))
    url = f"/api/workspaces/{workspace_id}/agent/stream"
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.post(url, json={"context_id": str(context_id), "prompt": "question"}).status_code == 401
        assert not actors
        headers = {"Authorization": "Bearer local-test-token"}
        forged = client.post(
            url, headers=headers,
            json={"context_id": str(context_id), "prompt": "question", "owner_id": str(uuid4())},
        )
        assert forged.status_code == 422
        response = client.post(
            url, headers=headers, json={"context_id": str(context_id), "prompt": "question"},
        )
        assert response.status_code == 200
        assert actors == [(ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), context_id)]
        frame = json.loads(response.text)
        assert frame["payload"]["owner_id"] == str(owner_id)
        assert frame["payload"]["context_id"] == str(context_id)


def test_fastapi_stream_disconnect_cancels_agent_iterator(tmp_path, monkeypatch):
    from folio import main as folio_main

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def interruptible_agent_stream(*_args):
        started.set()
        try:
            yield '{"type":"partial"}\n'
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(folio_main, "agent_stream", interruptible_agent_stream)
    app = folio_main.create_app(f"sqlite:///{tmp_path / 'disconnect.sqlite3'}", agent_mode="mock")
    body = b'{"prompt":"cancel this run"}'
    body_sent = False
    disconnected = asyncio.Event()
    sent_messages = []

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent_messages.append(message)
        if message["type"] == "http.response.body" and message.get("body"):
            disconnected.set()

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/api/agent/stream", "raw_path": b"/api/agent/stream", "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1234), "server": ("testserver", 80), "root_path": "",
    }

    asyncio.run(app(scope, receive, send))
    assert started.is_set()
    assert cancelled.is_set()
    assert any(message["type"] == "http.response.start" for message in sent_messages)


def test_agent_runtime_module_boundaries_exclude_database_and_framework_from_contracts():
    root = Path(__file__).parents[1] / "folio" / "agent_runtime"
    for path in root.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "sqlalchemy.orm" not in source
        assert "from sqlalchemy" not in source
    contracts_source = (root / "contracts.py").read_text(encoding="utf-8")
    assert "pydantic_ai" not in contracts_source
    for module_name in ("knowledge.py", "workspaces.py", "knowledge_tree.py", "retrieval_api.py"):
        module_source = (root.parent / module_name).read_text(encoding="utf-8")
        assert "from pydantic_ai" not in module_source
        assert "import pydantic_ai" not in module_source
