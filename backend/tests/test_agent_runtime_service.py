import asyncio
import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel
from sqlalchemy.engine import create_engine
from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService, RuntimeUnavailable
from folio.agent_runtime.contracts import ActorIdentity
from folio.auth import LocalWorkspaceAuth
from folio.context_domain import ContextCreate
from folio.context_service import ContextApplicationService
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
from folio.knowledge_tree import PageRevisionRow
from folio.run_models import AgentRunRow
from folio.session_models import RunInputSnapshotRow
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate
from folio.main import create_app


class DeterministicCounter:
    protocol_version = "test-only-runtime"

    def __init__(self, model):
        self.validated_model_id = model.model_name

    async def count(self, *_args):
        return 10


def test_budget_failures_have_clear_safe_user_messages():
    from pydantic_ai.exceptions import IncompleteToolCall, UsageLimitExceeded
    from folio.agent_runtime.product_stream import safe_failure_message
    from folio.agent_runtime.request_budget import RequestBudgetExceeded
    assert '上下文' in safe_failure_message(RequestBudgetExceeded('secret input'))
    assert '不完整' in safe_failure_message(IncompleteToolCall('secret output'))
    assert '限制' in safe_failure_message(UsageLimitExceeded('secret output'))
    assert 'secret' not in safe_failure_message(IncompleteToolCall('secret output'))


def test_provider_failures_have_actionable_redacted_messages():
    from pydantic_ai.exceptions import ModelHTTPError, ModelServerError
    from folio.agent_runtime.product_stream import safe_failure_message
    cases = [(ModelHTTPError(401, 'model', body={'secret': 'private'}), '凭证'),
             (ModelHTTPError(429, 'model', body={'secret': 'private'}), '限流'),
             (ModelServerError('model', 'private'), '服务')]
    for error, expected in cases:
        message = safe_failure_message(error)
        assert expected in message and 'private' not in message


def _runtime(engine):
    holder = {}

    def model_factory():
        holder["model"] = TestModel(call_tools=[])
        return holder["model"]

    return AgentRuntimeService(
        engine, model_factory=model_factory,
        counter_factory=lambda: DeterministicCounter(holder["model"]),
        budget=RequestBudget(max_total_tokens=1000, reserve_output_tokens=100, safety_margin_tokens=20),
    )


def test_durable_document_citation_can_commit_without_persisting_uncited_chat_summary():
    from folio.agent_runtime.runtime_service import persistable_assistant_message

    message = persistable_assistant_message(
        "Draft ready.", source_refs=(), has_formal_sources=True, has_citations=False,
        has_document_citations=True,
    )

    assert message.content is None
    assert message.retention_state == "omitted"
    assert message.retention_class == "unknown"


def test_uncited_knowledge_answer_without_document_citations_still_fails_closed():
    from folio.agent_runtime.runtime_service import persistable_assistant_message
    from folio.agent_runtime.final_output import MissingVerifiedCitation

    with pytest.raises(MissingVerifiedCitation, match="verified citations"):
        persistable_assistant_message(
            "Unsupported claim.", source_refs=(), has_formal_sources=True, has_citations=False,
            has_document_citations=False,
        )


def test_uncited_editing_acknowledgement_is_omitted_when_a_proposal_is_retained():
    from folio.agent_runtime.runtime_service import persistable_assistant_message

    message = persistable_assistant_message(
        "已准备好待审核修改。", source_refs=((uuid4(), uuid4()),), has_formal_sources=True,
        has_citations=False, has_document_citations=False, has_persisted_artifact=True,
    )

    assert message.content is None
    assert message.retention_state == "omitted"
    assert message.retention_class == "unknown"


def test_uncited_partial_research_result_can_keep_complete_source_manifest():
    from folio.agent_runtime.runtime_service import persistable_assistant_message

    page_id, revision_id = uuid4(), uuid4()
    message = persistable_assistant_message(
        "当前范围没有找到支持该结论的资料。", source_refs=((page_id, revision_id),),
        has_formal_sources=True, has_citations=False, has_document_citations=False,
        allow_uncited_partial=True,
    )

    assert message.content
    assert message.retention_state == "source_bound"
    assert message.source_refs == ((page_id, revision_id),)


