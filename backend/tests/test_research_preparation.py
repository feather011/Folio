import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic_ai.models.test import TestModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from folio.agent_runtime.research_plans import PlanUnavailable
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.request_budget import RequestBudget
from folio.run_models import AgentRunRow
from folio.run_service import RunAdmissionConflict
from tests.test_agent_run_admission import run_admission_db
from tests.test_agent_runtime_service import DeterministicCounter


@pytest.fixture
def prep(run_admission_db):
    engine, actor, context, session, _ = run_admission_db
    model = TestModel(call_tools=[], custom_output_args={
        'decision': 'plan', 'plan': {'goal': '比较成本', 'dimensions': [{'id': 'main', 'objective': '成本'}],
                                     'deliverable': '简报'},
    })
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=1000, safety_margin_tokens=100))
    return runtime, actor, context, session


def prepare(prep, prompt='请先展示计划，比较各方案'):
    runtime, actor, context, session = prep
    return asyncio.run(runtime.research_preparation.prepare(actor, context, session, prompt, preference='plan'))


def test_aq04_ordinary_research_skips_model_classification(prep):
    runtime, actor, context, session = prep
    def no_classifier():
        pytest.fail('ordinary research must not call the model during preparation')
    runtime.model_factory = no_classifier
    result = asyncio.run(runtime.research_preparation.prepare(
        actor, context, session, '请分析这些资料之间的关系，并说明可能的区别'))
    assert result['decision'] == 'direct'


def test_explicit_plan_preview_serializes_expiration(prep):
    from fastapi.testclient import TestClient
    from folio.auth import LocalWorkspaceAuth
    from folio.main import create_app

    runtime, actor, _context, session = prep
    app = create_app(runtime.engine.url.render_as_string(hide_password=False), app_mode='workspace',
                     local_auth=LocalWorkspaceAuth(actor.owner_id, 'test-token'), agent_runtime=runtime)
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
        response = client.post(f'/api/workspaces/{actor.workspace_id}/sessions/{session}/runs/research/prepare',
            headers={'Authorization': 'Bearer test-token'},
            json={'prompt': '请先展示计划，比较各方案', 'preference': 'plan'})
    assert response.status_code == 200
    assert response.json()['decision'] == 'plan'
    assert isinstance(response.json()['expires_at'], str)
    assert response.json()['limits'] == {'max_model_requests': 12, 'max_tool_calls': 20,
                                         'max_context_tokens': 16000, 'output_reserve_tokens': 1000}


def admit(prep, preview, prompt='请先展示计划，比较各方案', **kwargs):
    from uuid import UUID
    runtime, actor, context, session = prep
    return runtime.research_preparation.admit(actor, context, session, uuid4(), prompt,
                                             UUID(preview['handle']), action='confirm', **kwargs)


def test_preview_uses_actual_testmodel_no_run_and_confirm_replays(prep):
    runtime, actor, context, session = prep
    preview = prepare(prep)
    assert preview['decision'] == 'plan'
    with Session(runtime.engine) as db:
        assert db.scalar(select(func.count()).select_from(AgentRunRow)) == 0
    first = admit(prep, preview)
    repeated = admit(prep, preview)
    assert repeated.run_id == first.run_id and repeated.duplicate_submission
    with Session(runtime.engine) as db:
        assert db.scalar(select(func.count()).select_from(AgentRunRow)) == 1


def test_plan_classification_diagnostics_identify_bounded_preparation_stage(prep, monkeypatch, tmp_path):
    import json

    path = tmp_path / "preparation.jsonl"
    monkeypatch.setenv("FOLIO_AGENT_DIAGNOSTICS_PATH", str(path))
    runtime, actor, context, session = prep
    runtime.sessions.set_mode(actor, context, session, expected_config_version=1, mode_id="editing")
    preview = prepare(prep)
    assert preview["decision"] == "plan"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    completed = next(item for item in records if item.get("event") == "model_request_completed")
    assert completed["stage"] == "preparation"
    assert completed["purpose"] == "editing_plan_classification"
    assert completed["max_model_requests"] == 1
    assert completed["model_requests_used"] == 1


