from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from secrets import token_hex
from threading import Barrier
from uuid import uuid4

from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_knowledge_tree import create_node
from tests.test_workspaces import credentials, default_path, workspace_client


def make_blocks(content):
    return [{
        "id": "paragraph", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": content, "styles": {"bold": True}}],
        "children": [],
    }]


def test_save_adds_immutable_body_revisions_without_changing_node_metadata(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        workspace_id = client.post(default_path, headers=headers).json()["id"]
        nodes = f"/api/workspaces/{workspace_id}/nodes"
        folder = create_node(client, nodes, headers, "folder", "资料")
        node = create_node(client, nodes, headers, "page", "正文实验", folder["id"])
        page = f"/api/workspaces/{workspace_id}/pages/{node['id']}"
        initial = client.get(page + "/revisions/1", headers=headers).json()
        assert set(initial) == {"page_id", "version", "blocks", "created_at"}
        assert datetime.fromisoformat(initial["created_at"])

        written = make_blocks("已经保存的格式化正文")
        saved = client.put(page, headers=headers, json={"blocks": written, "version": 1})
        assert saved.status_code == 200
        assert saved.json() == {"id": node["id"], "title": "正文实验", "blocks": written, "version": 2}
        assert client.put(page, headers=headers, json={"blocks": written, "version": 2, "title": "不适用"}).status_code == 422
        assert client.put(page, headers=headers, json={"blocks": written, "version": 2, "parent_id": None}).status_code == 422
        assert client.patch(f"{nodes}/{node['id']}", headers=headers, json={"title": "更新后的标题"}).status_code == 200
        assert client.put(page + "/revisions/1", headers=headers, json={"blocks": written}).status_code == 405

    with workspace_client(database, auth) as reopened:
        assert reopened.get(page, headers=headers).json() == {
            **saved.json(), "title": "更新后的标题",
        }
        assert reopened.get(page + "/revisions/1", headers=headers).json() == initial
        history = reopened.get(page + "/revisions", headers=headers).json()
        assert [item["version"] for item in history] == [2, 1]
        assert all(set(item) == {"version", "created_at"} for item in history)
        latest = reopened.get(page + "/revisions/2", headers=headers).json()
        assert latest == {**history[0], "page_id": node["id"], "blocks": written}
        assert reopened.get(page + "/revisions/3", headers=headers).status_code == 404
        found = next(item for item in reopened.get(nodes, headers=headers).json() if item["id"] == node["id"])
        assert found == {**node, "title": "更新后的标题"}


def test_two_writers_from_one_version_only_create_one_snapshot(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    start = Barrier(2, timeout=10)

    with workspace_client(database, auth) as first, workspace_client(database, auth) as second:
        workspace_id = first.post(default_path, headers=headers).json()["id"]
        base = f"/api/workspaces/{workspace_id}"
        node = create_node(first, base + "/nodes", headers, "page", "并发测试")
        page = f"{base}/pages/{node['id']}"
        drafts = [make_blocks("第一个草稿"), make_blocks("第二个草稿")]
        assert first.get(page, headers=headers).json()["version"] == second.get(page, headers=headers).json()["version"] == 1

        def save(client, content):
            start.wait()
            return client.put(page, headers=headers, json={"blocks": content, "version": 1})

        with ThreadPoolExecutor(2) as executor:
            requests = [executor.submit(save, client, body) for client, body in zip((first, second), drafts)]
            responses = [request.result(timeout=15) for request in requests]

        assert sorted(response.status_code for response in responses) == [200, 409]
        winner = next(response.json() for response in responses if response.status_code == 200)
        assert winner["version"] == 2
        assert winner["blocks"] in drafts
        assert first.get(page, headers=headers).json() == winner
        assert [row["version"] for row in second.get(page + "/revisions", headers=headers).json()] == [2, 1]
        assert second.get(page + "/revisions/2", headers=headers).json()["blocks"] == winner["blocks"]


def test_save_and_history_respect_workspace_and_owner_scope(database):
    migrate(database)
    own = LocalWorkspaceAuth(uuid4(), token_hex(32))
    other = LocalWorkspaceAuth(uuid4(), token_hex(32))
    own_headers = credentials(own)
    other_headers = credentials(other)
    alternate_id = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=alternate_id, owner_id=own.owner_id, name="同所有者的独立空间"))
    finally:
        engine.dispose()

    with workspace_client(database, own) as client, workspace_client(database, other) as foreign_client:
        workspace = client.post(default_path, headers=own_headers).json()["id"]
        foreign_workspace = foreign_client.post(default_path, headers=other_headers).json()["id"]
        root = f"/api/workspaces/{workspace}"
        node = create_node(client, root + "/nodes", own_headers, "page", "权限检查")
        folder = create_node(client, root + "/nodes", own_headers, "folder", "文件夹")
        body = {"version": 1, "blocks": make_blocks("权限检查内容")}
        own_page = root + f"/pages/{node['id']}"

        def verify_rejected(actor, url, headers, status):
            assert actor.put(url, headers=headers, json=body).status_code == status
            assert actor.get(url + "/revisions", headers=headers).status_code == status
            assert actor.get(url + "/revisions/1", headers=headers).status_code == status

        verify_rejected(client, own_page, {}, 401)
        verify_rejected(foreign_client, own_page, other_headers, 404)
        verify_rejected(foreign_client, f"/api/workspaces/{foreign_workspace}/pages/{node['id']}", other_headers, 404)
        verify_rejected(client, f"/api/workspaces/{alternate_id}/pages/{node['id']}", own_headers, 404)
        verify_rejected(client, root + f"/pages/{folder['id']}", own_headers, 404)
        assert client.get(own_page, headers=own_headers).json()["version"] == 1
        assert [item["version"] for item in client.get(own_page + "/revisions", headers=own_headers).json()] == [1]