def test_curator_metadata_findings_are_source_bound_without_fabricating_citation():
    from folio.agent_runtime.runtime_service import persistable_assistant_message

    refs = ((uuid4(), uuid4()),)
    message = persistable_assistant_message(
        "发现一篇没有标签的页面。", source_refs=refs, has_formal_sources=True,
        has_citations=False, has_document_citations=False, allow_uncited_metadata=True,
    )

    assert message.content == "发现一篇没有标签的页面。"
    assert message.retention_state == "source_bound"
    assert message.source_refs == refs


def test_environment_disables_run_admission_without_verified_counter(monkeypatch):
    monkeypatch.setenv("FOLIO_RUNTIME_PROVIDER", "disabled")
    monkeypatch.setenv("FOLIO_RUNTIME_MODEL", "deepseek-flash")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")

    runtime = AgentRuntimeService.from_environment(engine=None)

    assert runtime.enabled is False
    with pytest.raises(RuntimeUnavailable):
        runtime.admit(ActorIdentity(owner_id=uuid4(), workspace_id=uuid4()), uuid4(), uuid4(), uuid4())


def test_environment_blocks_paid_provider_without_verified_cost_limit(monkeypatch):
    monkeypatch.setenv("FOLIO_RUNTIME_PROVIDER", "disabled")
    monkeypatch.setenv("FOLIO_RUNTIME_MODEL", "gpt-4.1-mini")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)

    runtime = AgentRuntimeService.from_environment(engine=None)

    # A verified token counter alone does not establish a $1 spending cap.
    assert runtime.enabled is False
    assert runtime.resource_limits.max_total_tokens == 65_536
    assert runtime.resource_limits.max_model_requests == 56
    assert runtime.resource_limits.max_tool_calls == 80
    assert runtime.resource_limits.deadline_minutes == 35


def test_resource_limits_are_configurable_and_reject_unsafe_bounds(monkeypatch):
    from folio.agent_runtime.runtime_service import RuntimeResourceLimits
    monkeypatch.setenv('FOLIO_RUNTIME_MAX_TOKENS', '24000')
    monkeypatch.setenv('FOLIO_RUNTIME_MAX_REQUESTS', '24')
    monkeypatch.setenv('FOLIO_RUNTIME_MAX_TOOL_CALLS', '40')
    monkeypatch.setenv('FOLIO_RUNTIME_DEADLINE_MINUTES', '12')
    assert RuntimeResourceLimits.from_environment() == RuntimeResourceLimits(24000, 24, 40, 12, 1_000_000)
    monkeypatch.setenv('FOLIO_RUNTIME_DEADLINE_MINUTES', '36')
    with pytest.raises(ValueError, match='Invalid Run deadline'):
        RuntimeResourceLimits.from_environment()


def test_minimax_provider_enabled_with_frozen_cost_cap(monkeypatch):
    monkeypatch.setenv('FOLIO_RUNTIME_PROVIDER', 'minimax')
    monkeypatch.setenv('FOLIO_RUNTIME_MODEL', 'MiniMax-M2.7')
    monkeypatch.setenv('MINIMAX_API_KEY', 'test-only')
    runtime = AgentRuntimeService.from_environment(engine=None)
    assert runtime.enabled
    assert runtime.resource_limits.max_cost_micros == 1_000_000


def test_runtime_service_runs_core_and_atomically_commits_turn(tmp_path):
    database = f"sqlite:///{tmp_path / 'runtime.sqlite3'}"
    migrate(database, "0016")
    engine = create_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    contexts = ContextApplicationService(engine)
    context = contexts.create_context(owner_id, workspace.id, ContextCreate(
        name="Runtime Test", goal="Answer carefully", instructions="Do not invent sources.",
    ))
    preview = contexts.preview_refresh(owner_id, workspace.id, context.id)
    contexts.refresh(owner_id, workspace.id, context.id, context.config_version, preview.fingerprint)
    actor = __import__("folio.agent_runtime.contracts", fromlist=["ActorIdentity"]).ActorIdentity(
        owner_id=owner_id, workspace_id=workspace.id,
    )
    session = SessionApplicationService(engine).create(actor, context.id)
    SessionApplicationService(engine).set_mode(actor, context.id, session.id, expected_config_version=1, mode_id='editing')
    runtime = _runtime(engine)
    admission = runtime.admit(actor, context.id, session.id, uuid4())

    async def collect():
        return [json.loads(line) async for line in runtime.events(actor, context.id, session.id,
                                                                 admission, "What is the plan?")]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-completed"
    assert events[-1]["run_id"] == str(admission.run_id)
    history = SessionApplicationService(engine).history(actor, context.id, session.id)
    assert [item.role for item in history.messages] == ["user", "assistant"]
    assert history.messages[0].content == "What is the plan?"
    assert history.messages[1].content
    assert runtime.runs.status(actor, context.id, session.id, admission.run_id).status == "succeeded"
    engine.dispose()


