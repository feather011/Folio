from uuid import UUID, uuid4
from threading import Event, Thread

import pytest
import sqlalchemy as sa
from sqlalchemy import Column, DateTime, Integer, JSON, MetaData, String, Table, Uuid, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.context_domain import (
    ContextBudget, ContextConfig, ContextCreate, ContextOverrides, FocusSelector, SearchPolicy, SourceSelector,
)
from folio.agent_runtime.contracts import ActorIdentity
from folio.main import create_app
from folio.context_models import (
    ContextCurrentSnapshotRow, ContextFocusSourceRow, ContextRow, ContextSnapshotPageRow,
    ContextSnapshotRow,
)
from folio.context_service import (
    ContextApplicationService, ContextBudgetExceeded, ContextBudgetUnavailable, DEFAULT_POLICIES,
    RetrievalBoundary, SourceUnavailable, _fingerprint,
    _retry_consistency,
)
from folio.knowledge_tree import (
    ExactPageRevision, KnowledgeItemNotFound, KnowledgeTreeService, NodeCreate, NodePatch, PageEdit,
    PageRevisionRow, WorkspaceNodeRow,
)
from folio.workspaces import WorkspaceRow, WorkspaceService
from tests.test_workspaces import credentials, default_path, workspace_client
from tests.db import migrate


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_revision_uuid_migration_backfills_and_keeps_integer_history(database):
    config = migrate(database, "0007")
    engine = build_engine(database)
    owner_id, workspace_id, page_id = uuid4(), uuid4(), uuid4()
    try:
        old = MetaData()
        workspaces = Table(
            "workspaces", old,
            Column("id", Uuid), Column("owner_id", Uuid), Column("name", String), Column("is_default", sa.Boolean),
        )
        nodes = Table(
            "workspace_nodes", old,
            Column("id", Uuid), Column("workspace_id", Uuid), Column("parent_id", Uuid),
            Column("kind", String), Column("title", String), Column("current_revision", Integer),
            Column("trash_entry_id", Uuid),
        )
        revisions = Table(
            "page_revisions", old,
            Column("page_id", Uuid), Column("revision", Integer), Column("blocks", JSON),
            Column("created_at", DateTime(timezone=True)),
        )
        with engine.begin() as connection:
            connection.execute(workspaces.insert().values(
                id=workspace_id, owner_id=owner_id, name="migration test", is_default=True,
            ))
            connection.execute(nodes.insert().values(
                id=page_id, workspace_id=workspace_id, parent_id=None, kind="page",
                title="revision migration", current_revision=2, trash_entry_id=None,
            ))
            connection.execute(revisions.insert(), [
                {"page_id": page_id, "revision": 1, "blocks": [{"text": "one"}]},
                {"page_id": page_id, "revision": 2, "blocks": [{"text": "two"}]},
            ])

        config.attributes["database_url"] = database
        from alembic import command
        command.upgrade(config, "0016")

        assert "revision_id" in {column["name"] for column in inspect(engine).get_columns("page_revisions")}
        with Session(engine) as session:
            rows = session.scalars(
                select(PageRevisionRow).where(PageRevisionRow.page_id == page_id)
                .order_by(PageRevisionRow.revision)
            ).all()
            assert [row.revision for row in rows] == [1, 2]
            assert all(isinstance(row.revision_id, UUID) for row in rows)
            assert len({row.revision_id for row in rows}) == 2
            old_ids = [row.revision_id for row in rows]

        with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
            session.add(PageRevisionRow(
                page_id=page_id, revision=3, revision_id=old_ids[0], blocks=[{"text": "duplicate id"}],
            ))

        service = KnowledgeTreeService(engine)
        first = service.read_exact_revision(owner_id, workspace_id, page_id, old_ids[0])
        assert first == ExactPageRevision(
            page_id=page_id, revision_id=old_ids[0], revision_number=1, blocks=[{"text": "one"}],
        )
        restored = service.restore_page(owner_id, workspace_id, page_id, revision=1, version=2)
        assert restored.version == 3
        assert service.read_exact_revision(owner_id, workspace_id, page_id, old_ids[0]).blocks == [{"text": "one"}]
        latest = service.read_page(owner_id, workspace_id, page_id)
        assert latest.version == 3 and latest.blocks == [{"text": "one"}]
        with pytest.raises(KnowledgeItemNotFound):
            service.read_exact_revision(owner_id, workspace_id, uuid4(), old_ids[0])

        command.downgrade(config, "0007")
        assert "revision_id" not in {column["name"] for column in inspect(engine).get_columns("page_revisions")}
        with engine.connect() as connection:
            assert connection.execute(sa.text("SELECT count(*) FROM page_revisions WHERE revision IN (1, 2, 3)")).scalar_one() == 3
    finally:
        engine.dispose()


