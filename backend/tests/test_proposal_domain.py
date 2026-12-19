from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from alembic import command
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.context_models import ContextRow
from folio.knowledge import build_engine
from folio.knowledge_tree import (
    KnowledgeTreeService, PageEdit, PageRevisionRow, WorkspaceNodeRow,
)
from folio.proposal_domain import (
    ProposalCandidate, ProposalConflict, ProposalSource, ProposalUnavailable,
)
from folio.proposal_models import ProposalRow
from folio.proposal_service import ProposalApplicationService
from folio.session_domain import FrozenSource, SuccessfulTurnCommit
from folio.session_models import SessionRow
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceRow
from tests.db import migrate

from tests.test_session_persistence import _commit_candidate


def _add_current_proposal_citation_column(engine):
    """Keep legacy Context lock tests compatible with current Proposal rows."""
    columns = {column["name"] for column in inspect(engine).get_columns("proposals")}
    if "candidate_document_citations" not in columns:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE proposals ADD COLUMN candidate_document_citations JSON"
            ))


def _candidate(page_id, revision_id):
    return ProposalCandidate(
        target_page_id=page_id, base_revision_id=revision_id,
        blocks=({"id": "reviewed", "type": "paragraph", "props": {},
                 "content": [{"type": "text", "text": "review me"}], "children": []},),
        retention_class="source_bound",
        required_sources=(ProposalSource(page_id=page_id, revision_id=revision_id),),
    )


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_evidence_proposal_migrations_round_trip_without_branching(database):
    config = migrate(database, "0016")
    engine = build_engine(database)
    evidence_tables = {
        "evidence_records", "evidence_spans", "citations", "citation_evidence",
        "proposals", "proposal_sources", "proposal_evidence",
    }
    try:
        assert evidence_tables.issubset(set(inspect(engine).get_table_names()))
        command.downgrade(config, "0010")
        names = set(inspect(engine).get_table_names())
        assert not (evidence_tables & names)
        assert {"sessions", "session_turns", "session_messages"}.issubset(names)
        command.upgrade(config, "head")
        assert evidence_tables.issubset(set(inspect(engine).get_table_names()))
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_proposal_trash_restore_stale_base_accept_reject_and_permanent_clear(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner, workspace, context = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    page_id, revision_id = uuid4(), uuid4()
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace, owner_id=owner, name="test", is_default=True))
            db.flush()
            db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace, parent_id=None,
                                    kind="page", title="target", current_revision=1))
            db.flush()
            db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=[{
                "id": "b", "type": "paragraph", "props": {},
                "content": [{"type": "text", "text": "original"}], "children": [],
            }]))
        sessions = SessionApplicationService(engine)
        session = sessions.create(actor, context)
        basis = _commit_candidate(session.id).basis.model_copy(update={
            "effective_sources": (FrozenSource(
                page_id=page_id, revision_id=revision_id, revision_number=1,
                title_snapshot="target", origin="context",
            ),),
        })
        base = _commit_candidate(session.id)
        commit = SuccessfulTurnCommit(**{**base.model_dump(), "basis": basis,
                                         "proposals": (_candidate(page_id, revision_id),)})
        result = sessions.commit_successful_turn(actor, context, session.id, commit)
        proposal_service = ProposalApplicationService(engine)
        proposal_id = result.proposal_ids[0]

        knowledge = KnowledgeTreeService(engine)
        preview = knowledge.preview_delete(owner, workspace, page_id, "keep-children")
        knowledge.delete_node(owner, workspace, page_id, "keep-children", preview.confirmation)
        with pytest.raises(ProposalUnavailable):
            proposal_service.read(actor, context, session.id, proposal_id)
        with Session(engine) as db:
            proposal_row = db.get(ProposalRow, proposal_id)
            assert proposal_row.candidate_blocks is not None and proposal_row.content_cleared_at is None
        trash = knowledge.list_trash(owner, workspace)[0]
        knowledge.restore_trash(owner, workspace, trash.id)
        assert proposal_service.read(actor, context, session.id, proposal_id).candidate_blocks

        # Any concurrent accepted Page revision makes the frozen base stale.
        knowledge.save_page(owner, workspace, page_id, PageEdit.model_validate({
            "version": 1, "blocks": [{"id": "b", "type": "paragraph", "props": {},
                                      "content": [{"type": "text", "text": "new base"}], "children": []}],
        }))
        with pytest.raises(ProposalConflict):
            proposal_service.accept(actor, context, session.id, proposal_id, expected_status_version=1)

        # Permanent deletion clears the candidate in the same Knowledge UoW, metadata remains.
        preview = knowledge.preview_delete(owner, workspace, page_id, "keep-children")
        knowledge.delete_node(owner, workspace, page_id, "keep-children", preview.confirmation)
        empty = knowledge.preview_empty_trash(owner, workspace)
        knowledge.empty_trash(owner, workspace, empty.confirmation)
        with Session(engine) as db:
            row = db.get(ProposalRow, proposal_id)
            assert row is not None and row.status == "pending"
            assert row.candidate_blocks is None and row.rationale is None and row.content_cleared_at is not None
            assert row.content_digest is None
        with pytest.raises(ProposalUnavailable):
            proposal_service.read(actor, context, session.id, proposal_id)
        # A same-operation reject is idempotent; an opposite terminal action conflicts.
        rejected = proposal_service.reject(actor, context, session.id, proposal_id, expected_status_version=1)
        rejected_again = proposal_service.reject(actor, context, session.id, proposal_id, expected_status_version=1)
        assert rejected.status == rejected_again.status == "rejected"
        with pytest.raises(ProposalConflict):
            proposal_service.accept(actor, context, session.id, proposal_id, expected_status_version=1)
    finally:
        engine.dispose()


