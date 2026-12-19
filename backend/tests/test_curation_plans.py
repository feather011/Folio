from uuid import uuid4
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.run_domain import RunState
from folio.agent_runtime.source_ledger import SourceLedger
from folio.run_service import RunAdmissionService
from folio.curation_domain import CurationActionCandidate, CurationPlanCandidate
from folio.curation_api import curation_plan_router
from folio.curation_models import CurationActionRow, CurationPlanRow
from folio.curation_service import CurationPlanApplicationService, CurationPlanPersistenceService
from folio.curator_domain import CuratorSourceRef
from folio.auth import LocalWorkspaceAuth
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, NodePatch, PageEdit, PageRevisionRow
from folio.session_models import SessionRow, SessionTurnRow
from folio.session_service import SessionApplicationService
from folio.session_domain import PersistedBusinessMessage, PersistedHistoryBundle, SuccessfulTurnCommit
from folio.workspaces import WorkspaceService
from folio.workspace_tags import WorkspaceTagRow
from tests.db import migrate


@pytest.fixture
def curation_db(database):
    migrate(database, "head")
    engine = create_engine(database, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(owner_id, workspace.id, NodeCreate(kind="folder", title="Inbox"))
    page = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="Page", parent_id=folder.id))
    with Session(engine) as db, db.begin():
        db.add(SessionTurnRow(
            id=uuid4(), session_id=session.id, run_id=uuid4(), turn_sequence=1, history_version=1,
            commit_digest="a" * 64, context_snapshot_id=uuid4(), run_input_snapshot_id=None,
            context_snapshot_fingerprint="b" * 64, context_config_version=1, session_config_version=1,
            session_override_version=1, mode_id="curator", capability_ids=["stage_curation_plan"],
            search_policy={"scopes": {}, "modes": {}},
        ))
        revision = db.scalar(select(PageRevisionRow).where(PageRevisionRow.page_id == page.id))
        revision_identity = (revision.revision_id, revision.revision)
    try:
        yield engine, actor, session.id, tree, folder, page, revision_identity
    finally:
        engine.dispose()


def candidate(page, revision_identity, *, action_type="set_tag", operation=None, target_basis=None):
    revision_id, revision_number = revision_identity
    source = CuratorSourceRef(page_id=page.id, revision_id=revision_id,
                              revision_number=revision_number)
    basis = target_basis or {"kind": "page", "title": page.title,
                             "parent_id": str(page.parent_id), "current_revision": revision_number}
    if action_type == "set_tag":
        basis = {**basis, "tag_id": None, "assigned": False}
    op = operation or {"tag_name": "systems", "present": True}
    action = CurationActionCandidate(action_id=uuid4(), action_type=action_type, target_id=page.id,
                                     operation=op, target_basis=basis, sources=(source,))
    return CurationPlanCandidate(plan_id=uuid4(), summary="Organize related notes",
                                 scope_basis=(source,), actions=(action,))


def persist(engine, actor, session_id, value):
    with Session(engine) as db, db.begin():
        turn = db.scalar(select(SessionTurnRow).where(SessionTurnRow.session_id == session_id))
        return CurationPlanPersistenceService.persist_successful_turn(
            db, actor=actor, session_id=session_id, run_id=turn.run_id, turn_id=turn.id, candidate=value,
        )


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_partial_curator_plan_is_durable_but_remains_pending_owner_confirmation(database):
    migrate(database, "head")
    engine = create_engine(database, hide_parameters=True)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(owner_id, workspace.id, NodeCreate(kind="folder", title="Plan folder"))
    page = tree.create_node(owner_id, workspace.id,
                            NodeCreate(kind="page", title="Plan target", parent_id=folder.id))
    with Session(engine) as db:
        revision = db.scalar(select(PageRevisionRow).where(PageRevisionRow.page_id == page.id))
        identity = (revision.revision_id, revision.revision)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=session.config_version, mode_id="curator")
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    admission = runs.admit(actor, None, session.id, uuid4(), capability_ids=None, web_enabled=False)
    for target in (RunState.PREPARING, RunState.RUNNING, RunState.COMMITTING):
        runs.transition(actor, None, session.id, admission.run_id, fence=1, target=target)
    plan = candidate(page, identity)
    source = plan.scope_basis[0]
    ledger = SourceLedger()
    ledger.register_formal(origin="tool", page_id=source.page_id, revision_id=source.revision_id,
                           granularity="page")
    commit = SuccessfulTurnCommit(
        run_id=admission.run_id, expected_history_version=admission.expected_history_version,
        basis=admission.basis,
        user_message=PersistedBusinessMessage(role="user", content="Prepare an organization plan",
                                              retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content="Run incomplete; review plan",
                                                   retention_state="source_bound", retention_class="source_bound",
                                                   source_refs=((source.page_id, source.revision_id),)),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                             omission_reason="policy"),
        curation_plan=plan,
    )
    result = runs.commit_partial_run(actor, None, session.id, admission.run_id, fence=1,
                                     commit=commit, ledger=ledger)
    status = runs.status(actor, None, session.id, admission.run_id)
    assert result.curation_plan_id is not None
    assert (status.status, status.terminal_code) == ("partial", "partial_result")
    stored = CurationPlanApplicationService(engine).list_for_session(actor, session.id)
    assert len(stored) == 1
    assert stored[0].id == result.curation_plan_id and stored[0].status == "pending"
    engine.dispose()