def test_failed_admission_does_not_consume_plan(prep):
    runtime, actor, context, session = prep
    preview = prepare(prep)
    active = runtime.admit(actor, context, session, uuid4())
    with pytest.raises(RunAdmissionConflict):
        admit(prep, preview)
    from folio.agent_runtime.run_domain import RunState, RunTerminalCode
    runtime.runs.transition(actor, context, session, active.run_id, fence=1, target=RunState.CANCELLED,
                            terminal_code=RunTerminalCode.DISCONNECTED)
    assert admit(prep, preview).status == 'created'


def test_basis_change_wrong_request_and_expiry_reject(prep):
    runtime, actor, context, session = prep
    preview = prepare(prep)
    with pytest.raises(PlanUnavailable):
        admit(prep, preview, '另一请求')
    runtime.sessions.set_mode(actor, context, session, expected_config_version=1, mode_id='editing')
    with pytest.raises(PlanUnavailable):
        admit(prep, preview)
    runtime.research_preparation.store.clock = lambda: runtime.research_preparation.store.entries[
        __import__('uuid').UUID(preview['handle'])].expires_at
    with pytest.raises(PlanUnavailable):
        admit(prep, preview)


def test_two_concurrent_confirmations_admit_exactly_once(prep):
    preview = prepare(prep)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: admit(prep, preview), range(2)))
    assert len({r.run_id for r in results}) == 1
    assert sum(not r.duplicate_submission for r in results) == 1


def test_plan_edit_skip_and_illegal_reedit(prep):
    from uuid import UUID
    from folio.agent_runtime.research_plans import ResearchPlan
    runtime, actor, context, session = prep
    preview = prepare(prep)
    edited = ResearchPlan(goal='更聚焦的成本比较', dimensions=[{'id': 'cost', 'objective': '运维成本'}])
    result = runtime.research_preparation.admit(actor, context, session, uuid4(),
        '请先展示计划，比较各方案', UUID(preview['handle']), action='skip', plan=edited)
    assert runtime.research_preparation.take_plan(result.run_id) == edited
    with pytest.raises(PlanUnavailable):
        admit(prep, preview)


def test_obvious_direct_does_not_call_model_and_classifier_failure_is_bounded(prep):
    runtime, actor, context, session = prep
    calls = []
    def broken():
        calls.append(True)
        raise RuntimeError('No provider text should escape')
    runtime.model_factory = broken
    simple = asyncio.run(runtime.research_preparation.prepare(actor, context, session, '什么是索引？'))
    assert simple['decision'] == 'direct' and not calls
    failed = asyncio.run(runtime.research_preparation.prepare(actor, context, session, '再仔细研究一下这些内容',
                                                               preference='plan'))
    assert failed['decision'] == 'choose' and len(calls) == 1


def test_complex_editing_plan_auto_continues_without_user_confirmation(prep):
    from folio.agent_runtime.research_plans import ResearchPlan
    runtime, actor, context, session = prep
    model = runtime.model_factory()
    captured_requests = []
    original_request = model.request

    async def capture_request(messages, model_settings, model_request_parameters):
        captured_requests.extend(messages)
        return await original_request(messages, model_settings, model_request_parameters)

    model.request = capture_request
    runtime.model_factory = lambda: model
    runtime.sessions.set_mode(actor, context, session, expected_config_version=1, mode_id='editing')
    preview = asyncio.run(runtime.research_preparation.prepare(
        actor, context, session, '撰写一份比较知识检索方案的多章节说明',
    ))
    assert preview['decision'] == 'plan' and preview['auto_continue'] is True
    result = runtime.research_preparation.admit(
        actor, context, session, uuid4(), '撰写一份比较知识检索方案的多章节说明',
        __import__('uuid').UUID(preview['handle']), action='confirm', plan=ResearchPlan.model_validate(preview['plan']),
        version=preview['version'],
    )
    assert not result.duplicate_submission and result.basis.mode == 'editing'
    prompt_text = "\n".join(
        part.content for message in captured_requests
        for part in getattr(message, "parts", ()) if isinstance(getattr(part, "content", None), str)
    )
    assert "follow an explicit chapter count and titles" in prompt_text
    assert "Produce 1-4 short dimensions" in prompt_text


