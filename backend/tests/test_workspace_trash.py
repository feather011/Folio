from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from alembic import command
from sqlalchemy import MetaData, Table, Uuid, event, select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, PageRevisionRow
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import stored_nodes, tree
from tests.test_workspaces import credentials, default_path, workspace_client


def preview(client, nodes, node, headers, mode="keep-children"):
    response = client.get(f"{nodes}/{node['id']}/trash-preview", params={"mode": mode}, headers=headers)
    assert response.status_code == 200
    return response.json()


def archive(client, nodes, node, headers, mode="keep-children"):
    scope = preview(client, nodes, node, headers, mode)
    response = client.delete(f"{nodes}/{node['id']}", params={
        "mode": mode, "confirmation": scope["confirmation"],
    }, headers=headers)
    assert response.status_code == 204
    return scope


def test_trash_migration_preserves_existing_tree_revisions_and_demo(database):
    migrate(database, "0003")
    engine = build_engine(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    workspace, folder, page = uuid4(), uuid4(), uuid4()
    base = f"/api/workspaces/{workspace}"
    try:
        metadata = MetaData()
        with engine.begin() as connection:
            workspaces = Table("workspaces", metadata, autoload_with=connection)
            nodes = Table("workspace_nodes", metadata, autoload_with=connection)
            revisions = Table("page_revisions", metadata, autoload_with=connection)
            demo = Table("demo_notes", metadata, autoload_with=connection)
            for column in (workspaces.c.id, workspaces.c.owner_id, nodes.c.id, nodes.c.workspace_id,
                           nodes.c.parent_id, revisions.c.page_id):
                column.type = Uuid()
            connection.execute(workspaces.insert().values(id=workspace, owner_id=auth.owner_id, name="现有工作区", is_default=True))
            connection.execute(nodes.insert(), [
                {"id": folder, "workspace_id": workspace, "parent_id": None, "kind": "folder", "title": "既有资料", "current_revision": None},
                {"id": page, "workspace_id": workspace, "parent_id": folder, "kind": "page", "title": "既有笔记", "current_revision": 2},
            ])
            connection.execute(revisions.insert(), [
                {"page_id": page, "revision": 1, "blocks": make_blocks("旧版")},
                {"page_id": page, "revision": 2, "blocks": make_blocks("新版")},
            ])
            connection.execute(demo.update().where(demo.c.id == "sample").values(version=2, blocks=make_blocks("已有 Demo")))
            demo_before = connection.execute(select(demo)).mappings().one()
        config = migrate(database, "0016")
        with workspace_client(database, auth) as client:
            assert client.post(default_path, headers=headers).json()["id"] == str(workspace)
            assert stored_nodes(client, base + "/nodes", headers)[str(page)]["parent_id"] == str(folder)
            assert client.get(f"{base}/pages/{page}/revisions/2", headers=headers).json()["blocks"] == make_blocks("新版")
            assert client.get(base + "/trash", headers=headers).json() == []
        with engine.connect() as connection:
            assert connection.execute(select(demo)).mappings().one() == demo_before
        command.downgrade(config, "0003")
        with engine.connect() as connection:
            assert connection.execute(select(revisions.c.revision).where(
                revisions.c.page_id == page,
            ).order_by(revisions.c.revision)).scalars().all() == [1, 2]
    finally:
        engine.dispose()


def test_keep_children_and_restore_only_the_original_node(tree):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    container = create_node(client, nodes, headers, "folder", "父目录")
    root = create_node(client, nodes, headers, "page", "待归档", container["id"])
    child = create_node(client, nodes, headers, "page", "重名", root["id"])
    grandchild = create_node(client, nodes, headers, "page", "子页面", child["id"])
    stays = create_node(client, nodes, headers, "page", "重名", container["id"])
    scope = archive(client, nodes, root, headers)
    assert (scope["node_count"], scope["page_count"], scope["promoted_count"], scope["destination_title"]) == (1, 1, 1, "父目录")
    assert stored_nodes(client, nodes, headers) == {item["id"]: item for item in (
        container, {**child, "parent_id": container["id"]}, grandchild, stays,
    )}
    items = client.get(base + "/trash", headers=headers).json()
    assert len(items) == 1 and items[0]["node_id"] == root["id"] and items[0]["node_count"] == 1
    assert client.patch(f"{nodes}/{child['id']}", headers=headers, json={"parent_id": None}).status_code == 200
    restored = client.post(f"{base}/trash/{items[0]['id']}/restore", headers=headers)
    assert restored.status_code == 200 and restored.json() == root
    assert stored_nodes(client, nodes, headers)[child["id"]]["parent_id"] is None
    assert client.get(base + "/trash", headers=headers).json() == []


def test_subtree_restores_to_root_if_parent_is_in_trash(tree):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "父级")
    branch = create_node(client, nodes, headers, "folder", "归档分支", folder["id"])
    page = create_node(client, nodes, headers, "page", "内容", branch["id"])
    page_path = f"{base}/pages/{page['id']}"
    assert client.put(page_path, headers=headers, json={"blocks": make_blocks("已保存"), "version": 1}).status_code == 200
    history = client.get(page_path + "/revisions", headers=headers).json()
    scope = archive(client, nodes, branch, headers, "subtree")
    assert (scope["node_count"], scope["page_count"], scope["promoted_count"]) == (2, 1, 0)
    assert client.get(page_path, headers=headers).status_code == 404
    assert client.get(page_path + "/revisions/1", headers=headers).status_code == 404
    assert client.put(page_path, headers=headers, json={"blocks": make_blocks("不可写"), "version": 2}).status_code == 404
    assert client.post(nodes, headers=headers, json={"kind": "page", "title": "不可创建", "parent_id": branch["id"]}).status_code == 404
    assert client.patch(f"{nodes}/{folder['id']}", headers=headers, json={"parent_id": branch["id"]}).status_code == 404

    entry = client.get(base + "/trash", headers=headers).json()[0]
    assert entry["node_id"] == branch["id"] and entry["node_count"] == 2
    restored = client.post(f"{base}/trash/{entry['id']}/restore", headers=headers)
    assert restored.json() == branch
    archive(client, nodes, branch, headers, "subtree")
    archive(client, nodes, folder, headers)
    entry = next(item for item in client.get(base + "/trash", headers=headers).json() if item["node_id"] == branch["id"])
    restored = client.post(f"{base}/trash/{entry['id']}/restore", headers=headers)
    assert restored.json() == {**branch, "parent_id": None}
    assert stored_nodes(client, nodes, headers)[page["id"]] == page
    assert client.get(page_path + "/revisions", headers=headers).json() == history
    assert client.get(page_path, headers=headers).json()["blocks"] == make_blocks("已保存")


