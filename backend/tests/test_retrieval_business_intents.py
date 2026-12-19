import json
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from folio.knowledge_tree import (
    KnowledgeTreeService, NodeCreate, NodePatch, PageEdit, PageRevisionRow, WorkspaceNodeRow,
)
from folio.retrieval_config import PROFILE_KEY
from folio.retrieval_models import IndexJob, PageIndexState
from folio.workspaces import WorkspaceService
from folio.markdown_import import PreviewRequest, apply_import, prepare_import
from folio.markdown_sources import parse_files
from folio.workspace_tags import PageTagRow, TagName
from tests.db import migrate
from tests.test_page_versions import make_blocks


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_page_create_save_rename_trash_restore_record_current_intents(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "a" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="First"))
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.desired_revision, state.lifecycle_seq, state.intent_seq) == (1, 1, 1)
        assert session.scalar(select(IndexJob.status).where(
            IndexJob.page_id == page.id, IndexJob.status.in_(("queued", "running", "retry_wait")),
        )) == "queued"

    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("second")))
    tree.patch_node(owner, workspace.id, page.id, NodePatch(title="Renamed"))
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.desired_revision, state.lifecycle_seq, state.intent_seq) == (2, 1, 3)
        assert session.scalar(select(IndexJob.status).where(
            IndexJob.page_id == page.id, IndexJob.status.in_(("queued", "running", "retry_wait")),
        )) == "queued"

    entry = tree.preview_delete(owner, workspace.id, page.id, "keep-children")
    tree.delete_node(owner, workspace.id, page.id, confirmation=entry.confirmation)
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert state.active_generation_id is None
        assert (state.lifecycle_seq, state.intent_seq) == (2, 4)
    trashed = tree.list_trash(owner, workspace.id)[0]
    tree.restore_trash(owner, workspace.id, trashed.id)
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.desired_revision, state.lifecycle_seq, state.intent_seq) == (2, 3, 5)
        assert session.scalar(select(IndexJob.status).where(
            IndexJob.page_id == page.id, IndexJob.status.in_(("queued", "running", "retry_wait")),
        )) == "queued"
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_index_intent_failure_rolls_back_page_revision(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "b" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Atomic"))

    def fail(*_args, **_kwargs):
        raise RuntimeError("injected intent failure")

    from folio.retrieval_store import IndexStore
    monkeypatch.setattr(IndexStore, "record_intent", fail)
    with pytest.raises(RuntimeError, match="injected"):
        tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("must roll back")))

    with Session(engine) as session:
        node = session.get(WorkspaceNodeRow, page.id)
        assert node.current_revision == 1
        assert session.get(PageRevisionRow, (page.id, 2)) is None
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_revision_restore_metadata_only_changes_and_lifecycle_jobs(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "c" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(owner, workspace.id, NodeCreate(kind="folder", title="Folder"))
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Page", parent_id=folder.id))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("second revision")))
    tree.restore_page(owner, workspace.id, page.id, revision=1, version=2)
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.desired_revision, state.intent_seq) == (3, 3)
        original_job_count = session.scalar(select(func.count()).select_from(IndexJob).where(
            IndexJob.page_id == page.id,
        ))

    tag = tree.write_tag(owner, workspace.id, TagName.model_validate({"name": "Topic"}))
    tree.set_page_tag(owner, workspace.id, page.id, tag.id, True)
    tree.patch_node(owner, workspace.id, page.id, NodePatch(parent_id=None))
    tree.patch_node(owner, workspace.id, folder.id, NodePatch(title="Folder renamed"))
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(IndexJob).where(
            IndexJob.page_id == page.id,
        )) == original_job_count
        assert session.get(PageTagRow, (workspace.id, page.id, tag.id)) is not None
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_markdown_apply_creates_one_intent_per_new_page(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "d" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    service = KnowledgeTreeService(engine)
    package = parse_files(json.dumps({"files": [
        {"name": "A.md", "content": "# A\n\nAlpha text."},
        {"name": "B.md", "content": "# B\n\nBeta text."},
    ]}).encode())
    request = PreviewRequest.model_validate({"source_id": uuid4(), "documents": [
        {"path": "A.md", "blocks": make_blocks("Alpha text")},
        {"path": "B.md", "blocks": make_blocks("Beta text")},
    ]})
    prepared = prepare_import(service, owner, workspace.id, request, package)
    result = apply_import(service, owner, workspace.id, prepared)
    page_ids = [row["id"] for row in result["created"] if row["kind"] == "page"]
    assert len(page_ids) == 2
    with Session(engine) as session:
        states = session.scalars(select(PageIndexState).where(PageIndexState.page_id.in_(page_ids))).all()
        jobs = session.scalars(select(IndexJob).where(IndexJob.page_id.in_(page_ids),
            IndexJob.kind == "index")).all()
        assert len(states) == len(jobs) == 2
        assert all(job.status == "queued" for job in jobs)
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_subtree_trash_restore_and_permanent_delete_preserve_transactional_index_lifecycle(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "e" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    parent = tree.create_node(owner, workspace.id, NodeCreate(kind="folder", title="Parent"))
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Child", parent_id=parent.id))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("body")))

    preview = tree.preview_delete(owner, workspace.id, parent.id, "subtree")
    tree.delete_node(owner, workspace.id, parent.id, mode="subtree", confirmation=preview.confirmation)
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.lifecycle_seq, state.active_generation_id) == (2, None)
    entry = tree.list_trash(owner, workspace.id)[0]
    tree.restore_trash(owner, workspace.id, entry.id)
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, PROFILE_KEY))
        assert (state.lifecycle_seq, state.desired_revision) == (3, 2)
        assert session.scalar(select(IndexJob.status).where(
            IndexJob.page_id == page.id, IndexJob.status == "queued",
        )) == "queued"

    leaf_preview = tree.preview_delete(owner, workspace.id, page.id, "keep-children")
    tree.delete_node(owner, workspace.id, page.id, confirmation=leaf_preview.confirmation)
    empty = tree.preview_empty_trash(owner, workspace.id)
    tree.empty_trash(owner, workspace.id, empty.confirmation)
    with Session(engine) as session:
        assert session.get(WorkspaceNodeRow, page.id) is None
        assert session.get(PageRevisionRow, (page.id, 1)) is None
        cleanup = session.scalar(select(IndexJob).where(
            IndexJob.workspace_id == workspace.id, IndexJob.page_id == page.id,
            IndexJob.kind == "cleanup", IndexJob.profile_key.is_(None),
        ))
        assert cleanup is not None and cleanup.status == "queued"
    engine.dispose()
