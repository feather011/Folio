from hashlib import sha256
from secrets import token_hex
from threading import Event, Thread
from time import sleep
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.run_domain import RunState
from folio.agent_runtime.source_ledger import SourceLedger
from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow
from folio.run_models import AgentRunRow
from folio.run_service import RunAdmissionService
from folio.run_tool_gateway import RunToolGateway
from folio.agent_runtime.editing_operations import ClientEditableAnchor, TextAnchorSegment
from folio.session_models import RunInputSnapshotRow, SessionRow
from folio.session_service import SessionApplicationService, SessionSourceUnavailable
from folio.source_access import SourceUnavailable
from folio.workspaces import WorkspaceService
from tests.db import migrate


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_workspace_scope_and_run_snapshot_are_context_independent(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="folder", title="Folder"))
    nested = tree.create_node(auth.owner_id, workspace.id,
                              NodeCreate(kind="folder", title="Nested", parent_id=folder.id))
    first = tree.create_node(auth.owner_id, workspace.id,
                             NodeCreate(kind="page", title="First", parent_id=nested.id))
    second = tree.create_node(auth.owner_id, workspace.id,
                              NodeCreate(kind="page", title="Second", parent_id=folder.id))
    service = SessionApplicationService(engine)
    try:
        session = service.create_for_workspace(actor)
        with Session(engine) as db:
            session_row = db.get(SessionRow, session.id)
            assert session_row.workspace_owned is True
            assert session_row.goal == "" and session_row.instructions == ""

        whole, whole_frozen = service.prepare_run_basis(
            actor, session.context_id, session.id, capability_ids=("read_page",),
        )
        assert {item.page_id for item in whole.effective_sources} == {first.id, second.id}
        assert whole_frozen.snapshot.goal == ""
        assert {item.page_id for item in whole_frozen.snapshot.pages} == {first.id, second.id}

        narrowed, frozen = service.prepare_run_basis(
            actor, session.context_id, session.id, capability_ids=("read_page",),
            mentions=((folder.id, "folder"), (nested.id, "folder"), (first.id, "page")),
        )
        assert {item.page_id for item in narrowed.effective_sources} == {first.id, second.id}
        assert len(narrowed.effective_sources) == 2
        assert {item.page_id for item in frozen.snapshot.pages} == {first.id, second.id}

        other_owner = uuid4()
        other_workspace = WorkspaceService(engine).ensure_default(other_owner)
        foreign_folder = tree.create_node(other_owner, other_workspace.id,
                                          NodeCreate(kind="folder", title="Foreign"))
        with pytest.raises(SessionSourceUnavailable):
            service.prepare_run_basis(
                actor, session.context_id, session.id, capability_ids=("read_page",),
                mentions=((foreign_folder.id, "folder"),),
            )

        admission_service = RunAdmissionService(engine, service, process_instance_id=uuid4())
        submission_id = uuid4()
        admission = admission_service.admit(
            actor, session.context_id, session.id, submission_id, capability_ids=("read_page",),
            mentions=((folder.id, "folder"),),
        )
        assert admission.basis is not None
        repeated = admission_service.admit(
            actor, session.context_id, session.id, submission_id, capability_ids=("read_page",),
            mentions=((second.id, "page"),),
        )
        assert repeated.duplicate_submission is True
        assert repeated.run_id == admission.run_id
        with Session(engine) as db:
            run = db.scalar(select(AgentRunRow).where(AgentRunRow.id == admission.run_id))
            snapshot = db.get(RunInputSnapshotRow, run.run_input_snapshot_id)
            assert snapshot is not None
            assert snapshot.session_id == session.id
            assert snapshot.fingerprint == run.context_snapshot_fingerprint
            assert snapshot.basis["session_goal"] == ""
            assert snapshot.basis["session_config_version"] == session.config_version
            assert snapshot.basis["selectors"] == [{"node_id": str(folder.id), "kind": "folder"}]
            assert {source["page_id"] for source in snapshot.basis["sources"]} == {
                str(first.id), str(second.id),
            }
            assert len(db.scalars(select(RunInputSnapshotRow).where(
                RunInputSnapshotRow.session_id == session.id,
            )).all()) == 1
            original_revision = next(item["revision_id"] for item in snapshot.basis["sources"]
                                     if item["page_id"] == str(first.id))

        service.update_goal_instructions(
            actor, session.id, expected_config_version=session.config_version,
            goal="Later Goal", instructions="Later instructions",
        )
        tree.save_page(auth.owner_id, workspace.id, first.id, PageEdit(version=1, blocks=[{
            "id": "after-admission", "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": "Edited after Run admission", "styles": {}}],
        }]))
        with Session(engine) as db:
            unchanged = db.get(RunInputSnapshotRow, admission.basis.context_snapshot_id)
            assert unchanged.basis["session_goal"] == ""
            assert unchanged.basis["session_instructions"] == ""
            frozen = next(item for item in unchanged.basis["sources"] if item["page_id"] == str(first.id))
            assert frozen["revision_id"] == original_revision
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_large_page_continuation_uses_frozen_revision_and_current_authorization(database):
    import asyncio
    from types import SimpleNamespace
    from folio.agent_runtime.tool_adapter import ToolDependencies, read_page
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Large"))
    text = "正文🙂" * 40000
    tree.save_page(auth.owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "large", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": text, "styles": {}}],
    }]))
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    try:
        run = runs.admit(actor, None, session.id, uuid4(), capability_ids=("read_page",))
        runs.transition(actor, None, session.id, run.run_id, fence=1, target=RunState.PREPARING)
        runs.transition(actor, None, session.id, run.run_id, fence=1, target=RunState.RUNNING)
        ledger = SourceLedger()
        ctx = SimpleNamespace(deps=ToolDependencies(actor, None, session.id, run.run_id, 1,
                                                    RunToolGateway(runs), ledger))
        first = asyncio.run(read_page(ctx, page.id))
        tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=2, blocks=[{
            "id": "updated", "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": "更新后的正文", "styles": {}}],
        }]))
        second = asyncio.run(read_page(ctx, page.id, offset=first['next_offset']))
        assert second['excerpt'] == text[8000:16000]
        assert second['revision_number'] == 2
        from uuid import UUID
        evidence = ledger.evidence_candidate(UUID(second['source_id']), retention_basis='cited')
        assert evidence.spans[0].start_cp == 8000 and evidence.spans[0].end_cp == 16000
        preview = tree.preview_delete(actor.owner_id, actor.workspace_id, page.id, 'keep-children')
        tree.delete_node(actor.owner_id, actor.workspace_id, page.id, mode='keep-children',
                         confirmation=preview.confirmation)
        with pytest.raises(SourceUnavailable):
            asyncio.run(read_page(ctx, page.id, offset=second['next_offset']))
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_workspace_run_and_input_snapshot_roll_back_together(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    runs = RunAdmissionService(engine, SessionApplicationService(engine), process_instance_id=uuid4())

    def fail_before_commit(_session):
        raise RuntimeError("injected admission commit failure")

    event.listen(Session, "before_commit", fail_before_commit)
    try:
        with pytest.raises(RuntimeError, match="injected admission commit failure"):
            runs.admit(actor, session.context_id, session.id, uuid4(), capability_ids=("read_page",))
    finally:
        event.remove(Session, "before_commit", fail_before_commit)

    try:
        with Session(engine) as db:
            assert db.scalar(select(AgentRunRow.id).where(AgentRunRow.session_id == session.id)) is None
            assert db.scalar(select(RunInputSnapshotRow.id).where(
                RunInputSnapshotRow.session_id == session.id,
            )) is None
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_editable_target_is_frozen_separately_from_read_only_source_scope(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    target = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Editable target"))
    tree.save_page(auth.owner_id, workspace.id, target.id, PageEdit(version=1, blocks=[{
        "id": "target-block", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "可编辑目标🙂", "styles": {}}], "children": [],
    }]))
    source = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Read-only source"))
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    session = sessions.set_mode(actor, None, session.id, expected_config_version=session.config_version,
                                mode_id="editing")
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    selected = "目标🙂"
    anchor = ClientEditableAnchor(page_id=target.id, revision_number=2, kind="selection", segments=(
        TextAnchorSegment(block_path=(0,), block_id="target-block", text_path=("content", 0, "text"),
                          start_cp=3, end_cp=6, expected_text=selected,
                          expected_hash=sha256(selected.encode()).hexdigest()),
    ))
    try:
        basis, _ = sessions.prepare_run_basis(
            actor, None, session.id, capability_ids=("read_page",),
            mentions=((source.id, "page"),), editable_target_page_id=target.id, editable_anchor=anchor,
        )
        assert {item.page_id for item in basis.effective_sources} == {source.id}
        assert basis.editable_target is not None
        assert basis.editable_target.page_id == target.id
        with Session(engine) as db:
            current_revision = db.get(PageRevisionRow, (target.id, 2))
            assert basis.editable_target.revision_id == current_revision.revision_id
            assert basis.editable_target.anchor is not None
            assert basis.editable_target.anchor.segments[0].expected_text == selected

        admission = runs.admit(
            actor, None, session.id, uuid4(), capability_ids=("read_page",),
            mentions=((source.id, "page"),), editable_target_page_id=target.id, editable_anchor=anchor,
        )
        with Session(engine) as db:
            row = db.get(RunInputSnapshotRow, admission.basis.context_snapshot_id)
            assert row.basis["editable_target"] == admission.basis.editable_target.model_dump(mode="json")
            assert {item["page_id"] for item in row.basis["sources"]} == {str(source.id)}

        runs.transition(actor, None, session.id, admission.run_id, fence=1, target=RunState.PREPARING)
        runs.transition(actor, None, session.id, admission.run_id, fence=1, target=RunState.RUNNING)
        gateway = RunToolGateway(runs)
        target_read = gateway.read_page(actor, None, session.id, admission.run_id, fence=1, page_id=target.id)
        source_read = gateway.read_page(actor, None, session.id, admission.run_id, fence=1, page_id=source.id)
        assert target_read.page_id == target.id and source_read.page_id == source.id
        ledger = SourceLedger()
        ledger.register_formal(
            origin="tool", page_id=target.id, revision_id=basis.editable_target.revision_id,
            granularity="page", evidence_eligible=False,
        )
        gateway.revalidate_sources(actor, None, session.id, admission.run_id, fence=1, ledger=ledger)
        unrelated = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Unrelated"))
        with pytest.raises(SourceUnavailable):
            gateway.read_page(actor, None, session.id, admission.run_id, fence=1, page_id=unrelated.id)
        with Session(engine) as db:
            unrelated_revision = db.get(PageRevisionRow, (unrelated.id, 1)).revision_id
        ledger.register_formal(origin="tool", page_id=unrelated.id, revision_id=unrelated_revision,
                               granularity="page")
        with pytest.raises(SourceUnavailable):
            gateway.revalidate_sources(actor, None, session.id, admission.run_id, fence=1, ledger=ledger)

        other_owner = uuid4()
        other_workspace = WorkspaceService(engine).ensure_default(other_owner)
        foreign = tree.create_node(other_owner, other_workspace.id, NodeCreate(kind="page", title="Foreign"))
        with pytest.raises(SessionSourceUnavailable):
            sessions.prepare_run_basis(actor, None, session.id, capability_ids=("read_page",),
                                       editable_target_page_id=foreign.id)
        with pytest.raises(SessionSourceUnavailable):
            sessions.prepare_run_basis(actor, None, session.id, capability_ids=("read_page",),
                                       editable_target_page_id=uuid4())
        with pytest.raises(SessionSourceUnavailable):
            sessions.prepare_run_basis(actor, None, session.id, capability_ids=("read_page",),
                                       editable_target_page_id=target.id,
                                       editable_anchor=anchor.model_copy(update={"revision_number": 1}))
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_run_scope_freeze_serializes_with_knowledge_write(database, monkeypatch):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Concurrent source"))
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    locked_resolution = Event()
    release_resolution = Event()
    write_started = Event()
    write_finished = Event()
    outcomes: dict[str, object] = {}
    original = sessions._active_tree

    def pause_after_workspace_lock(db, workspace_id):
        locked_resolution.set()
        if not release_resolution.wait(timeout=10):
            raise TimeoutError("test did not release Run scope resolution")
        return original(db, workspace_id)

    monkeypatch.setattr(sessions, "_active_tree", pause_after_workspace_lock)

    def admit():
        try:
            outcomes["admission"] = runs.admit(
                actor, session.context_id, session.id, uuid4(), capability_ids=("read_page",),
            )
        except BaseException as error:
            outcomes["admission_error"] = error

    def write_page():
        write_started.set()
        try:
            outcomes["write"] = tree.save_page(auth.owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
                "id": "concurrent-update", "type": "paragraph", "props": {}, "children": [],
                "content": [{"type": "text", "text": "Written after Run admission", "styles": {}}],
            }]))
        except BaseException as error:
            outcomes["write_error"] = error
        finally:
            write_finished.set()

    admission_thread = Thread(target=admit)
    writer_thread = Thread(target=write_page)
    admission_thread.start()
    assert locked_resolution.wait(timeout=10)
    writer_thread.start()
    assert write_started.wait(timeout=10)
    sleep(0.2)
    assert not write_finished.is_set(), "Knowledge write bypassed the Workspace consistency lock"
    release_resolution.set()
    admission_thread.join(timeout=15)
    writer_thread.join(timeout=15)
    assert not admission_thread.is_alive() and not writer_thread.is_alive()
    assert "admission_error" not in outcomes and "write_error" not in outcomes
    admission = outcomes["admission"]
    assert admission.basis is not None
    with Session(engine) as db:
        row = db.get(RunInputSnapshotRow, admission.basis.context_snapshot_id)
        source = next(item for item in row.basis["sources"] if item["page_id"] == str(page.id))
        assert source["revision_number"] == 1
    assert outcomes["write"].version == 2
    engine.dispose()