def test_transient_or_unknown_proposal_payload_is_rejected():
    page_id, revision_id = uuid4(), uuid4()
    values = {
        "target_page_id": page_id, "base_revision_id": revision_id,
        "blocks": ({"id": "b", "type": "paragraph", "props": {}, "content": [], "children": []},),
    }
    with pytest.raises(ValueError):
        ProposalCandidate(**values)
    with pytest.raises(ValueError):
        ProposalCandidate(**values, retention_class="transient")


def test_postgresql_two_proposals_racing_on_one_page_and_supporting_source_purge(database):
    if not database.startswith("postgresql"):
        pytest.skip("Requires the real PostgreSQL row-lock implementation.")
    # These row-lock tests exercise the pre-V2 Proposal/Context integration;
    # the runtime no longer creates Context tables after the contract cutover.
    migrate(database, "0016")
    engine = build_engine(database)
    _add_current_proposal_citation_column(engine)
    owner, workspace, context = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    target_id, support_id = uuid4(), uuid4()
    target_revision, support_revision = uuid4(), uuid4()
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace, owner_id=owner, name="test", is_default=True))
            db.flush()
            db.add(ContextRow(id=context, workspace_id=workspace, name="ctx", goal="", instructions="", config_version=1))
            db.flush()
            for page_id, revision_id, title in ((target_id, target_revision, "target"),
                                                (support_id, support_revision, "support")):
                db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace, parent_id=None,
                                        kind="page", title=title, current_revision=1))
                db.flush()
                db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=[{
                    "id": f"block-{title}", "type": "paragraph", "props": {},
                    "content": [{"type": "text", "text": f"{title} source"}], "children": [],
                }]))
        sessions = SessionApplicationService(engine)
        session = sessions.create(actor, context)
        initial = _commit_candidate(session.id)
        effective = tuple(FrozenSource(
            page_id=page_id, revision_id=revision_id, revision_number=1,
            title_snapshot=title, origin="context",
        ) for page_id, revision_id, title in ((target_id, target_revision, "target"),
                                               (support_id, support_revision, "support")))
        basis = initial.basis.model_copy(update={"effective_sources": effective})
        proposals = tuple(ProposalCandidate(
            target_page_id=target_id, base_revision_id=target_revision,
            blocks=({"id": f"candidate-{index}", "type": "paragraph", "props": {},
                     "content": [{"type": "text", "text": f"candidate {index}"}], "children": []},),
            retention_class="source_bound",
            required_sources=(ProposalSource(page_id=target_id, revision_id=target_revision),
                              ProposalSource(page_id=support_id, revision_id=support_revision)),
        ) for index in range(2))
        result = sessions.commit_successful_turn(actor, context, session.id,
            SuccessfulTurnCommit(**{**initial.model_dump(), "basis": basis, "proposals": proposals}))
        proposal_service = ProposalApplicationService(engine)
        barrier = Barrier(3)

        def apply(proposal_id):
            barrier.wait()
            try:
                value = proposal_service.accept(actor, context, session.id, proposal_id, expected_status_version=1)
                return ("accepted", value.id, value.accepted_revision_id)
            except ProposalConflict:
                return ("conflict", proposal_id, None)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(apply, proposal_id) for proposal_id in result.proposal_ids]
            barrier.wait()
            outcomes = [future.result(timeout=10) for future in futures]
        assert sorted(item[0] for item in outcomes) == ["accepted", "conflict"]
        with Session(engine) as db:
            target = db.get(WorkspaceNodeRow, target_id)
            assert target.current_revision == 2
            rows = [db.get(ProposalRow, proposal_id) for proposal_id in result.proposal_ids]
            pending = next(row for row in rows if row.status == "pending")
            assert next(row for row in rows if row.status == "accepted").accepted_revision_id is not None
            assert pending.candidate_blocks is not None

        tree = KnowledgeTreeService(engine)
        tree.delete_node(owner, workspace, support_id)
        empty = tree.preview_empty_trash(owner, workspace)
        tree.empty_trash(owner, workspace, empty.confirmation)
        with Session(engine) as db:
            pending = db.get(ProposalRow, pending.id)
            assert pending.status == "pending"
            assert pending.candidate_blocks is None and pending.rationale is None and pending.content_digest is None
            assert pending.content_cleared_at is not None
        with pytest.raises(ProposalUnavailable):
            proposal_service.read(actor, context, session.id, pending.id)
    finally:
        engine.dispose()