def test_context_domain_is_immutable_framework_independent_and_budgeted():
    config = ContextConfig(
        name="研究",
        goal="Goal",
        focus=(FocusSelector(node_id=uuid4(), kind="folder", injection_mode="full"),),
        policies=(SearchPolicy(
            mode_id="research", scope_mode="custom", keyword_enabled=True,
            semantic_enabled=True, selectors=(SourceSelector(node_id=uuid4(), kind="page"),),
        ), *DEFAULT_POLICIES[1:]),
    )
    assert ContextConfig.model_validate_json(config.model_dump_json()) == config
    with pytest.raises(ValueError):
        config.name = "mutated"
    empty_custom_scope = SearchPolicy(
        mode_id="editing", scope_mode="custom", keyword_enabled=True,
        semantic_enabled=False, selectors=(),
    )
    assert empty_custom_scope.selectors == ()
    with pytest.raises(ValueError):
        ContextBudget(model_id="test", max_input_tokens=100, reserved_output_tokens=20,
                      estimated_input_tokens=81, estimator_id="trusted-estimator", trusted=True)
    with pytest.raises(ValueError):
        ContextBudget(model_id="test", max_input_tokens=100, reserved_output_tokens=0,
                      estimated_input_tokens=1, estimator_id="", trusted=False)
    source = __import__("pathlib").Path(__file__).parents[1] / "folio" / "context_domain.py"
    assert "pydantic_ai" not in source.read_text(encoding="utf-8").lower()
    assert "harness" not in source.read_text(encoding="utf-8").lower()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_context_migration_and_opaque_snapshot_does_not_block_page_delete(database):
    migrate(database, "0016")
    engine = build_engine(database)
    owner_id, workspace_id, page_id, context_id = uuid4(), uuid4(), uuid4(), uuid4()
    revision_id, snapshot_id = uuid4(), uuid4()
    try:
        with Session(engine) as session, session.begin():
            workspace = WorkspaceRow(id=workspace_id, owner_id=owner_id, name="ctx test", is_default=True)
            session.add(workspace)
            session.flush()
            session.add(WorkspaceNodeRow(
                id=page_id, workspace_id=workspace_id, parent_id=None, kind="page", title="Page",
                current_revision=1,
            ))
            session.flush()
            session.add(PageRevisionRow(
                page_id=page_id, revision=1, revision_id=revision_id, blocks=[{"text": "body"}],
            ))
            session.flush()
            session.add(ContextRow(
                id=context_id, workspace_id=workspace_id, name="Context", goal="", instructions="",
                config_version=1,
            ))
            session.flush()
            session.add(ContextFocusSourceRow(
                workspace_id=workspace_id, context_id=context_id, node_id=page_id,
                kind="page", injection_mode="full",
            ))
            session.add(ContextSnapshotRow(
                id=snapshot_id, workspace_id=workspace_id, context_id=context_id,
                config_version=1, fingerprint="f" * 64, schema_version=1, status="current", policies={},
            ))
            session.flush()
            session.add(ContextSnapshotPageRow(
                workspace_id=workspace_id, snapshot_id=snapshot_id, page_id=page_id,
                revision_id=revision_id, revision_number=1, title_snapshot="Page",
            ))
            session.add(ContextCurrentSnapshotRow(
                workspace_id=workspace_id, context_id=context_id, snapshot_id=snapshot_id,
            ))

        inspector = inspect(engine)
        context_tables = [name for name in inspector.get_table_names() if name.startswith("context_")]
        assert len(context_tables) == 8
        assert all(
            not any(fk["referred_table"] in {"workspace_nodes", "page_revisions"}
                    for fk in inspector.get_foreign_keys(table))
            for table in context_tables
        )

        with Session(engine) as session, session.begin():
            session.delete(session.get_one(WorkspaceNodeRow, page_id))
        with Session(engine) as session:
            member = session.get(ContextSnapshotPageRow, (snapshot_id, page_id))
            revision = session.get(PageRevisionRow, (page_id, 1))
            assert member is not None and member.revision_id == revision_id
            assert revision is None
    finally:
        engine.dispose()






def test_consistency_retry_is_bounded_and_only_retries_transient_database_errors():
    attempts = 0

    class LockedDatabase(Exception):
        sqlite_errorcode = 5

    @_retry_consistency
    def transient():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise sa.exc.OperationalError("query", {}, LockedDatabase("database is locked"))
        return "ok"

    assert transient() == "ok"
    assert attempts == 2

    attempts = 0

    @_retry_consistency
    def permanently_locked():
        nonlocal attempts
        attempts += 1
        raise sa.exc.OperationalError("query", {}, LockedDatabase("database is locked"))

    with pytest.raises(Exception) as error:
        permanently_locked()
    assert type(error.value).__name__ == "ContextConsistencyUnavailable"
    assert attempts == 2