def test_valid_editing_draft_survives_final_request_budget_stop_as_partial(tmp_path):
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    from folio.editing_draft_models import EditingPageDraftRow
    from folio.agent_runtime.runtime_service import RuntimeResourceLimits

    database = f"sqlite:///{tmp_path / 'runtime-partial-draft.sqlite3'}"
    migrate(database, "head")
    engine = create_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=session.config_version, mode_id="editing")
    calls = []

    async def stream(messages, info):
        calls.append(info)
        if len(calls) == 1:
            name = "create_page_draft_candidate"
            args = {
                "title": "Draft preserved",
                    "markdown": "Reviewable body",
            }
        else:
            name = info.output_tools[0].name
            args = {"not_the_answer_schema": True}
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args, ensure_ascii=False))}

    model = FunctionModel(stream_function=stream)
    runtime = AgentRuntimeService(
        engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=1000, reserve_output_tokens=100, safety_margin_tokens=20),
        resource_limits=RuntimeResourceLimits(1000, 2, 20, 5),
    )
    admission = runtime.runs.admit(actor, None, session.id, uuid4(), capability_ids=None,
                                   web_enabled=False, edit_scope="create")

    async def collect():
        return [json.loads(line) async for line in runtime.events(actor, None, session.id,
                                                                      admission, "Create a draft")]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-partial", events
    assert events[-2]["type"] == "text-delta"
    assert runtime.runs.status(actor, None, session.id, admission.run_id).status == "partial"
    with Session(engine) as db:
        draft = db.scalar(select(EditingPageDraftRow).where(
            EditingPageDraftRow.run_id == admission.run_id,
        ))
        run = db.get_one(AgentRunRow, admission.run_id)
        assert draft is not None and draft.title == "Draft preserved"
        assert run.committed_turn_id is not None and run.terminal_code == "partial_result"
    assert sessions.history(actor, None, session.id).messages[-1].content.startswith("运行未完整完成")
    token = "partial-run-test-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner_id, token),
                     agent_runtime=runtime)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001)) as client:
        run_url = f"/api/workspaces/{workspace.id}/sessions/{session.id}/runs/{admission.run_id}"
        status_response = client.get(run_url, headers={"Authorization": f"Bearer {token}"})
        assert status_response.status_code == 200
        assert status_response.json()["status"] == "partial"
        reconnect = client.get(run_url + "/events", headers={"Authorization": f"Bearer {token}"})
        assert reconnect.status_code == 200
        assert json.loads(reconnect.text)["type"] == "run-partial"
    engine.dispose()


def test_transient_run_input_is_used_without_persisting_user_or_derived_text(tmp_path):
    from types import SimpleNamespace

    database = f"sqlite:///{tmp_path / 'runtime-transient.sqlite3'}"
    migrate(database, "0016")
    engine = create_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    contexts = ContextApplicationService(engine)
    context = contexts.create_context(owner_id, workspace.id, ContextCreate(
        name="Transient Runtime", goal="Answer carefully", instructions="Do not retain temporary material.",
    ))
    preview = contexts.preview_refresh(owner_id, workspace.id, context.id)
    contexts.refresh(owner_id, workspace.id, context.id, context.config_version, preview.fingerprint)
    from folio.agent_runtime.contracts import ActorIdentity
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create(actor, context.id)
    SessionApplicationService(engine).set_mode(actor, context.id, session.id, expected_config_version=1, mode_id='editing')
    runtime = _runtime(engine)
    admission = runtime.admit(actor, context.id, session.id, uuid4())
    private_prompt = "PRIVATE_PROMPT_6f90"
    private_source = "PRIVATE_SOURCE_a14c"
    transient = SimpleNamespace(kind="pasted_text", text=private_source)

    async def collect():
        return [json.loads(line) async for line in runtime.events(
            actor, context.id, session.id, admission, private_prompt, transient_inputs=(transient,),
        )]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-completed"
    history = SessionApplicationService(engine).history(actor, context.id, session.id)
    assert len(history.messages) == 2
    assert all(message.content is None and message.retention_state == "omitted" for message in history.messages)
    assert all(private_prompt not in str(message.model_dump()) and private_source not in str(message.model_dump())
               for message in history.messages)
    from sqlalchemy import text
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT * FROM agent_runs")).all()
    assert private_prompt not in str(rows) and private_source not in str(rows)
    engine.dispose()


