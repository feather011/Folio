from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session

from folio.run_service import RunAdmissionConflict, RunAdmissionService, RunFenceLost, RunResourceLimitExceeded
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.context_engineering import effective_run_snapshot
from folio.context_domain import ContextBudget, ContextCreate
from folio.context_domain import ContextConfig
from folio.context_service import ContextApplicationService, SourceUnavailable
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.run_models import AgentRunRow
from folio.agent_runtime.run_domain import RunState, RunTerminalCode
from folio.agent_runtime.source_ledger import SourceLedger
from folio.session_service import SessionApplicationService, SessionConflict, SessionNotFound
from folio.session_models import SessionTurnRow
from folio.session_domain import SessionSelector
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_page_versions import make_blocks
from tests.test_session_persistence import _commit_candidate


def heartbeat_in_process(database, actor_json, context_id, session_id, run_id, process_id):
    from uuid import UUID

    engine = create_engine(database, hide_parameters=True)
    try:
        actor = ActorIdentity.model_validate_json(actor_json)
        service = RunAdmissionService(engine, SessionApplicationService(engine), process_instance_id=UUID(process_id))
        return service.heartbeat(actor, UUID(context_id), UUID(session_id), UUID(run_id), fence=1)
    finally:
        engine.dispose()


def start_run(service, actor, context_id, session_id, run_id):
    service.transition(actor, context_id, session_id, run_id, fence=1, target=RunState.PREPARING)
    service.transition(actor, context_id, session_id, run_id, fence=1, target=RunState.RUNNING)


@pytest.fixture
def run_admission_db(database):
    # These tests exercise the pre-V2 Context-backed Runtime contract. Keep
    # them on the last schema where Context is a product aggregate; current
    # Workspace-owned behavior is exercised by the V2 API and E2E tests.
    migrate(database, "0016")
    engine = create_engine(database, hide_parameters=True)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    context_service = ContextApplicationService(engine)
    context = context_service.create_context(owner_id, workspace.id, ContextCreate(name="Run tests"))
    preview = context_service.preview_refresh(owner_id, workspace.id, context.id)
    context_service.refresh(owner_id, workspace.id, context.id, context.config_version, preview.fingerprint)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create(actor, context.id)
    service = RunAdmissionService(engine, SessionApplicationService(engine), process_instance_id=uuid4())
    try:
        yield engine, actor, context.id, session.id, service
    finally:
        engine.dispose()


def test_first_submission_freezes_session_basis_and_duplicate_returns_same_run(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    submission = uuid4()
    first = service.admit(actor, context_id, session_id, submission, capability_ids=("knowledge.read",))
    replay = service.admit(actor, context_id, session_id, submission, capability_ids=("knowledge.read",))
    assert first.run_id == replay.run_id
    assert first.status == replay.status == "created"
    assert not first.duplicate_submission and replay.duplicate_submission
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, first.run_id)
        assert row.frozen_sources == []
        assert "modes" in row.search_policy and "scopes" in row.search_policy
        assert row.context_snapshot_id is not None


def test_run_deadline_is_configurable_and_persisted_in_database(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    bounded = RunAdmissionService(engine, service.sessions, process_instance_id=uuid4(), deadline_minutes=2)
    admission = bounded.admit(actor, context_id, session_id, uuid4(), capability_ids=('knowledge.read',))
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, admission.run_id)
        deadline = row.deadline_at.replace(tzinfo=UTC) if row.deadline_at.tzinfo is None else row.deadline_at
        database_now = db.scalar(select(func.current_timestamp()))
        database_now = database_now.replace(tzinfo=UTC) if database_now.tzinfo is None else database_now
        assert abs((deadline - database_now).total_seconds() - 120) <= 2
    with pytest.raises(ValueError, match='between 1 and 35'):
        RunAdmissionService(engine, service.sessions, process_instance_id=uuid4(), deadline_minutes=36)


def test_local_runtime_cost_limit_is_frozen(run_admission_db, monkeypatch):
    from decimal import Decimal
    from folio.agent_runtime.runtime_service import RuntimeResourceLimits

    engine, actor, context_id, session_id, service = run_admission_db
    monkeypatch.setenv('FOLIO_RUNTIME_MAX_COST_USD', '0.875')
    limits = RuntimeResourceLimits.from_environment()
    assert limits.max_cost_usd == Decimal('0.875')
    limits = RuntimeResourceLimits(max_cost_micros=875_000)
    assert limits.max_cost_usd == Decimal('0.875')
    bounded = RunAdmissionService(engine, service.sessions, process_instance_id=uuid4(),
                                  deadline_minutes=5, max_cost_micros=limits.max_cost_micros)
    admission = bounded.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, admission.run_id)
        assert row.usage_counters == {'cost_limit_micros': 875_000, 'cost_rates': None}

    with pytest.raises(ValueError, match='cost limit'):
        RuntimeResourceLimits(max_cost_micros=0)


