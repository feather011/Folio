from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
from folio.retrieval_config import PROFILE_KEY
from folio.retrieval_models import IndexGeneration, IndexJob, PageIndexState
from folio.retrieval_store import IndexStore
from folio.retrieval_worker import RetrievalWorker
from folio.workspaces import WorkspaceService
from tests.db import migrate


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_retention_prunes_old_success_but_keeps_current_failure(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "2" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    success_page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Succeeded"))
    active_page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Active"))
    failed_page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Failed"))
    with Session(engine) as session, session.begin():
        success = session.scalar(select(IndexJob).where(IndexJob.page_id == success_page.id))
        active_job = session.scalar(select(IndexJob).where(IndexJob.page_id == active_page.id))
        failed = session.scalar(select(IndexJob).where(IndexJob.page_id == failed_page.id))
        now = IndexStore(session)._now()
        old = now - timedelta(days=100)
        state = session.get(PageIndexState, (workspace.id, success_page.id, PROFILE_KEY))
        success.status, success.finished_at, success.fence = "succeeded", old, 1
        retired = IndexGeneration(
            id=uuid4(), workspace_id=workspace.id, page_id=success_page.id, profile_key=PROFILE_KEY,
            job_id=success.id, claim_fence=1, revision=state.desired_revision, lifecycle_seq=state.lifecycle_seq,
            intent_seq=state.intent_seq, title_hash=state.desired_title_hash,
            config_fingerprint=state.config_fingerprint, input_fingerprint=state.desired_input_fingerprint,
            status="retired", chunk_count=0, manifest_digest="a" * 64,
            finished_at=old, purged_at=now - timedelta(days=31),
        )
        session.add(retired)
        active_state = session.get(PageIndexState, (workspace.id, active_page.id, PROFILE_KEY))
        active_job.status, active_job.finished_at, active_job.fence = "succeeded", old, 1
        active = IndexGeneration(
            id=uuid4(), workspace_id=workspace.id, page_id=active_page.id, profile_key=PROFILE_KEY,
            job_id=active_job.id, claim_fence=1, revision=active_state.desired_revision,
            lifecycle_seq=active_state.lifecycle_seq, intent_seq=active_state.intent_seq,
            title_hash=active_state.desired_title_hash, config_fingerprint=active_state.config_fingerprint,
            input_fingerprint=active_state.desired_input_fingerprint, status="active", chunk_count=0,
            manifest_digest="b" * 64,
        )
        session.add(active)
        session.flush()
        active_state.active_generation_id = active.id
        failed.status, failed.finished_at = "failed", old
    with Session(engine) as session, session.begin():
        counts = IndexStore(session).retain_metadata()
    with Session(engine) as session:
        assert counts["jobs_removed"] == 2
        assert session.scalar(select(IndexJob.id).where(IndexJob.page_id == success_page.id)) is None
        assert session.scalar(select(IndexJob.status).where(IndexJob.page_id == failed_page.id)) == "failed"
        assert session.scalar(select(IndexGeneration.status).where(IndexGeneration.page_id == success_page.id)) is None
        assert session.scalar(select(IndexGeneration.status).where(IndexGeneration.page_id == active_page.id)) == "active"
        assert session.scalar(select(IndexJob.id).where(IndexJob.page_id == active_page.id)) is None
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_permanent_delete_tombstone_is_retained_then_safely_pruned(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Gone"))
    trash = tree.preview_delete(owner, workspace.id, page.id, "keep-children")
    tree.delete_node(owner, workspace.id, page.id, confirmation=trash.confirmation)
    purge = tree.preview_empty_trash(owner, workspace.id)
    tree.empty_trash(owner, workspace.id, purge.confirmation)
    worker = RetrievalWorker(engine, provider_factory=lambda _profile: None)
    assert worker.run_once() == "cleanup_succeeded"
    with Session(engine) as session, session.begin():
        tombstone = session.scalar(select(IndexJob).where(
            IndexJob.workspace_id == workspace.id, IndexJob.page_id == page.id,
            IndexJob.kind == "cleanup", IndexJob.profile_key.is_(None),
        ))
        assert tombstone is not None and tombstone.status == "succeeded"
        tombstone.finished_at = IndexStore(session)._now() - timedelta(days=8)
    with Session(engine) as session, session.begin():
        counts = IndexStore(session).retain_metadata()
        assert counts["tombstones_removed"] == 1
    with Session(engine) as session:
        assert session.scalar(select(IndexJob.id).where(
            IndexJob.workspace_id == workspace.id, IndexJob.page_id == page.id,
            IndexJob.kind == "cleanup", IndexJob.profile_key.is_(None),
        )) is None
    engine.dispose()