def test_legacy_curator_history_has_unknown_coverage(curation_db):
    from folio.session_models import SessionMessageRow
    engine, actor, session_id, *_ = curation_db
    with Session(engine) as db, db.begin():
        turn = db.scalar(select(SessionTurnRow).where(SessionTurnRow.session_id == session_id))
        db.add(SessionMessageRow(id=uuid4(), session_id=session_id, turn_id=turn.id, message_sequence=1,
                                 role='assistant', content='历史整理结果', retention_state='retained',
                                 retention_class='safe', replay_eligible=False))
    message = SessionApplicationService(engine).history(actor, None, session_id).messages[0]
    assert message.mode_id == 'curator' and message.content == '历史整理结果'
    assert message.curator_coverage is None


def test_confirm_tag_is_idempotent_and_creates_and_assigns_in_one_write(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision)
    plan_id = persist(engine, actor, session_id, value)
    service = CurationPlanApplicationService(engine)
    changed_action = value.actions[0].model_copy(update={
        "operation": {"tag_name": "wrong-replay", "present": True},
    })
    with pytest.raises(ValueError, match="replay conflicts"):
        persist(engine, actor, session_id, value.model_copy(update={"actions": (changed_action,)}))

    first = service.confirm_action(actor, session_id, plan_id, value.actions[0].action_id)
    replay = service.confirm_action(actor, session_id, plan_id, value.actions[0].action_id)

    assert first.status == replay.status == "completed"
    assert first.actions[0].status == replay.actions[0].status == "applied"
    assert first.actions[0].operation is None
    assert len(tree.list_tags(actor.owner_id, actor.workspace_id, page.id)) == 1


def test_changed_target_is_stale_and_does_not_mutate_knowledge(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision, action_type="rename_node", operation={"title": "Renamed"})
    plan_id = persist(engine, actor, session_id, value)
    tree.patch_node(actor.owner_id, actor.workspace_id, page.id, NodePatch(title="User edit"))

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "stale"
    assert next(node for node in tree.list_nodes(actor.owner_id, actor.workspace_id) if node.id == page.id).title == "User edit"


def test_changed_source_revision_makes_action_stale(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision)
    plan_id = persist(engine, actor, session_id, value)
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=[{
        "id": "new-body", "type": "paragraph", "props": {}, "content": [], "children": [],
    }]))

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "stale"
    assert tree.list_tags(actor.owner_id, actor.workspace_id, page.id) == []


def test_confirm_move_reuses_knowledge_tree_uow(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision, action_type="move_node",
                      operation={"parent_id": None},
                      target_basis={"kind": "page", "title": page.title,
                                    "parent_id": str(folder.id), "current_revision": revision[1],
                                    "destination_basis": None})
    plan_id = persist(engine, actor, session_id, value)

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "applied"
    moved = next(node for node in tree.list_nodes(actor.owner_id, actor.workspace_id) if node.id == page.id)
    assert moved.parent_id is None


def test_confirm_rename_reuses_knowledge_tree_uow(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision, action_type="rename_node", operation={"title": "Renamed Page"})
    plan_id = persist(engine, actor, session_id, value)

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "applied"
    renamed = next(node for node in tree.list_nodes(actor.owner_id, actor.workspace_id) if node.id == page.id)
    assert renamed.title == "Renamed Page"