def test_changed_delete_and_empty_scopes_require_confirmation(tree, database):
    client, auth, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "分支")
    keep = create_node(client, nodes, headers, "page", "保留")
    scope = preview(client, nodes, folder, headers, "subtree")
    with workspace_client(database, auth) as another:
        page = create_node(another, nodes, headers, "page", "后来加入", folder["id"])
        denied = client.delete(f"{nodes}/{folder['id']}", params={
            "mode": "subtree", "confirmation": scope["confirmation"],
        }, headers=headers)
        assert denied.status_code == 409
        assert set(stored_nodes(client, nodes, headers)) == {folder["id"], page["id"], keep["id"]}
        archive(client, nodes, folder, headers, "subtree")
        purge = client.get(base + "/trash/empty-preview", headers=headers).json()
        extra = create_node(another, nodes, headers, "page", "后来删除")
        archive(another, nodes, extra, headers)
        assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": purge["confirmation"]}).status_code == 409
        assert len(client.get(base + "/trash", headers=headers).json()) == 2
    fresh = client.get(base + "/trash/empty-preview", headers=headers).json()
    assert (fresh["node_count"], fresh["page_count"]) == (3, 2)
    assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": fresh["confirmation"]}).status_code == 204
    assert client.get(base + "/trash", headers=headers).json() == []
    assert stored_nodes(client, nodes, headers) == {keep["id"]: keep}
    engine = build_engine(database)
    try:
        with Session(engine) as session:
            assert session.scalars(select(PageRevisionRow.page_id)).all() == [UUID(keep["id"])]
    finally:
        engine.dispose()