def test_focused_editing_direct_intent_does_not_activate_research_strategy(prep):
    from uuid import UUID
    runtime, actor, context, session = prep
    runtime.sessions.set_mode(actor, context, session, expected_config_version=1, mode_id='editing')
    prompt = 'Answer directly with a simple wording-only revision of the selected paragraph.'
    preview = asyncio.run(runtime.research_preparation.prepare(
        actor, context, session, prompt, preference='direct',
    ))
    assert preview['decision'] == 'direct'
    result = runtime.research_preparation.admit(
        actor, context, session, uuid4(), prompt, UUID(preview['handle']), action='confirm',
        version=preview['version'],
    )
    assert runtime.research_preparation.take_plan(result.run_id) is None


def test_wrong_owner_and_tampered_handle_reject_without_run(prep):
    from uuid import UUID
    from folio.session_service import SessionNotFound
    runtime, actor, context, session = prep
    preview = prepare(prep)
    with pytest.raises(SessionNotFound):
        runtime.research_preparation.admit(actor.model_copy(update={'owner_id': uuid4()}),
            context, session, uuid4(), '请先展示计划，比较各方案', UUID(preview['handle']), action='confirm')
    with pytest.raises(PlanUnavailable):
        runtime.research_preparation.admit(actor, context, session, uuid4(),
            '请先展示计划，比较各方案', uuid4(), action='confirm')


def test_web_capability_defaults_on_for_research_and_is_frozen_per_run(prep):
    from folio.run_models import AgentRunRow
    from folio.session_models import RunInputSnapshotRow
    from sqlalchemy import select

    runtime, actor, context, session = prep
    first_submission = uuid4()
    first = runtime.runs.admit(actor, context, session, first_submission, capability_ids=None)
    assert {"web_search", "web_read"}.issubset(first.basis.capability_ids)
    with Session(runtime.engine) as db:
        row = db.get(AgentRunRow, first.run_id)
        snapshot = db.get(RunInputSnapshotRow, row.context_snapshot_id)
        assert snapshot.basis["web_enabled"] is True

    replay = runtime.runs.admit(actor, context, session, first_submission, capability_ids=None, web_enabled=False)
    assert replay.run_id == first.run_id and replay.duplicate_submission
    with Session(runtime.engine) as db:
        original = db.get(AgentRunRow, replay.run_id)
        assert {"web_search", "web_read"}.issubset(original.capability_ids)

    from folio.agent_runtime.run_domain import RunState, RunTerminalCode
    runtime.runs.transition(actor, context, session, first.run_id, fence=1, target=RunState.CANCELLED,
                            terminal_code=RunTerminalCode.DISCONNECTED)
    second = runtime.runs.admit(actor, context, session, uuid4(), capability_ids=None, web_enabled=False)
    assert not set(("web_search", "web_read")).intersection(second.basis.capability_ids)
    with Session(runtime.engine) as db:
        row = db.get(AgentRunRow, second.run_id)
        snapshot = db.get(RunInputSnapshotRow, row.context_snapshot_id)
        assert snapshot.basis["web_enabled"] is False


def test_web_capability_is_rejected_for_curator(prep):
    runtime, actor, context, session = prep
    runtime.sessions.set_mode(actor, context, session, expected_config_version=1, mode_id="curator")
    from folio.run_service import RunAdmissionConflict
    with pytest.raises(RunAdmissionConflict, match="Editing or Research"):
        runtime.runs.admit(actor, context, session, uuid4(), capability_ids=None, web_enabled=True)