def test_run_api_transient_input_limits_reject_unbounded_payloads():
    import pytest
    from pydantic import ValidationError
    from folio.agent_runtime.runtime_api import StartRunRequest

    with pytest.raises(ValidationError):
        StartRunRequest.model_validate({
            "submission_id": str(uuid4()), "prompt": "hello",
            "transient_inputs": [{"kind": "pasted_text", "text": "x" * 20_001}],
        })
    with pytest.raises(ValidationError):
        StartRunRequest.model_validate({
            "submission_id": str(uuid4()), "prompt": "hello",
            "transient_inputs": [{"kind": "pasted_text", "text": "临" * 15_000}] * 3,
        })


def test_real_run_api_uses_owner_auth_and_testmodel_core(tmp_path):
    database = f"sqlite:///{tmp_path / 'runtime-api.sqlite3'}"
    migrate(database, "head")
    engine = create_engine(database)
    owner_id, token = uuid4(), "runtime-test-token"
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    from folio.agent_runtime.contracts import ActorIdentity
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    target = KnowledgeTreeService(engine).create_node(
        owner_id, workspace.id, NodeCreate(kind="page", title="Explicit Edit Target"),
    )
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=1, mode_id='editing')
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner_id, token),
                     agent_runtime=_runtime(engine))
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        url = f"/api/workspaces/{workspace.id}/sessions/{session.id}/runs/stream"
        body = {"submission_id": str(uuid4()), "prompt": "Summarize the goal.",
                "editable_target_page_id": str(target.id)}
        assert client.post(url, json=body).status_code == 401
        response = client.post(url, headers={"Authorization": f"Bearer {token}"}, json=body)
        assert response.status_code == 200
        events = [json.loads(line) for line in response.text.splitlines() if line]
        assert events[-1]["type"] == "run-completed", events[-1].get("payload")
        run_id = events[-1]["run_id"]
        status = client.get(url.rsplit("/stream", 1)[0] + f"/{events[-1]['run_id']}",
                            headers={"Authorization": f"Bearer {token}"})
        assert status.status_code == 200
        assert status.json()["status"] == "succeeded"
        events_url = url.rsplit('/stream', 1)[0] + f'/{run_id}/events'
        assert client.get(events_url).status_code == 401
        resumed = client.get(events_url, headers={"Authorization": f"Bearer {token}"})
        assert resumed.status_code == 200
        assert json.loads(resumed.text)['type'] == 'run-completed'
        wrong_session = events_url.replace(str(session.id), str(uuid4()))
        assert client.get(wrong_session, headers={"Authorization": f"Bearer {token}"}).status_code == 404
        cancel_url = url.rsplit('/stream', 1)[0] + f"/submissions/{body['submission_id']}/cancel"
        cancelled = client.post(cancel_url, headers={"Authorization": f"Bearer {token}"})
        assert cancelled.status_code == 200
        assert cancelled.json()['accepted'] is False and cancelled.json()['status'] == 'succeeded'
        with Session(engine) as db:
            run = db.get(AgentRunRow, UUID(run_id))
            snapshot = db.get(RunInputSnapshotRow, run.run_input_snapshot_id)
            assert snapshot.schema_version == 2
            assert snapshot.basis["editable_target"]["page_id"] == str(target.id)
            assert snapshot.basis["editable_target"]["revision_id"] == str(
                    db.get(PageRevisionRow, (target.id, 1)).revision_id
            )
        current = client.get(url.rsplit("/stream", 1)[0] + "/current",
                             headers={"Authorization": f"Bearer {token}"})
        assert current.status_code == 200
        assert current.json()["status"] == "succeeded"
    engine.dispose()


