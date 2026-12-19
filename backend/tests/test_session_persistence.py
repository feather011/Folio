from uuid import uuid4
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic import command
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from folio.context_models import ContextRow
from folio.knowledge import build_engine
from folio.session_models import (
    RunInputSnapshotRow, SessionFrozenPageRow, SessionMessageRow, SessionModelHistoryRow, SessionRow,
    SessionSearchOverrideRow, SessionSourceSelectorRow, SessionTurnRow,
)
from folio.evidence_domain import CitationCandidate, EvidenceCandidate, EvidenceSpan
from folio.curator_domain import CuratorSourceRef
from folio.curation_domain import CurationActionCandidate, CurationPlanCandidate
from folio.curation_models import CurationActionRow, CurationPlanRow
from folio.evidence_models import CitationEvidenceRow, CitationRow, EvidenceRecordRow
from folio.retrieval_store import text_hash
from folio.session_domain import (
    FrozenSource, PersistedBusinessMessage, PersistedHistoryBundle, SessionRunBasis, SuccessfulTurnCommit,
)
from folio.proposal_domain import ProposalCandidate, ProposalConflict, ProposalSource, ProposalUnavailable
from folio.proposal_models import ProposalRow
from folio.proposal_service import ProposalApplicationService
from folio.session_service import SessionApplicationService, SessionCommitConflict, SessionNotFound
from folio.agent_runtime.contracts import ActorIdentity
from folio.workspaces import WorkspaceRow
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow, WorkspaceNodeRow
from tests.db import migrate


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_session_schema_upgrade_constraints_and_delete_scope(database):
    config = migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    session_id, selector_id, page_id, revision_id = uuid4(), uuid4(), uuid4(), uuid4()
    turn_id, message_id, run_id = uuid4(), uuid4(), uuid4()
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(
                id=context_id, workspace_id=workspace_id, name="ctx", goal="", instructions="",
                config_version=1,
            ))
        with Session(engine) as db, db.begin():
            db.add(SessionRow(
                id=session_id, owner_id=owner_id, workspace_id=workspace_id, context_id=context_id,
                title="Session", title_source="manual", mode_id="research",
                config_version=1, override_version=1, history_version=0,
                next_turn_sequence=2, next_message_sequence=3,
            ))
            db.flush()
            db.add(SessionSourceSelectorRow(
                id=selector_id, session_id=session_id, purpose="focus_include",
                node_id=page_id, kind="page", injection_mode="full", selector_version=1,
            ))
            db.flush()
            db.add(SessionFrozenPageRow(
                session_id=session_id, selector_id=selector_id, page_id=page_id,
                revision_id=revision_id, revision_number=1, title_snapshot="deleted later",
            ))
            db.add(SessionSearchOverrideRow(
                session_id=session_id, mode_id="research", scope_mode="custom",
                keyword_enabled=True, semantic_enabled=False, policy_version=1,
            ))
            db.add(SessionTurnRow(
                id=turn_id, session_id=session_id, run_id=run_id, turn_sequence=1, history_version=0,
                commit_digest="a" * 64, context_snapshot_id=uuid4(),
                context_snapshot_fingerprint="b" * 64, context_config_version=1,
                session_config_version=1, session_override_version=1, mode_id="research",
                capability_ids=["read_page"], search_policy={"keyword": True},
            ))
            db.flush()
            db.add(SessionMessageRow(
                id=message_id, session_id=session_id, turn_id=turn_id, message_sequence=1,
                role="assistant", content=None, retention_state="omitted",
                retention_class="transient", replay_eligible=False,
            ))
            db.add(SessionModelHistoryRow(
                session_id=session_id, turn_id=turn_id, retention_state="omitted",
                serializer_version=1, framework_version="2.77.0", message_count=0,
                payload_digest=None, payload=None, omission_reason="policy", replay_eligible=False,
            ))

        # Context permanent deletion is blocked while the Session is bound.
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            db.delete(db.get_one(ContextRow, context_id))

        # Revision and Page IDs in Session history are opaque; no Knowledge row is required.
        with Session(engine) as db:
            frozen = db.get(SessionFrozenPageRow, (session_id, selector_id, page_id))
            assert frozen.revision_id == revision_id

        # Deleting the Session cascades only its own rows and preserves the Context.
        with Session(engine) as db, db.begin():
            db.delete(db.get_one(SessionRow, session_id))
        with Session(engine) as db:
            assert db.get(ContextRow, context_id) is not None
            assert db.get(SessionTurnRow, turn_id) is None
            assert db.get(SessionMessageRow, message_id) is None

        inspector = inspect(engine)
        assert "sessions" in inspector.get_table_names()
        command.downgrade(config, "0009")
        assert "sessions" not in inspect(engine).get_table_names()
        with Session(engine) as db:
            assert db.get(ContextRow, context_id) is not None
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_cross_context_workspace_reference_is_rejected_by_database(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_a, workspace_b, context_b, owner_b = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    try:
        with Session(engine) as db, db.begin():
            db.add_all([
                WorkspaceRow(id=workspace_a, owner_id=owner_id, name="a", is_default=True),
                WorkspaceRow(id=workspace_b, owner_id=owner_b, name="b", is_default=False),
            ])
            db.flush()
            db.add(ContextRow(id=context_b, workspace_id=workspace_b, name="ctx", goal="", instructions="",
                              config_version=1))
            db.flush()
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            db.add(SessionRow(
                id=uuid4(), owner_id=owner_id, workspace_id=workspace_a, context_id=context_b,
                title=None, title_source="untitled", mode_id="research",
                config_version=1, override_version=1, history_version=0,
                next_turn_sequence=1, next_message_sequence=1,
            ))
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            db.add(SessionRow(
                id=uuid4(), owner_id=owner_id, workspace_id=workspace_b, context_id=context_b,
                title=None, title_source="untitled", mode_id="research",
                config_version=1, override_version=1, history_version=0,
                next_turn_sequence=1, next_message_sequence=1,
            ))
    finally:
        engine.dispose()


def _commit_candidate(session_id, *, run_id=None, expected=0, user_text="What did I save?"):
    return SuccessfulTurnCommit(
        run_id=run_id or uuid4(), expected_history_version=expected,
        basis=SessionRunBasis(
            context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
            context_config_version=1, session_config_version=1, session_override_version=1,
            mode="research", capability_ids=("read_page",), search_policy={"research": {
                "scope_mode": "workspace", "keyword_enabled": True, "semantic_enabled": True,
            }},
        ),
        user_message=PersistedBusinessMessage(
            role="user", content=user_text, retention_state="retained", retention_class="safe",
        ),
        assistant_message=PersistedBusinessMessage(
            role="assistant", content=None, retention_state="omitted", retention_class="unknown",
        ),
        model_history=PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="policy",
        ),
    )


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_successful_turn_commit_is_atomic_and_idempotency_precedes_history_cas(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
        session = service.create(actor, context_id)
        candidate = _commit_candidate(session.id)
        first = service.commit_successful_turn(actor, context_id, session.id, candidate)
        replay = service.commit_successful_turn(actor, context_id, session.id, candidate)
        assert first.idempotent_replay is False
        assert replay.idempotent_replay is True
        assert replay.turn_id == first.turn_id
        assert replay.history_version == 1
        with Session(engine) as db:
            row = db.get(SessionRow, session.id)
            assert row.history_version == 1
            assert row.next_turn_sequence == 2
            assert row.next_message_sequence == 3
            assert row.title == "What did I save?"
            assert row.title_source == "automatic"
            assert db.query(SessionTurnRow).filter_by(session_id=session.id).count() == 1
            assert db.query(SessionMessageRow).filter_by(session_id=session.id).count() == 2
            assert db.query(SessionModelHistoryRow).filter_by(session_id=session.id).count() == 1
        with pytest.raises(SessionCommitConflict):
            service.commit_successful_turn(actor, context_id, session.id,
                                           _commit_candidate(session.id, run_id=candidate.run_id,
                                                             user_text="different durable message"))
        with pytest.raises(SessionCommitConflict):
            service.commit_successful_turn(actor, context_id, session.id,
                                           _commit_candidate(session.id, expected=0))
        with pytest.raises(SessionNotFound):
            service.commit_successful_turn(ActorIdentity(owner_id=uuid4(), workspace_id=workspace_id),
                                           context_id, session.id, candidate)
        expected_model_state = "omitted"
        if engine.dialect.name == "sqlite":
            broken = "not-json"
            with engine.begin() as connection:
                connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
                connection.execute(SessionModelHistoryRow.__table__.update().where(
                    SessionModelHistoryRow.turn_id == first.turn_id,
                ).values(retention_state="complete", message_count=1, omission_reason=None,
                         payload=broken, payload_digest=sha256(broken.encode()).hexdigest()))
            expected_model_state = "corrupt"
        transcript = service.history(actor, context_id, session.id)
        assert [message.role for message in transcript.messages] == ["user", "assistant"]
        assert transcript.model_history_states == ((first.turn_id, expected_model_state),)
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_curator_plan_shares_successful_turn_transaction_and_replay_identity(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id = uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
        session = service.create(actor, None)
        tree = KnowledgeTreeService(engine)
        page = tree.create_node(owner_id, workspace_id, NodeCreate(kind="page", title="Curator source"))
        with Session(engine) as db:
            revision = db.scalar(select(PageRevisionRow).where(PageRevisionRow.page_id == page.id))
            revision_id, revision_number = revision.revision_id, revision.revision
        frozen = FrozenSource(page_id=page.id, revision_id=revision_id, revision_number=revision_number,
                              title_snapshot=page.title, origin="workspace")
        source = CuratorSourceRef(page_id=page.id, revision_id=revision_id,
                                  revision_number=revision_number)
        action = CurationActionCandidate(action_id=uuid4(), action_type="set_tag", target_id=page.id,
            operation={"tag_name": "reviewed", "present": True},
            target_basis={"kind": "page", "title": page.title, "parent_id": None,
                          "current_revision": revision_number, "tag_id": None, "assigned": False},
            sources=(source,))
        plan = CurationPlanCandidate(plan_id=uuid4(), summary="Organize a source page",
                                    scope_basis=(source,), actions=(action,))
        basis = SessionRunBasis(context_snapshot_id=uuid4(), context_snapshot_fingerprint="c" * 64,
            context_config_version=1, session_config_version=1, session_override_version=1,
            mode="curator", capability_ids=("stage_curation_plan",), search_policy={"curator": {
                "scope_mode": "workspace", "keyword_enabled": True, "semantic_enabled": True,
            }}, effective_sources=(frozen,))
        with Session(engine) as db, db.begin():
            db.add(RunInputSnapshotRow(
                id=basis.context_snapshot_id, owner_id=owner_id, workspace_id=workspace_id,
                session_id=session.id, schema_version=2, basis={"mode_id": "curator"},
                fingerprint=basis.context_snapshot_fingerprint,
            ))
        commit = SuccessfulTurnCommit.model_validate({
            **_commit_candidate(session.id).model_dump(mode="python"),
            "basis": basis,
            "curation_plan": plan,
        })

        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_history_after_curator_plan BEFORE INSERT ON session_model_histories "
                    "BEGIN SELECT RAISE(ABORT, 'injected post-curation failure'); END"
                )
            else:
                connection.exec_driver_sql(
                    "CREATE FUNCTION fail_history_after_curator_plan() RETURNS trigger LANGUAGE plpgsql AS "
                    "$$ BEGIN RAISE EXCEPTION 'injected post-curation failure'; END; $$"
                )
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_history_after_curator_plan BEFORE INSERT ON session_model_histories "
                    "FOR EACH ROW EXECUTE FUNCTION fail_history_after_curator_plan()"
                )
        with pytest.raises(Exception, match="injected post-curation failure"):
            service.commit_successful_turn(actor, None, session.id, commit)
        with Session(engine) as db:
            current = db.get(SessionRow, session.id)
            assert current.history_version == 0
            assert db.scalar(select(CurationPlanRow.id).where(CurationPlanRow.session_id == session.id)) is None
            assert db.scalar(select(CurationActionRow.id)) is None

        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER fail_history_after_curator_plan ON session_model_histories"
                                       if engine.dialect.name == "postgresql"
                                       else "DROP TRIGGER fail_history_after_curator_plan")
            if engine.dialect.name == "postgresql":
                connection.exec_driver_sql("DROP FUNCTION fail_history_after_curator_plan()")
        first = service.commit_successful_turn(actor, None, session.id, commit)
        replay = service.commit_successful_turn(actor, None, session.id, commit)
        assert first.curation_plan_id == replay.curation_plan_id == plan.plan_id
        assert first.idempotent_replay is False and replay.idempotent_replay is True
        with Session(engine) as db:
            assert db.scalar(select(CurationPlanRow.id).where(CurationPlanRow.session_id == session.id)) == plan.plan_id
            assert db.scalar(select(CurationActionRow.id).where(CurationActionRow.plan_id == plan.plan_id)) == action.action_id
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_successful_turn_persists_evidence_atomically_and_replay_returns_original_ids(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            page_id, revision_id = uuid4(), uuid4()
            blocks = [{"id": "source-block", "type": "paragraph", "content": [
                {"type": "text", "text": "stable evidence text"},
            ]}]
            db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace_id, parent_id=None,
                                    kind="page", title="Source", current_revision=1))
            db.flush()
            db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=blocks))
        session = service.create(actor, context_id)
        basis = _commit_candidate(session.id).basis.model_copy(update={
            "effective_sources": (FrozenSource(
                page_id=page_id, revision_id=revision_id, revision_number=1,
                title_snapshot="Source", origin="context",
            ),),
        })
        evidence = EvidenceCandidate(
            page_id=page_id, revision_id=revision_id, granularity="fragment", retention_basis="cited",
            spans=(EvidenceSpan(
                block_id="source-block", block_path=(0,), text_path=("content", 0, "text"),
                start_cp=0, end_cp=20, fragment_hash=text_hash("stable evidence text"),
            ),),
        )
        proposal = ProposalCandidate(
            target_page_id=page_id, base_revision_id=revision_id,
            blocks=({"id": "candidate-block", "type": "paragraph", "props": {},
                     "content": [{"type": "text", "text": "approved candidate"}], "children": []},),
            rationale="Grounded in the captured source.", retention_class="source_bound",
            required_sources=(ProposalSource(page_id=page_id, revision_id=revision_id),),
        )
        initial = _commit_candidate(session.id, user_text="Question")
        candidate = SuccessfulTurnCommit(
            **{**initial.model_dump(), "basis": basis, "assistant_message": PersistedBusinessMessage(
                   role="assistant", content="Answer with citation.", retention_state="retained", retention_class="safe",
               ), "evidence": (evidence,), "proposals": (proposal,),
               "citations": (CitationCandidate(message_index=1, anchor_key="anchor-generated-a",
                                                evidence_indexes=(0,)),)},
        )
        first = service.commit_successful_turn(actor, context_id, session.id, candidate)
        retry = candidate.model_copy(update={"citations": (
            CitationCandidate(message_index=1, anchor_key="anchor-generated-b", evidence_indexes=(0,)),
        )})
        replay = service.commit_successful_turn(actor, context_id, session.id, retry)
        assert first.idempotent_replay is False
        assert replay.idempotent_replay is True
        assert replay.turn_id == first.turn_id
        assert replay.evidence_ids == first.evidence_ids and len(first.evidence_ids) == 1
        assert replay.citations == first.citations and first.citations[0].anchor_key == "anchor-generated-a"
        assert len(first.proposal_ids) == 1 and replay.proposal_ids == first.proposal_ids
        with Session(engine) as db:
            assert db.query(EvidenceRecordRow).filter_by(session_id=session.id, turn_id=first.turn_id).count() == 1
            assert db.query(CitationRow).filter_by(session_id=session.id, turn_id=first.turn_id).count() == 1
            assert db.query(CitationEvidenceRow).filter_by(session_id=session.id, turn_id=first.turn_id).count() == 1
            proposal_row = db.get(ProposalRow, first.proposal_ids[0])
            assert proposal_row.status == "pending" and proposal_row.candidate_blocks[0]["content"][0]["text"] == "approved candidate"
        review = ProposalApplicationService(engine)
        preview = review.read(actor, context_id, session.id, first.proposal_ids[0])
        assert preview.candidate_blocks[0]["content"][0]["text"] == "approved candidate"
        accepted = review.accept(actor, context_id, session.id, first.proposal_ids[0], expected_status_version=1)
        accepted_again = review.accept(actor, context_id, session.id, first.proposal_ids[0], expected_status_version=1)
        assert accepted.status == "accepted" and accepted_again.accepted_revision_id == accepted.accepted_revision_id
        with Session(engine) as db:
            proposal_row = db.get(ProposalRow, first.proposal_ids[0])
            page = db.get(WorkspaceNodeRow, page_id)
            assert proposal_row.candidate_blocks is None and proposal_row.content_cleared_at is not None
            assert page.current_revision == 2 and proposal_row.accepted_revision_id is not None
        with pytest.raises(ProposalConflict):
            review.reject(actor, context_id, session.id, first.proposal_ids[0], expected_status_version=1)
        replay_after_clear = service.commit_successful_turn(actor, context_id, session.id, candidate)
        assert replay_after_clear.idempotent_replay is True
        assert replay_after_clear.proposal_ids == first.proposal_ids
        with Session(engine) as db:
            proposal_row = db.get(ProposalRow, first.proposal_ids[0])
            assert proposal_row.candidate_blocks is None and proposal_row.content_digest is None
            assert db.get(WorkspaceNodeRow, page_id).current_revision == 2
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_proposal_write_failure_rolls_back_entire_successful_turn(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            page_id, revision_id = uuid4(), uuid4()
            blocks = [{"id": "source-block", "type": "paragraph", "content": [
                {"type": "text", "text": "stable evidence text"},
            ]}]
            db.flush()
            db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace_id, parent_id=None,
                                    kind="page", title="Source", current_revision=1))
            db.flush()
            db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=blocks))
        session = service.create(actor, context_id)
        basis = _commit_candidate(session.id).basis.model_copy(update={
            "effective_sources": (FrozenSource(
                page_id=page_id, revision_id=revision_id, revision_number=1,
                title_snapshot="Source", origin="context",
            ),),
        })
        from folio.retrieval_store import text_hash
        evidence = EvidenceCandidate(
            page_id=page_id, revision_id=revision_id, granularity="fragment", retention_basis="cited",
            spans=(EvidenceSpan(
                block_id="source-block", block_path=(0,), text_path=("content", 0, "text"),
                start_cp=0, end_cp=20, fragment_hash=text_hash("stable evidence text"),
            ),),
        )
        proposal = ProposalCandidate(
            target_page_id=page_id, base_revision_id=revision_id,
            blocks=({"id": "candidate-block", "type": "paragraph", "props": {},
                     "content": [{"type": "text", "text": "approved candidate"}], "children": []},),
            rationale="Grounded in the captured source.", retention_class="source_bound",
            required_sources=(ProposalSource(page_id=page_id, revision_id=revision_id),),
        )
        initial = _commit_candidate(session.id, user_text="Question")
        candidate = SuccessfulTurnCommit(
            **{**initial.model_dump(), "basis": basis,
               "assistant_message": PersistedBusinessMessage(
                   role="assistant", content="Answer with citation.", retention_state="retained", retention_class="safe",
               ), "evidence": (evidence,), "proposals": (proposal,),
               "citations": (CitationCandidate(message_index=1, anchor_key="rollback-anchor",
                                                evidence_indexes=(0,)),)},
        )
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_proposal_insert BEFORE INSERT ON proposals "
                    "BEGIN SELECT RAISE(ABORT, 'injected proposal failure'); END"
                )
            else:
                connection.exec_driver_sql(
                    "CREATE FUNCTION fail_proposal_insert() RETURNS trigger LANGUAGE plpgsql AS "
                    "$$ BEGIN RAISE EXCEPTION 'injected proposal failure'; END; $$"
                )
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_proposal_insert BEFORE INSERT ON proposals "
                    "FOR EACH ROW EXECUTE FUNCTION fail_proposal_insert()"
                )
        with pytest.raises(Exception, match="injected proposal failure"):
            service.commit_successful_turn(actor, context_id, session.id, candidate)
        with Session(engine) as db:
            current = db.get(SessionRow, session.id)
            assert current.history_version == 0
            assert current.next_turn_sequence == 1 and current.next_message_sequence == 1
            assert current.title is None
            assert db.query(SessionTurnRow).filter_by(session_id=session.id).count() == 0
            assert db.query(SessionMessageRow).filter_by(session_id=session.id).count() == 0
            assert db.query(EvidenceRecordRow).filter_by(session_id=session.id).count() == 0
            assert db.query(CitationRow).filter_by(session_id=session.id).count() == 0
            assert db.query(ProposalRow).filter_by(session_id=session.id).count() == 0
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_successful_turn_failure_rolls_back_messages_sequences_activity_and_title(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(id=context_id, workspace_id=workspace_id, name="ctx", goal="", instructions="",
                              config_version=1))
        session = service.create(actor, context_id)
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_model_history BEFORE INSERT ON session_model_histories "
                    "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
                )
            else:
                connection.exec_driver_sql(
                    "CREATE FUNCTION fail_model_history() RETURNS trigger LANGUAGE plpgsql AS "
                    "$$ BEGIN RAISE EXCEPTION 'injected failure'; END; $$"
                )
                connection.exec_driver_sql(
                    "CREATE TRIGGER fail_model_history BEFORE INSERT ON session_model_histories "
                    "FOR EACH ROW EXECUTE FUNCTION fail_model_history()"
                )
        with pytest.raises(Exception, match="injected failure"):
            service.commit_successful_turn(actor, context_id, session.id, _commit_candidate(session.id))
        with Session(engine) as db:
            current = db.get(SessionRow, session.id)
            assert current.history_version == 0
            assert current.next_turn_sequence == 1
            assert current.next_message_sequence == 1
            assert current.title is None
            assert db.query(SessionTurnRow).filter_by(session_id=session.id).count() == 0
            assert db.query(SessionMessageRow).filter_by(session_id=session.id).count() == 0
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_competing_successful_turn_commits_serialize_per_session(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(id=context_id, workspace_id=workspace_id, name="ctx", goal="", instructions="",
                              config_version=1))
        session = service.create(actor, context_id)
        barrier = Barrier(2)

        def commit(text):
            candidate = _commit_candidate(session.id, user_text=text)
            barrier.wait(timeout=5)
            try:
                service.commit_successful_turn(actor, context_id, session.id, candidate)
                return "committed"
            except SessionCommitConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=20) for future in (
                pool.submit(commit, "first candidate"), pool.submit(commit, "second candidate"),
            )]
        assert sorted(outcomes) == ["committed", "conflict"]
        with Session(engine) as db:
            current = db.get(SessionRow, session.id)
            assert current.history_version == 1
            assert current.next_turn_sequence == 2
            assert db.query(SessionTurnRow).filter_by(session_id=session.id).count() == 1
            assert db.query(SessionMessageRow).filter_by(session_id=session.id).count() == 2
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_source_bound_transcript_is_withheld_when_page_enters_trash(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    tree = KnowledgeTreeService(engine)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(id=context_id, workspace_id=workspace_id, name="ctx", goal="", instructions="",
                              config_version=1))
        page = tree.create_node(owner_id, workspace_id, NodeCreate(kind="page", title="source"))
        initial = tree.read_page(owner_id, workspace_id, page.id)
        saved = tree.save_page(owner_id, workspace_id, page.id, PageEdit(version=initial.version, blocks=[
            {"id": "source", "type": "paragraph", "props": {}, "content": [
                {"type": "text", "text": "authorized source", "styles": {}}], "children": []},
        ]))
        with Session(engine) as db:
            revision_id = db.scalar(select(PageRevisionRow.revision_id).where(
                PageRevisionRow.page_id == page.id, PageRevisionRow.revision == saved.version,
            ))
        session = service.create(actor, context_id)
        candidate = _commit_candidate(session.id)
        frozen_source = FrozenSource(
            page_id=page.id, revision_id=revision_id, revision_number=saved.version,
            title_snapshot="source", selector_ids=(), origin="context",
        )
        candidate = candidate.model_copy(update={
            "basis": candidate.basis.model_copy(update={"effective_sources": (frozen_source,)}),
            "assistant_message": PersistedBusinessMessage(
                role="assistant", content="A cited conclusion", retention_state="source_bound",
                retention_class="source_bound", source_refs=((page.id, revision_id),),
            ),
        })
        service.commit_successful_turn(actor, context_id, session.id, candidate)
        assert service.history(actor, context_id, session.id).messages[1].content == "A cited conclusion"

        tree.delete_node(owner_id, workspace_id, page.id)
        history = service.history(actor, context_id, session.id)
        assert history.messages[1].content is None
        assert history.messages[1].source_refs == ((page.id, revision_id),)
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_auto_title_uses_only_a_retained_first_user_message(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, context_id = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    service = SessionApplicationService(engine)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(id=context_id, workspace_id=workspace_id, name="ctx", goal="", instructions="",
                              config_version=1))
        session = service.create(actor, context_id)
        candidate = _commit_candidate(session.id, user_text="temporary clipboard content").model_copy(update={
            "user_message": PersistedBusinessMessage(
                role="user", content=None, retention_state="omitted", retention_class="transient",
            ),
        })
        service.commit_successful_turn(actor, context_id, session.id, candidate)
        assert service.get(actor, context_id, session.id).title is None
    finally:
        engine.dispose()
