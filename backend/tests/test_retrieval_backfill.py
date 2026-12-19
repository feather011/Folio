from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
from folio.retrieval_backfill import backfill_page_indexes
from folio.retrieval_models import IndexJob, PageIndexState
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_page_versions import make_blocks


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_backfill_is_restartable_and_deduplicates_current_page_intents(database, monkeypatch):
    monkeypatch.delenv("FOLIO_RETRIEVAL_MODEL_DIGEST", raising=False)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    pages = [tree.create_node(owner, workspace.id, NodeCreate(kind="page", title=f"Page {n}")) for n in range(3)]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(PageIndexState)) == 0

    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "f" * 64)
    cursors = []
    cursor = None
    while True:
        batch = backfill_page_indexes(engine, batch_size=2, after_page_id=cursor, workspace_id=workspace.id)
        if not batch.pages_seen:
            break
        cursor = batch.next_after_page_id
        cursors.append(cursor)
    assert len(cursors) == 2
    first_sweep_cursor = cursors[-1]

    # A complete replay must not create additional jobs or alter saved history.
    cursor = None
    while True:
        batch = backfill_page_indexes(engine, batch_size=2, after_page_id=cursor, workspace_id=workspace.id)
        if not batch.pages_seen:
            break
        cursor = batch.next_after_page_id

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(PageIndexState)) == 3
        assert session.scalar(select(func.count()).select_from(IndexJob).where(IndexJob.kind == "index")) == 3
        assert all(session.get(PageIndexState, (workspace.id, page.id, "qwen3-embedding-0.6b:1024:folio-v1"))
                   for page in pages)
    engine.dispose()