def test_trash_visibility_and_writes_are_workspace_scoped(tree, database):
    client, auth, headers, base = tree
    nodes = base + "/nodes"
    leaf = create_node(client, nodes, headers, "page", "私有页面")
    archive(client, nodes, leaf, headers)
    entry = client.get(base + "/trash", headers=headers).json()[0]
    purge = client.get(base + "/trash/empty-preview", headers=headers).json()
    sibling = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=sibling, owner_id=auth.owner_id, name="独立 Workspace"))
    finally:
        engine.dispose()
    stranger = LocalWorkspaceAuth(uuid4(), token_hex(32))
    other_headers = credentials(stranger)
    with workspace_client(database, stranger) as other:
        assert client.get(base + "/trash").status_code == 401
        assert client.get(base + "/trash/empty-preview", headers={"Authorization": "Bearer invalid"}).status_code == 401
        assert other.get(base + "/trash", headers=other_headers).status_code == 404
        assert other.get(f"{nodes}/{leaf['id']}/trash-preview", headers=other_headers).status_code == 404
        assert other.post(f"{base}/trash/{entry['id']}/restore", headers=other_headers).status_code == 404
        assert other.post(base + "/trash/empty", headers=other_headers, json={"confirmation": purge["confirmation"]}).status_code == 404
    assert client.post(f"/api/workspaces/{sibling}/trash/{entry['id']}/restore", headers=headers).status_code == 404
    assert client.post(f"/api/workspaces/{sibling}/trash/empty", headers=headers, json={"confirmation": purge["confirmation"]}).status_code == 409
    assert client.get(base + "/trash", headers=headers).json() == [entry]


def test_archive_restore_and_purge_roll_back_after_sql_write(tree, database):
    client, auth, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "待回滚")
    child = create_node(client, nodes, headers, "page", "版本", folder["id"])
    workspace = UUID(base.rsplit("/", 1)[1])
    engine = build_engine(database)
    service = KnowledgeTreeService(engine)

    @event.listens_for(engine, "after_cursor_execute")
    def fail_after_structure_write(_conn, _cur, statement, _params, _ctx, _many):
        if statement.startswith(("UPDATE workspace_nodes SET trash_entry_id", "DELETE FROM workspace_nodes")):
            raise RuntimeError("forced trash write failure")

    try:
        scope = preview(client, nodes, folder, headers)
        with pytest.raises(RuntimeError, match="forced trash write failure"):
            service.delete_node(auth.owner_id, workspace, UUID(folder["id"]), "keep-children", scope["confirmation"])
        assert stored_nodes(client, nodes, headers) == {item["id"]: item for item in (folder, child)}
        assert client.get(base + "/trash", headers=headers).json() == []
        archive(client, nodes, folder, headers, "subtree")
        entry = client.get(base + "/trash", headers=headers).json()[0]
        with pytest.raises(RuntimeError, match="forced trash write failure"):
            service.restore_trash(auth.owner_id, workspace, UUID(entry["id"]))
        scope = client.get(base + "/trash/empty-preview", headers=headers).json()
        with pytest.raises(RuntimeError, match="forced trash write failure"):
            service.empty_trash(auth.owner_id, workspace, scope["confirmation"])
        assert client.get(base + "/trash", headers=headers).json() == [entry]
        assert stored_nodes(client, nodes, headers) == {}
        assert client.post(f"{base}/trash/{entry['id']}/restore", headers=headers).status_code == 200
        assert client.get(f"{base}/pages/{child['id']}/revisions/1", headers=headers).status_code == 200
    finally:
        engine.dispose()