def test_cost_reservations_survive_unknown_receipts_and_reject_overrun(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    bounded = RunAdmissionService(engine, service.sessions, process_instance_id=uuid4(),
                                  max_cost_micros=1000, cost_rates={'input': 1, 'output': 3})
    run = bounded.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    args = (actor, context_id, session_id, run.run_id)
    identity = bounded.reserve_count_request(*args, fence=1, max_requests=5, max_input_tokens=200)
    bounded.settle_count_request(*args, fence=1, identity=identity, actual=20)
    bounded.reserve_count_request(*args, fence=1, max_requests=5, max_input_tokens=200)
    bounded.consume_usage(*args, fence=1, model_requests=1, estimated_input_tokens=100,
                          reserved_output_tokens=100, output_reservation_id='one',
                          max_model_requests=5, max_input_tokens=1000)
    bounded.settle_model_output(*args, fence=1, output_reservation_id='one',
                                reserved_output_tokens=100, actual_output_tokens=10)
    with pytest.raises(RunResourceLimitExceeded, match='cost limit'):
        bounded.consume_usage(*args, fence=1, model_requests=1, estimated_input_tokens=700,
                              max_model_requests=5, max_input_tokens=1000)
    with Session(engine) as db:
        counters = db.get_one(AgentRunRow, run.run_id).usage_counters
        assert counters['cost_reserved_micros'] == 350
        assert counters['count_requests'] == 2
        assert len(counters['count_reservations']) == 1


def test_run_request_and_token_usage_are_cumulative_and_fenced(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    admission = service.admit(actor, context_id, session_id, uuid4(), capability_ids=('knowledge.read',))
    charge = lambda n: service.consume_usage(actor, context_id, session_id, admission.run_id,
        fence=1, model_requests=1, estimated_input_tokens=n, max_model_requests=2, max_input_tokens=100)
    assert charge(40) == {'model_requests': 1, 'tool_calls': 0, 'estimated_input_tokens': 40}
    assert charge(50) == {'model_requests': 2, 'tool_calls': 0, 'estimated_input_tokens': 90}
    with pytest.raises(RunResourceLimitExceeded, match='request limit'):
        charge(1)
    with pytest.raises(RunResourceLimitExceeded, match='token limit'):
        service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, model_requests=0,
            estimated_input_tokens=11, max_model_requests=2, max_input_tokens=100)
    with pytest.raises(RunFenceLost):
        service.consume_usage(actor, context_id, session_id, admission.run_id, fence=2, model_requests=0,
            estimated_input_tokens=1, max_model_requests=2, max_input_tokens=100)
    with pytest.raises(RunResourceLimitExceeded, match='(?i)tool call limit'):
        service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, tool_calls=1,
            max_model_requests=2, max_tool_calls=0, max_input_tokens=100)
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, admission.run_id)
        assert row.fence == 1
        assert row.usage_counters == {
            'model_requests': 2, 'tool_calls': 0, 'estimated_input_tokens': 90,
        }


def test_run_token_budget_reserves_output_and_settles_verified_usage(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    admission = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, admission.run_id)

    service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, model_requests=1,
                          estimated_input_tokens=60, reserved_output_tokens=30,
                          output_reservation_id='request-one',
                          max_model_requests=4, max_tool_calls=8, max_input_tokens=100)
    settled = service.settle_model_output(actor, context_id, session_id, admission.run_id, fence=1,
                                          output_reservation_id='request-one',
                                          reserved_output_tokens=30, actual_output_tokens=20)
    assert service.settle_model_output(actor, context_id, session_id, admission.run_id, fence=1,
                                       output_reservation_id='request-one',
                                       reserved_output_tokens=30, actual_output_tokens=20) == settled
    with pytest.raises(RunResourceLimitExceeded, match='(?i)conflicts'):
        service.settle_model_output(actor, context_id, session_id, admission.run_id, fence=1,
                                    output_reservation_id='request-one',
                                    reserved_output_tokens=30, actual_output_tokens=19)
    assert settled == {
        'model_requests': 1, 'tool_calls': 0, 'estimated_input_tokens': 60,
        'reserved_output_tokens': 0, 'output_tokens': 20,
        'model_output_reservations': {}, 'settled_model_outputs': {'request-one': 20},
    }
    with pytest.raises(RunResourceLimitExceeded, match='(?i)token limit'):
        service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, model_requests=1,
                              estimated_input_tokens=11, reserved_output_tokens=10,
                              output_reservation_id='request-two',
                              max_model_requests=4, max_tool_calls=8, max_input_tokens=100)


