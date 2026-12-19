from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from folio.curator_relationships import CuratorRelationshipService
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, NodePatch
from folio.page_links import PageLinkRow
from folio.workspace_tags import TagName
from tests.test_agent_run_admission import run_admission_db  # noqa: F401


def test_relationship_map_shows_only_current_stored_links_tags_and_paths(run_admission_db):
    engine, actor, *_ = run_admission_db
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="folder", title="Original"))
    first = tree.create_node(actor.owner_id, actor.workspace_id,
                             NodeCreate(kind="page", title="First", parent_id=folder.id))
    second = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="page", title="Second", parent_id=folder.id))
    trashed = tree.create_node(actor.owner_id, actor.workspace_id,
                               NodeCreate(kind="page", title="Trashed"))
    tag = tree.write_tag(actor.owner_id, actor.workspace_id, TagName(name="shared topic"))
    for page in (first, second):
        tree.set_page_tag(actor.owner_id, actor.workspace_id, page.id, tag.id, True)
    with Session(engine) as db, db.begin():
        db.add(PageLinkRow(workspace_id=actor.workspace_id, source_page_id=first.id,
                           target_page_id=second.id))
        db.add(PageLinkRow(workspace_id=actor.workspace_id, source_page_id=first.id,
                           target_page_id=trashed.id))
    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, trashed.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, trashed.id, "subtree", preview.confirmation)
    tree.patch_node(actor.owner_id, actor.workspace_id, folder.id, NodePatch(title="Renamed"))
    tree.patch_node(actor.owner_id, actor.workspace_id, second.id, NodePatch(parent_id=None))

    result = CuratorRelationshipService(engine).read(actor.owner_id, actor.workspace_id)
    by_id = {item.page_id: item for item in result.pages}
    assert set(by_id) == {first.id, second.id}
    assert by_id[first.id].path == ("Renamed",)
    assert by_id[second.id].path == ()
    assert by_id[first.id].revision_id
    assert [(item.source_page_id, item.target_page_id) for item in result.stored_links] == [(first.id, second.id)]
    assert [(item.source_page_id, item.count) for item in result.unavailable_links] == [(first.id, 1)]
    assert not hasattr(result.unavailable_links[0], "target_page_id")
    assert len(result.shared_tags) == 1
    assert result.shared_tags[0].tag_name == "shared topic"
    assert set(result.shared_tags[0].page_ids) == {first.id, second.id}
    assert result.partial is False


def test_relationship_map_rejects_another_owners_workspace(run_admission_db):
    engine, actor, *_ = run_admission_db
    with pytest.raises(HTTPException) as error:
        CuratorRelationshipService(engine).read(uuid4(), actor.workspace_id)
    assert error.value.status_code == 404


def test_relationship_map_reports_page_limit_as_partial(database):
    from sqlalchemy import create_engine
    from tests.db import migrate
    from folio.workspaces import WorkspaceService
    from folio.knowledge_tree import WorkspaceNodeRow

    migrate(database, "head")
    engine = create_engine(database)
    try:
        owner = uuid4()
        workspace = WorkspaceService(engine).ensure_default(owner)
        with Session(engine) as db, db.begin():
            db.add_all(WorkspaceNodeRow(
                id=uuid4(), workspace_id=workspace.id, parent_id=None, kind="page", title=f"P{i}",
                current_revision=1,
            ) for i in range(501))
            db.flush()
            from folio.knowledge_tree import PageRevisionRow
            db.add_all(PageRevisionRow(page_id=node.id, revision=1, blocks=[])
                       for node in db.query(WorkspaceNodeRow).filter_by(workspace_id=workspace.id).all())
        result = CuratorRelationshipService(engine).read(owner, workspace.id)
        assert len(result.pages) == 500
        assert result.partial is True
    finally:
        engine.dispose()