@pytest.mark.parametrize("mutation", ["save", "create", "move", "delete"])
@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_snapshot_refresh_serializes_with_knowledge_mutations(database, mutation):
    migrate(database, "0016")
    auth = LocalWorkspaceAuth(uuid4(), "ctx-race-token")
    engine = build_engine(database)
    # This test intentionally exercises the pre-V2 Context tables at revision
    # 0016 while running current Knowledge deletion code. Bring the Proposal
    # table up to the current nullable citation-column shape used by the
    # deletion cleanup; the Context migration history remains untouched.
    proposal_columns = {column["name"] for column in inspect(engine).get_columns("proposals")}
    if "candidate_document_citations" not in proposal_columns:
        with engine.begin() as connection:
            connection.execute(sa.text(
                "ALTER TABLE proposals ADD COLUMN candidate_document_citations JSON"
            ))
    tree = KnowledgeTreeService(engine)
    service = ContextApplicationService(engine)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    parent = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="folder", title="Included"))
    other = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="folder", title="Other"))
    page = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Pinned", parent_id=parent.id))
    context = service.create_context(auth.owner_id, workspace.id, ContextCreate(name="Race"))
    configured = service.update_context(auth.owner_id, workspace.id, context.id, context.config_version,
        ContextConfig(name="Race", focus=(), policies=(
            SearchPolicy(mode_id="research", scope_mode="custom", keyword_enabled=True, semantic_enabled=True,
                         selectors=(SourceSelector(node_id=parent.id, kind="folder"),)),
            SearchPolicy(mode_id="editing", scope_mode="disabled", keyword_enabled=True, semantic_enabled=False),
            SearchPolicy(mode_id="curator", scope_mode="disabled", keyword_enabled=True, semantic_enabled=True),
        )))
    preview = service.preview_refresh(auth.owner_id, workspace.id, context.id)
    started_resolve, release_resolve, writer_started, writer_finished = Event(), Event(), Event(), Event()
    original_resolve = service._resolve

    def blocked_after_consistent_read(session, row):
        resolved = original_resolve(session, row)
        if not started_resolve.is_set():
            started_resolve.set()
            if not release_resolve.wait(10):
                raise TimeoutError("test did not release snapshot transaction")
        return resolved

    service._resolve = blocked_after_consistent_read  # type: ignore[method-assign]
    failures: list[BaseException] = []

    def refresh():
        try:
            service.refresh(auth.owner_id, workspace.id, context.id,
                            preview.expected_config_version, preview.fingerprint or "")
        except BaseException as error:
            failures.append(error)

    def mutate():
        writer_started.set()
        try:
            if mutation == "save":
                tree.save_page(auth.owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
                    "id": "p2", "type": "paragraph", "props": {},
                    "content": [{"type": "text", "text": "changed"}], "children": [],
                }]))
            elif mutation == "create":
                tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="Added", parent_id=parent.id))
            elif mutation == "move":
                tree.patch_node(auth.owner_id, workspace.id, page.id, NodePatch(parent_id=other.id))
            else:
                delete_preview = tree.preview_delete(auth.owner_id, workspace.id, page.id, "keep-children")
                tree.delete_node(auth.owner_id, workspace.id, page.id, confirmation=delete_preview.confirmation)
                empty_preview = tree.preview_empty_trash(auth.owner_id, workspace.id)
                tree.empty_trash(auth.owner_id, workspace.id, empty_preview.confirmation)
        except BaseException as error:
            failures.append(error)
        finally:
            writer_finished.set()

    refresh_thread = Thread(target=refresh, daemon=True)
    writer_thread = Thread(target=mutate, daemon=True)
    refresh_thread.start()
    assert started_resolve.wait(10)
    writer_thread.start()
    assert writer_started.wait(2)
    # The snapshot transaction has already resolved all KB rows and holds the RET-01 Workspace barrier.
    assert not writer_finished.wait(0.1)
    release_resolve.set()
    refresh_thread.join(10)
    writer_thread.join(10)
    service._resolve = original_resolve  # type: ignore[method-assign]
    assert not refresh_thread.is_alive() and not writer_thread.is_alive()
    assert not failures, failures
    assert writer_finished.is_set()
    freshness = service.freshness(auth.owner_id, workspace.id, context.id)
    if mutation == "save":
        assert tree.read_page(auth.owner_id, workspace.id, page.id).version == 2
        frozen_after = service.current_run_snapshot(ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id), context.id)
        assert frozen_after.snapshot.pages[0].revision_number == 1, frozen_after.snapshot.pages
        with Session(engine) as session:
            current_revision_id = session.scalar(select(PageRevisionRow.revision_id).where(
                PageRevisionRow.page_id == page.id, PageRevisionRow.revision == 2,
            ))
        assert current_revision_id != frozen_after.snapshot.pages[0].revision_id
        assert any(page.id in scope.page_ids for scope in frozen_after.scopes)
        with service._uow(auth.owner_id, workspace.id, consistent=True, context_id=context.id) as session:
            context_row = session.get_one(ContextRow, context.id)
            resolved_now = service._resolve(session, context_row)
            current_snapshot = service._snapshot_view(session, context_row)
            assert resolved_now.pages[page.id].revision_id == current_revision_id
            assert current_snapshot.fingerprint != _fingerprint(service._fingerprint_data(context_row, resolved_now))
        assert service.freshness(auth.owner_id, workspace.id, context.id).status == "stale"
    assert freshness.status == "stale", {"mutation": mutation, "freshness": freshness, "pages": frozen_after.snapshot.pages if mutation == "save" else None}
    engine.dispose()