def test_unverified_output_keeps_reservation_and_cannot_be_replayed(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    admission = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, admission.run_id)
    service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, model_requests=1,
                          estimated_input_tokens=40, reserved_output_tokens=60,
                          output_reservation_id='request-one',
                          max_model_requests=4, max_tool_calls=8, max_input_tokens=100)
    with pytest.raises(RunFenceLost):
        service.settle_model_output(actor, context_id, session_id, admission.run_id, fence=2,
                                    output_reservation_id='request-one', reserved_output_tokens=60,
                                    actual_output_tokens=20)
    with pytest.raises(RunResourceLimitExceeded, match='(?i)token limit'):
        service.consume_usage(actor, context_id, session_id, admission.run_id, fence=1, model_requests=1,
                              estimated_input_tokens=1, reserved_output_tokens=1,
                              output_reservation_id='request-two',
                              max_model_requests=4, max_tool_calls=8, max_input_tokens=100)


def test_configuration_edits_do_not_change_an_admitted_run(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("knowledge.read",))
    service.sessions.set_mode(actor, context_id, session_id, expected_config_version=1, mode_id="editing")
    service.sessions.put_search_override(actor, context_id, session_id, expected_override_version=1,
                                         mode_id="research", scope_mode="disabled",
                                         keyword_enabled=False, semantic_enabled=False)
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, admitted.run_id)
        assert row.selected_mode_id == "research"
        assert row.search_policy["modes"]["research"]["scope_mode"] == "workspace"
        assert row.search_policy["modes"]["research"]["keyword_enabled"] is True
        assert row.session_config_version == 1


def test_run_admission_uses_published_goal_and_instructions_not_live_context(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    contexts = ContextApplicationService(engine)
    current = contexts.get_context(actor.owner_id, actor.workspace_id, context_id)
    contexts.update_context(
        actor.owner_id, actor.workspace_id, context_id, current.config_version,
        ContextConfig(name=current.name, goal="edited but unpublished goal",
                      instructions="edited but unpublished instructions",
                      focus=current.focus, policies=current.policies),
    )

    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())

    assert admitted.context_goal == current.goal
    assert admitted.context_instructions == current.instructions
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, admitted.run_id)
        assert row.context_config_version == current.config_version


def test_caller_owned_successful_turn_flush_rolls_back_with_its_transaction(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    candidate = _commit_candidate(session_id)
    with pytest.raises(RuntimeError, match="injected"):
        with service.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                   session_id=session_id, write=True) as db:
            service.sessions.commit_successful_turn_in_uow(db, actor, session_id, candidate)
            raise RuntimeError("injected transaction failure")
    with Session(engine) as db:
        assert db.scalar(select(SessionTurnRow.id).where(SessionTurnRow.session_id == session_id)) is None
    assert service.sessions.get(actor, context_id, session_id).history_version == 0


def test_run_and_successful_turn_commit_atomically_and_replay_once(run_admission_db, monkeypatch):
    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    basis, _ = service.sessions.prepare_run_basis(actor, context_id, session_id, capability_ids=())
    candidate = _commit_candidate(session_id, run_id=run.run_id).model_copy(update={"basis": basis})
    start_run(service, actor, context_id, session_id, run.run_id)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    original = service.sessions.commit_successful_turn_in_uow

    def fail_after_flush(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected after Turn flush")

    monkeypatch.setattr(service.sessions, "commit_successful_turn_in_uow", fail_after_flush)
    with pytest.raises(RuntimeError, match="injected"):
        service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
                                      commit=candidate, ledger=SourceLedger())
    with Session(engine) as db:
        assert db.get_one(AgentRunRow, run.run_id).status == "committing"
        assert db.scalar(select(SessionTurnRow.id).where(SessionTurnRow.session_id == session_id)) is None
    monkeypatch.setattr(service.sessions, "commit_successful_turn_in_uow", original)
    first = service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
                                          commit=candidate, ledger=SourceLedger())
    replay = service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
                                           commit=candidate, ledger=SourceLedger())
    assert first.turn_id == replay.turn_id and replay.idempotent_replay
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, run.run_id)
        assert row.status == "succeeded" and row.committed_turn_id == first.turn_id
        assert len(db.scalars(select(SessionTurnRow.id).where(SessionTurnRow.session_id == session_id)).all()) == 1