def test_editing_complex_plan_auto_admits_and_streams_without_plan_approval(tmp_path):
    database = f"sqlite:///{tmp_path / 'editing-plan-api.sqlite3'}"
    migrate(database, "head")
    engine = create_engine(database)
    owner_id, token = uuid4(), "editing-plan-test-token"
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    from folio.agent_runtime.contracts import ActorIdentity
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    SessionApplicationService(engine).set_mode(actor, None, session.id,
        expected_config_version=1, mode_id="editing")
    holder = {}
    models = iter((
        TestModel(call_tools=[], custom_output_args={
            "decision": "plan", "plan": {"goal": "检索方案比较",
                "dimensions": [{"id": "quality", "objective": "比较检索质量"}],
                "deliverable": "分节文档"},
        }),
        TestModel(call_tools=[], custom_output_args={"text": "比较草稿已准备。", "citations": []}),
    ))

    def model_factory():
        holder["model"] = next(models)
        return holder["model"]

    runtime = AgentRuntimeService(
        engine, model_factory=model_factory,
        counter_factory=lambda: DeterministicCounter(holder["model"]),
        budget=RequestBudget(max_total_tokens=1000, reserve_output_tokens=100, safety_margin_tokens=20),
    )
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner_id, token),
                     agent_runtime=runtime)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        url = f"/api/workspaces/{workspace.id}/sessions/{session.id}/runs/stream"
        response = client.post(url, headers={"Authorization": f"Bearer {token}"}, json={
            "submission_id": str(uuid4()), "prompt": "撰写一份多章节检索方案比较",
        })
        assert response.status_code == 200, response.text
        events = [json.loads(line) for line in response.text.splitlines() if line]
        assert events[-1]["type"] == "run-completed", events[-1]
        assert "add_editing_document_section" not in {
            tool.name for tool in holder["model"].last_model_request_parameters.function_tools
        }
        with Session(engine) as db:
            run = db.get_one(AgentRunRow, UUID(events[-1]["run_id"]))
            assert run.status == "succeeded"
            assert {"web_search", "web_read"}.issubset(run.capability_ids)
    engine.dispose()


def test_uncited_research_failure_survives_status_read_and_reconnect(tmp_path):
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel

    database = f"sqlite:///{tmp_path / 'citation-failure.sqlite3'}"
    migrate(database, "head")
    engine = create_engine(database)
    owner_id, token = uuid4(), "runtime-test-token"
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    node = KnowledgeTreeService(engine).create_node(owner_id, workspace.id, NodeCreate(kind="page", title="Source"))
    session = SessionApplicationService(engine).create_for_workspace(actor)
    attempts = 0

    async def stream(_messages, info):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            name, args = "read_page", {"page_id": str(node.id)}
        else:
            name, args = info.output_tools[0].name, {"text": "Uncited content"}
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args))}

    model = FunctionModel(stream_function=stream)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model, counter_factory=lambda: DeterministicCounter(model),
                                  budget=RequestBudget(8000, 100, 20))
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner_id, token),
                     agent_runtime=runtime)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        base = f"/api/workspaces/{workspace.id}/sessions/{session.id}/runs"
        response = client.post(base + "/stream", headers=headers, json={
            "submission_id": str(uuid4()), "prompt": "What is shown?", "web_enabled": False,
            "mentions": [{"node_id": str(node.id), "kind": "page"}],
        })
        assert response.status_code == 200, response.text
        failure = [json.loads(line) for line in response.text.splitlines()][-1]
        assert attempts > 2, failure
        assert failure["type"] == "run-failed"
        assert failure["payload"]["failure_code"] == "citation_missing"
        assert failure["payload"]["failure_stage"] == "output"
        status = client.get(base + "/current", headers=headers).json()
        assert status["failure"]["code"] == "citation_missing"
        assert status["failure"]["stage"] == "output"
        replay = client.get(f"{base}/{failure['run_id']}/events", headers=headers)
        assert json.loads(replay.text)["payload"] == failure["payload"]
        assert "Uncited content" not in response.text
    engine.dispose()