def test_postgresql_accept_serializes_with_target_and_supporting_source_trash(database):
    if not database.startswith("postgresql"):
        pytest.skip("Requires real PostgreSQL Workspace row-lock semantics.")
    # Keep this fixture on the legacy schema because it explicitly seeds a
    # Context row to test Proposal/Knowledge lock ordering.
    migrate(database, "0016")
    engine = build_engine(database)
    _add_current_proposal_citation_column(engine)
    owner, workspace, context = uuid4(), uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    try:
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace, owner_id=owner, name="race", is_default=True))
            db.flush()
            db.add(ContextRow(id=context, workspace_id=workspace, name="ctx", goal="", instructions="", config_version=1))
        knowledge = KnowledgeTreeService(engine)
        sessions = SessionApplicationService(engine)
        proposals = ProposalApplicationService(engine)
        for deleted_role in ("target", "supporting"):
            pages: dict[str, tuple[UUID, UUID]] = {}
            for role in ("target", "supporting"):
                page_id, revision_id = uuid4(), uuid4()
                with Session(engine) as db, db.begin():
                    db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace, parent_id=None,
                                            kind="page", title=f"{deleted_role}-{role}", current_revision=1))
                    db.flush()
                    db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=[{
                        "id": f"{role}-block", "type": "paragraph", "props": {},
                        "content": [{"type": "text", "text": f"{deleted_role} source"}], "children": [],
                    }]))
                pages[role] = (page_id, revision_id)
            session = sessions.create(actor, context)
            initial = _commit_candidate(session.id)
            source_map = tuple(FrozenSource(
                page_id=page_id, revision_id=revision_id, revision_number=1,
                title_snapshot=f"{role} source", origin="context",
            ) for role, (page_id, revision_id) in pages.items())
            candidate = ProposalCandidate(
                target_page_id=pages["target"][0], base_revision_id=pages["target"][1],
                blocks=({"id": "candidate", "type": "paragraph", "props": {},
                         "content": [{"type": "text", "text": "reviewed candidate"}], "children": []},),
                retention_class="source_bound",
                required_sources=tuple(ProposalSource(page_id=page_id, revision_id=revision_id)
                                       for page_id, revision_id in pages.values()),
            )
            commit = SuccessfulTurnCommit(**{
                **initial.model_dump(),
                "basis": initial.basis.model_copy(update={"effective_sources": source_map}),
                "proposals": (candidate,),
            })
            committed = sessions.commit_successful_turn(actor, context, session.id, commit)
            proposal_id = committed.proposal_ids[0]
            page_to_trash = pages[deleted_role][0]
            barrier = Barrier(3)

            def trash_source():
                barrier.wait()
                knowledge.delete_node(owner, workspace, page_to_trash)
                return "trashed"

            def accept_proposal():
                barrier.wait()
                try:
                    proposals.accept(actor, context, session.id, proposal_id, expected_status_version=1)
                    return "accepted"
                except ProposalUnavailable:
                    return "unavailable"

            with ThreadPoolExecutor(max_workers=2) as pool:
                trash_future = pool.submit(trash_source)
                accept_future = pool.submit(accept_proposal)
                barrier.wait()
                assert trash_future.result(timeout=10) == "trashed"
                outcome = accept_future.result(timeout=10)

            with Session(engine) as db:
                row = db.get(ProposalRow, proposal_id)
                target = db.get(WorkspaceNodeRow, pages["target"][0])
                if outcome == "accepted":
                    assert row.status == "accepted" and row.accepted_revision_id is not None
                    assert target.current_revision == 2
                else:
                    assert outcome == "unavailable"
                    assert row.status == "pending" and row.accepted_revision_id is None
                    assert target.current_revision == 1
    finally:
        engine.dispose()
