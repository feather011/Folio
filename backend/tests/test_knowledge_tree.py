from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from alembic import command
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import WorkspaceNodeRow
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_workspaces import credentials, default_path, workspace_client


def create_node(client, nodes, headers, kind, title, parent=None):
    response = client.post(nodes, headers=headers, json={
        "kind": kind, "title": title, "parent_id": parent,
    })
    assert response.status_code == 201
    return response.json()


def test_create_hierarchy_rename_by_id_and_open_page(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        workspace = client.post(default_path, headers=headers).json()
        base = f"/api/workspaces/{workspace['id']}"
        nodes = f"{base}/nodes"
        assert client.get(nodes, headers=headers).json() == []
        folder = create_node(client, nodes, headers, "folder", "知识资料")
        root_page = create_node(client, nodes, headers, "page", "根页面")
        inner_folder = create_node(client, nodes, headers, "folder", "子文件夹", folder["id"])
        first = create_node(client, nodes, headers, "page", "同名页面", folder["id"])
        second = create_node(client, nodes, headers, "page", "同名页面", folder["id"])
        child = create_node(client, nodes, headers, "page", "子页面", first["id"])
        assert first["id"] != second["id"]

        first_page = f"{base}/pages/{first['id']}"
        before = client.get(first_page, headers=headers).json()
        assert before["id"] == first["id"] and before["version"] == 1
        assert [(block["type"], block["content"]) for block in before["blocks"]] == [("paragraph", [])]
        assert client.get(f"{base}/pages/{folder['id']}", headers=headers).status_code == 404

        for item, title in ((first, "改名后的页面"), (folder, "改名后的文件夹")):
            response = client.patch(f"{nodes}/{item['id']}", headers=headers, json={"title": title})
            assert response.status_code == 200
            assert response.json() == {**item, "title": title}
        assert client.get(first_page, headers=headers).json() == {**before, "title": "改名后的页面"}

    with workspace_client(database, auth) as reopened:
        stored = {node["id"]: node for node in reopened.get(nodes, headers=headers).json()}
        assert stored == {node["id"]: node for node in (
            {**folder, "title": "改名后的文件夹"}, root_page, inner_folder,
            {**first, "title": "改名后的页面"}, second, child,
        )}


def test_reject_invalid_title_parent_and_cross_owner_access(database):
    migrate(database)
    first = LocalWorkspaceAuth(uuid4(), token_hex(32))
    second = LocalWorkspaceAuth(uuid4(), token_hex(32))
    own_headers = credentials(first)
    other_headers = credentials(second)
    body = {"kind": "folder", "title": "一个文件夹"}
    with workspace_client(database, first) as own, workspace_client(database, second) as other:
        own_id = own.post(default_path, headers=own_headers).json()["id"]
        other_id = other.post(default_path, headers=other_headers).json()["id"]
        base = f"/api/workspaces/{own_id}"
        other_base = f"/api/workspaces/{other_id}"
        nodes = f"{base}/nodes"
        other_nodes = f"{other_base}/nodes"
        page = create_node(own, nodes, own_headers, "page", "自有页面")
        other_page = create_node(other, other_nodes, other_headers, "page", "其他所有者页面")
        for bad_title in ("   ", "a" * 121, "bad\0title"):
            assert own.post(nodes, headers=own_headers, json={**body, "title": bad_title}).status_code == 422
            assert own.patch(f"{nodes}/{page['id']}", headers=own_headers, json={"title": bad_title}).status_code == 422
        assert own.post(nodes, headers=own_headers, json={**body, "parent_id": page["id"]}).status_code == 409
        assert own.post(nodes, headers=own_headers, json={**body, "parent_id": str(uuid4())}).status_code == 404
        assert own.post(nodes, headers=own_headers, json={**body, "parent_id": other_page["id"]}).status_code == 404
        assert own.post(nodes, headers=own_headers, json={**body, "owner_id": str(second.owner_id)}).status_code == 422
        assert own.patch(f"{nodes}/{page['id']}", headers=own_headers, json={"title": "未发生", "parent_id": None}).status_code == 422

        assert own.get(nodes).status_code == 401
        assert own.post(nodes, json=body).status_code == 401
        assert own.patch(f"{nodes}/{page['id']}", json={"title": "未发生"}).status_code == 401
        assert own.get(f"{base}/pages/{page['id']}").status_code == 401
        assert own.get(other_nodes, headers=own_headers).status_code == 404
        assert own.post(other_nodes, headers=own_headers, json=body).status_code == 404
        assert own.get(f"{base}/pages/{other_page['id']}", headers=own_headers).status_code == 404
        assert own.get(f"{other_base}/pages/{other_page['id']}", headers=own_headers).status_code == 404
        assert own.patch(f"{nodes}/{other_page['id']}", headers=own_headers, json={"title": "未发生"}).status_code == 404
        assert own.patch(f"{other_nodes}/{other_page['id']}", headers=own_headers, json={"title": "未发生"}).status_code == 404
        assert own.get(nodes, headers=own_headers).json() == [page]
        assert other.get(other_nodes, headers=other_headers).json() == [other_page]


def test_workspace_tree_constraints_and_destructive_cutover_downgrade_refusal(database):
    config = migrate(database, "0002")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        saved = client.post(default_path, headers=headers).json()
    command.upgrade(config, "head")

    engine = build_engine(database)
    extra_id = uuid4()
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=extra_id, owner_id=auth.owner_id, name="另一个工作区", is_default=False))
        main_id = saved["id"]
        main_nodes = f"/api/workspaces/{main_id}/nodes"
        other_nodes = f"/api/workspaces/{extra_id}/nodes"
        with workspace_client(database, auth) as client:
            assert client.post(default_path, headers=headers).json() == saved
            first = create_node(client, main_nodes, headers, "folder", "父文件夹")
            second = create_node(client, main_nodes, headers, "page", "子页面", first["id"])
            assert client.post(other_nodes, headers=headers, json={
                "kind": "page", "title": "非法跨工作区父项", "parent_id": first["id"],
            }).status_code == 404
        with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
            session.add(WorkspaceNodeRow(
                id=uuid4(), workspace_id=extra_id, parent_id=UUID(first["id"]), kind="folder", title="跨工作区父项",
            ))
        with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
            session.delete(session.get_one(WorkspaceNodeRow, UUID(first["id"])))
        with workspace_client(database, auth) as client:
            assert client.get(f"/api/workspaces/{main_id}/pages/{second['id']}", headers=headers).status_code == 200

        with pytest.raises(RuntimeError, match="Context contract cleanup is destructive"):
            command.downgrade(config, "0016")
        assert inspect(engine).has_table("workspace_nodes")
        assert inspect(engine).has_table("page_revisions")
        with workspace_client(database, auth) as client:
            assert client.post(default_path, headers=headers).json() == saved
            assert client.get(f"/api/workspaces/{main_id}/pages/{second['id']}", headers=headers).status_code == 200
    finally:
        engine.dispose()