def test_curator_coverage_commits_with_turn_and_never_rewrites_on_replay(run_admission_db, monkeypatch):
    from folio.agent_runtime.curator_coverage import CuratorRunCoverage
    engine, actor, context_id, session_id, service = run_admission_db
    current = service.sessions.get(actor, context_id, session_id)
    service.sessions.set_mode(actor, context_id, session_id, expected_config_version=current.config_version,
                              mode_id='curator')
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    basis, _ = service.sessions.prepare_run_basis(actor, context_id, session_id, capability_ids=())
    candidate = _commit_candidate(session_id, run_id=run.run_id).model_copy(update={'basis': basis})
    start_run(service, actor, context_id, session_id, run.run_id)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    original = service.sessions.commit_successful_turn_in_uow
    coverage = CuratorRunCoverage(SourceLedger()).counters()
    def fail_after_flush(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('injected')
    monkeypatch.setattr(service.sessions, 'commit_successful_turn_in_uow', fail_after_flush)
    with pytest.raises(RuntimeError):
        service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
            commit=candidate, ledger=SourceLedger(), curator_coverage=coverage)
    with Session(engine) as db:
        assert not db.get_one(AgentRunRow, run.run_id).usage_counters
        assert db.scalar(select(SessionTurnRow.id).where(SessionTurnRow.session_id == session_id)) is None
    monkeypatch.setattr(service.sessions, 'commit_successful_turn_in_uow', original)
    service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
        commit=candidate, ledger=SourceLedger(), curator_coverage=coverage)
    altered = {**coverage, 'curator_full_pages': 99}
    service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
        commit=candidate, ledger=SourceLedger(), curator_coverage=altered)
    with Session(engine) as db:
        assert db.get_one(AgentRunRow, run.run_id).usage_counters == coverage


def test_run_commit_uses_selector_origins_frozen_before_configuration_change(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="资料"))
    selector_id = uuid4()
    service.sessions.put_focus_selector(
        actor, context_id, session_id,
        SessionSelector(selector_id=selector_id, purpose="focus_include", node_id=page.id,
                        kind="page", injection_mode="full"), expected_override_version=1,
    )
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    basis, _ = service.sessions.prepare_run_basis(actor, context_id, session_id, capability_ids=())
    candidate = _commit_candidate(session_id, run_id=run.run_id).model_copy(update={"basis": basis})
    service.sessions.delete_focus_selector(actor, context_id, session_id, selector_id, expected_override_version=2)
    start_run(service, actor, context_id, session_id, run.run_id)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    ledger = SourceLedger()
    frozen = basis.effective_sources[0]
    ledger.register_formal(origin="focus", page_id=page.id, revision_id=frozen.revision_id, granularity="page")
    result = service.commit_successful_run(actor, context_id, session_id, run.run_id, fence=1,
                                           commit=candidate, ledger=ledger)
    assert result.turn_id is not None


def test_concurrent_same_submission_is_idempotent(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    submission = uuid4()
    gate = Barrier(2)

    def submit(_):
        gate.wait(timeout=5)
        return service.admit(actor, context_id, session_id, submission, capability_ids=())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert results[0].run_id == results[1].run_id


def test_proposal_rejects_a_formal_source_added_after_candidate_creation(run_admission_db):
    from folio.proposal_domain import ProposalCandidate, ProposalSource

    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    first = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='target'))
    second = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='later'))
    contexts = ContextApplicationService(engine)
    preview = contexts.preview_refresh(actor.owner_id, actor.workspace_id, context_id)
    contexts.refresh(actor.owner_id, actor.workspace_id, context_id,
                     preview.expected_config_version, preview.fingerprint)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    basis, _ = service.sessions.prepare_run_basis(actor, context_id, session_id, capability_ids=())
    sources = {source.page_id: source.revision_id for source in basis.effective_sources}
    proposal = ProposalCandidate(target_page_id=first.id, base_revision_id=sources[first.id],
        blocks=tuple(make_blocks('draft')), retention_class='source_bound',
        required_sources=(ProposalSource(page_id=first.id, revision_id=sources[first.id]),))
    candidate = _commit_candidate(session_id, run_id=run.run_id).model_copy(
        update={'basis': basis, 'proposals': (proposal,)})
    ledger = SourceLedger()
    ledger.register_formal(origin='tool', page_id=first.id, revision_id=sources[first.id], granularity='page')
    ledger.register_formal(origin='tool', page_id=second.id, revision_id=sources[second.id], granularity='page')
    start_run(service, actor, context_id, session_id, run.run_id)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    with pytest.raises(RunAdmissionConflict, match='Proposal provenance'):
        service.commit_successful_run(actor, context_id, session_id, run.run_id,
                                      fence=1, commit=candidate, ledger=ledger)
    with Session(engine) as db:
        assert db.get_one(AgentRunRow, run.run_id).status == 'committing'
        assert db.scalar(select(SessionTurnRow.id).where(SessionTurnRow.session_id == session_id)) is None