def test_same_plan_can_assign_one_new_tag_to_multiple_pages(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    other = tree.create_node(actor.owner_id, actor.workspace_id,
                             NodeCreate(kind="page", title="Related Page", parent_id=folder.id))
    with Session(engine) as db:
        other_revision = db.scalar(select(PageRevisionRow).where(PageRevisionRow.page_id == other.id))
        other_identity = (other_revision.revision_id, other_revision.revision)

    first_plan = candidate(page, revision, operation={"tag_name": "shared-topic", "present": True})
    second_plan = candidate(other, other_identity, operation={"tag_name": "shared-topic", "present": True})
    value = CurationPlanCandidate(
        plan_id=uuid4(), summary="Apply one topic tag to related pages",
        scope_basis=(*first_plan.scope_basis, *second_plan.scope_basis),
        actions=(first_plan.actions[0], second_plan.actions[0]),
    )
    plan_id = persist(engine, actor, session_id, value)
    service = CurationPlanApplicationService(engine)

    after_first = service.confirm_action(actor, session_id, plan_id, value.actions[0].action_id)
    after_second = service.confirm_action(actor, session_id, plan_id, value.actions[1].action_id)

    first_id, second_id = (action.action_id for action in value.actions)
    first_statuses = {action.id: action.status for action in after_first.actions}
    assert first_statuses == {first_id: "applied", second_id: "pending"}
    assert all(action.status == "applied" for action in after_second.actions)
    assert [tag.name for tag in tree.list_tags(actor.owner_id, actor.workspace_id, page.id)] == ["shared-topic"]
    assert [tag.name for tag in tree.list_tags(actor.owner_id, actor.workspace_id, other.id)] == ["shared-topic"]


def test_same_plan_move_then_tag_keeps_reviewed_actions_valid(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    move = candidate(page, revision, action_type="move_node", operation={"parent_id": None},
                     target_basis={"kind": "page", "title": page.title, "parent_id": str(folder.id),
                                   "current_revision": revision[1], "destination_basis": None})
    tag = candidate(page, revision, operation={"tag_name": "organized", "present": True})
    value = CurationPlanCandidate(plan_id=uuid4(), summary="Move and tag", scope_basis=move.scope_basis,
                                  actions=(move.actions[0], tag.actions[0]))
    plan_id = persist(engine, actor, session_id, value)
    service = CurationPlanApplicationService(engine)
    first = service.confirm_action(actor, session_id, plan_id, move.actions[0].action_id)
    assert {item.id: item.status for item in first.actions}[tag.actions[0].action_id] == "pending"
    second = service.confirm_action(actor, session_id, plan_id, tag.actions[0].action_id)
    assert all(item.status == "applied" for item in second.actions)
    assert [item.name for item in tree.list_tags(actor.owner_id, actor.workspace_id, page.id)] == ["organized"]


def test_same_plan_does_not_rebase_a_preexisting_user_change(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    other = tree.create_node(actor.owner_id, actor.workspace_id,
                             NodeCreate(kind="page", title="Other", parent_id=folder.id))
    with Session(engine) as db:
        row = db.scalar(select(PageRevisionRow).where(PageRevisionRow.page_id == other.id))
        other_revision = (row.revision_id, row.revision)
    first, changed = candidate(page, revision), candidate(other, other_revision)
    value = CurationPlanCandidate(plan_id=uuid4(), summary="Independent actions",
        scope_basis=(*first.scope_basis, *changed.scope_basis), actions=(first.actions[0], changed.actions[0]))
    plan_id = persist(engine, actor, session_id, value)
    tree.patch_node(actor.owner_id, actor.workspace_id, other.id, NodePatch(title="User edit"))
    service = CurationPlanApplicationService(engine)
    service.confirm_action(actor, session_id, plan_id, first.actions[0].action_id)
    result = service.confirm_action(actor, session_id, plan_id, changed.actions[0].action_id)
    assert {item.id: item.status for item in result.actions}[changed.actions[0].action_id] == "stale"
    assert tree.list_tags(actor.owner_id, actor.workspace_id, other.id) == []


def test_removing_nonexistent_tag_does_not_create_orphan_tag(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision, operation={"tag_name": "missing", "present": False})
    plan_id = persist(engine, actor, session_id, value)

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "applied"
    assert tree.list_tags(actor.owner_id, actor.workspace_id, page.id) == []
    with Session(engine) as db:
        assert db.scalar(select(WorkspaceTagRow.id).where(
            WorkspaceTagRow.workspace_id == actor.workspace_id,
        )) is None


def test_expiry_after_partial_success_preserves_truthful_partial_status(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    source = CuratorSourceRef(page_id=page.id, revision_id=revision[0], revision_number=revision[1])
    first = CurationActionCandidate(action_id=uuid4(), action_type="set_tag", target_id=page.id,
        operation={"tag_name": "systems", "present": True},
        target_basis={"kind": "page", "title": page.title, "parent_id": str(folder.id),
                      "current_revision": revision[1], "tag_id": None, "assigned": False}, sources=(source,))
    second = CurationActionCandidate(action_id=uuid4(), action_type="rename_node", target_id=page.id,
        operation={"title": "Renamed"},
        target_basis={"kind": "page", "title": page.title, "parent_id": str(folder.id),
                      "current_revision": revision[1]}, sources=(source,))
    value = CurationPlanCandidate(plan_id=uuid4(), summary="Two actions", scope_basis=(source,),
                                  actions=(first, second))
    plan_id = persist(engine, actor, session_id, value)
    service = CurationPlanApplicationService(engine)
    service.confirm_action(actor, session_id, plan_id, first.action_id)
    with Session(engine) as db, db.begin():
        plan = db.get(CurationPlanRow, plan_id)
        plan.created_at = datetime.now(UTC) - timedelta(days=16)
        plan.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    result = service.list_for_session(actor, session_id)[0]

    assert result.status == "partial"
    assert {action.status for action in result.actions} == {"applied", "expired"}


def test_deleted_target_becomes_unavailable_without_blocking_permanent_delete(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision)
    plan_id = persist(engine, actor, session_id, value)
    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, page.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, page.id, "subtree", preview.confirmation)
    empty = tree.preview_empty_trash(actor.owner_id, actor.workspace_id)
    tree.empty_trash(actor.owner_id, actor.workspace_id, empty.confirmation)

    result = CurationPlanApplicationService(engine).confirm_action(
        actor, session_id, plan_id, value.actions[0].action_id,
    )

    assert result.actions[0].status == "unavailable"
    assert result.actions[0].target_id is None
    assert result.actions[0].current_target_title is None


def test_session_delete_cascades_plan_but_preserves_knowledge(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision)
    persist(engine, actor, session_id, value)

    SessionApplicationService(engine).delete(actor, None, session_id)

    with Session(engine) as db:
        assert db.scalar(select(CurationPlanRow.id).where(CurationPlanRow.session_id == session_id)) is None
        assert db.scalar(select(CurationActionRow.id)) is None
    assert any(node.id == page.id for node in tree.list_nodes(actor.owner_id, actor.workspace_id))


def test_owner_authenticated_api_lists_confirms_and_rejects_plans(curation_db):
    engine, actor, session_id, tree, folder, page, revision = curation_db
    value = candidate(page, revision)
    plan_id = persist(engine, actor, session_id, value)
    app = FastAPI()
    app.include_router(curation_plan_router(engine, LocalWorkspaceAuth(actor.owner_id, "curator-test-token")))
    client = TestClient(app, client=("127.0.0.1", 50000))
    path = f"/api/workspaces/{actor.workspace_id}/sessions/{session_id}/curation-plans"

    assert client.get(path, headers={"Authorization": "Bearer bad"}).status_code == 401
    listed = client.get(path, headers={"Authorization": "Bearer curator-test-token"})
    assert listed.status_code == 200 and listed.json()[0]["id"] == str(plan_id)
    confirmed = client.post(f"{path}/{plan_id}/actions/{value.actions[0].action_id}/confirm",
                            headers={"Authorization": "Bearer curator-test-token"})
    assert confirmed.status_code == 200
    assert confirmed.json()["actions"][0]["status"] == "applied"
    wrong_owner = FastAPI()
    wrong_owner.include_router(curation_plan_router(engine,
        LocalWorkspaceAuth(uuid4(), "other-owner-token")))
    denied = TestClient(wrong_owner, client=("127.0.0.1", 50001)).get(
        path, headers={"Authorization": "Bearer other-owner-token"},
    )
    assert denied.status_code == 404
    rejected = client.post(f"{path}/{plan_id}/reject", headers={"Authorization": "Bearer curator-test-token"})
    assert rejected.status_code == 200
    assert rejected.json()["actions"][0]["status"] == "applied"