def test_distinct_concurrent_submissions_cannot_create_two_active_runs(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    gate = Barrier(2)

    def submit(_):
        gate.wait(timeout=5)
        try:
            return service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
        except Exception as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert sum(not isinstance(result, Exception) for result in results) == 1
    assert sum(isinstance(result, RunAdmissionConflict) for result in results) == 1


def test_forged_owner_or_context_cannot_admit(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    with pytest.raises(SessionNotFound):
        service.admit(actor.model_copy(update={"owner_id": uuid4()}), context_id, session_id,
                      uuid4(), capability_ids=())
    with pytest.raises(SessionNotFound):
        service.admit(actor, uuid4(), session_id, uuid4(), capability_ids=())


def test_heartbeat_requires_live_fence_and_never_revives_an_expired_lease(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    assert service.heartbeat(actor, context_id, session_id, admitted.run_id, fence=1)
    assert not service.heartbeat(actor, context_id, session_id, admitted.run_id, fence=2)
    with Session(engine) as db, db.begin():
        db.execute(update(AgentRunRow).where(AgentRunRow.id == admitted.run_id).values(
            lease_expires_at=datetime.now(UTC) - timedelta(seconds=30),
        ))
    assert not service.heartbeat(actor, context_id, session_id, admitted.run_id, fence=1)
    with service.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                               session_id=session_id, write=True) as db:
        with pytest.raises(RunFenceLost):
            service.require_fence_in_uow(db, admitted.run_id, fence=1, session_id=session_id)
    assert service.mark_orphaned(actor, context_id, session_id, admitted.run_id)
    assert service.status(actor, context_id, session_id, admitted.run_id).status == "failed"


def test_cancel_request_and_status_are_owner_scoped_and_committing_cannot_cancel(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    assert service.request_cancel(actor, context_id, session_id, admitted.run_id)
    assert service.status(actor, context_id, session_id, admitted.run_id).cancel_requested
    with Session(engine) as db, db.begin():
        db.execute(update(AgentRunRow).where(AgentRunRow.id == admitted.run_id).values(
            status="committing", cancel_requested_at=None,
        ))
    assert not service.request_cancel(actor, context_id, session_id, admitted.run_id)
    assert not service.mark_orphaned(actor, context_id, session_id, admitted.run_id)
    with pytest.raises(SessionNotFound):
        service.status(actor.model_copy(update={"owner_id": uuid4()}), context_id, session_id, admitted.run_id)


def test_other_process_cannot_renew_or_use_fence_and_deadline_is_enforced(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    other = RunAdmissionService(engine, SessionApplicationService(engine), process_instance_id=uuid4())
    assert not other.heartbeat(actor, context_id, session_id, admitted.run_id, fence=1)
    with service.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                               session_id=session_id, write=True) as db:
        with pytest.raises(RunFenceLost):
            other.require_fence_in_uow(db, admitted.run_id, fence=1, session_id=session_id)
    assert not other.mark_orphaned(actor, context_id, session_id, admitted.run_id)
    with Session(engine) as db, db.begin():
        past = datetime.now(UTC) - timedelta(seconds=30)
        db.execute(update(AgentRunRow).where(AgentRunRow.id == admitted.run_id).values(
            created_at=past - timedelta(minutes=1), deadline_at=past,
        ))
    assert not service.heartbeat(actor, context_id, session_id, admitted.run_id, fence=1)
    assert service.mark_timed_out(actor, context_id, session_id, admitted.run_id)
    assert service.status(actor, context_id, session_id, admitted.run_id).terminal_code == "timed_out"


def test_database_ownership_rejects_other_process(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    if engine.dialect.name != "postgresql":
        pytest.skip("real process race is verified on PostgreSQL")
    admitted = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    args = (engine.url.render_as_string(hide_password=False), actor.model_dump_json(), str(context_id),
            str(session_id), str(admitted.run_id))
    with ProcessPoolExecutor(max_workers=2) as pool:
        valid = pool.submit(heartbeat_in_process, *args, str(service.process_instance_id))
        stale = pool.submit(heartbeat_in_process, *args, str(uuid4()))
        assert valid.result(timeout=30)
        assert not stale.result(timeout=30)


def test_session_delete_rejects_active_run_and_preserves_session(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    with pytest.raises(SessionConflict):
        service.sessions.delete(actor, context_id, session_id)
    assert service.sessions.get(actor, context_id, session_id).id == session_id


def test_session_delete_and_run_admission_are_serialized(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    gate = Barrier(2)

    def admit():
        gate.wait(timeout=5)
        try:
            return service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
        except SessionNotFound:
            return None

    def delete():
        gate.wait(timeout=5)
        try:
            service.sessions.delete(actor, context_id, session_id)
            return True
        except SessionConflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(admit)
        second = pool.submit(delete)
        admitted, deleted = first.result(timeout=20), second.result(timeout=20)
    assert (admitted is None) == deleted
    with Session(engine) as db:
        runs = db.scalars(select(AgentRunRow).where(AgentRunRow.session_id == session_id)).all()
        assert len(runs) == (0 if deleted else 1)


def test_fenced_state_transitions_reject_late_cancel_and_keep_terminal_state(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.PREPARING)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.RUNNING)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    assert not service.request_cancel(actor, context_id, session_id, run.run_id)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.FAILED,
                       terminal_code=RunTerminalCode.COMMIT_FAILED)
    with pytest.raises(RunFenceLost):
        service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.RUNNING)


def test_cancel_wins_before_committing_and_preserves_its_reason(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.PREPARING)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.RUNNING)
    assert service.request_cancel(actor, context_id, session_id, run.run_id)
    with pytest.raises(RunAdmissionConflict):
        service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.COMMITTING)
    service.transition(actor, context_id, session_id, run.run_id, fence=1, target=RunState.CANCELLED,
                       terminal_code=RunTerminalCode.USER_CANCELLED)
    assert service.status(actor, context_id, session_id, run.run_id).status == "cancelled"


def test_expired_committing_run_checks_durable_turn_before_terminal_failure(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    turn_id = uuid4()
    with Session(engine) as db, db.begin():
        row = db.get_one(AgentRunRow, run.run_id)
        row.status = "committing"
        row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=30)
        db.add(SessionTurnRow(
            id=turn_id, session_id=session_id, run_id=run.run_id, turn_sequence=1,
            history_version=0, commit_digest="b" * 64,
            context_snapshot_id=row.context_snapshot_id,
            context_snapshot_fingerprint=row.context_snapshot_fingerprint,
            context_config_version=row.context_config_version,
            session_config_version=row.session_config_version,
            session_override_version=row.session_override_version,
            mode_id="research", capability_ids=[], search_policy={},
        ))
    status = service.status(actor, context_id, session_id, run.run_id)
    assert status.status == "succeeded"
    with Session(engine) as db:
        row = db.get_one(AgentRunRow, run.run_id)
        assert row.committed_turn_id == turn_id
    assert not service.reconcile_expired_commit(actor, context_id, session_id, run.run_id)


def test_expired_committing_run_without_turn_is_failed_safely(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    with Session(engine) as db, db.begin():
        db.execute(update(AgentRunRow).where(AgentRunRow.id == run.run_id).values(
            status="committing", lease_expires_at=datetime.now(UTC) - timedelta(seconds=30),
        ))
    result = service.status(actor, context_id, session_id, run.run_id)
    assert result.status == "failed" and result.terminal_code == "orphaned"


def test_authorized_status_reaps_expired_active_run_and_unblocks_session(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    with Session(engine) as db, db.begin():
        db.execute(update(AgentRunRow).where(AgentRunRow.id == run.run_id).values(
            lease_expires_at=datetime.now(UTC) - timedelta(seconds=30),
        ))
    result = service.status(actor, context_id, session_id, run.run_id)
    assert result.status == "failed" and result.terminal_code == "orphaned"
    retry = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    assert not retry.duplicate_submission and retry.status == "created"
