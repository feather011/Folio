from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from secrets import token_hex
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService
from folio.workspaces import WorkspaceRow
from tests.test_knowledge_tree import create_node
from tests.test_page_search import search
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import tree
from tests.test_workspaces import credentials, default_path, workspace_client


def test_restore_appends_snapshot_and_keeps_old_bodies_and_node_metadata(tree):
    client, auth, headers, base = tree
    assert client.post(default_path, headers=headers).json()["owner_id"] == str(auth.owner_id)
    folder = create_node(client, base + "/nodes", headers, "folder", "资料")
    node = create_node(client, base + "/nodes", headers, "page", "早期标题", folder["id"])
    page = f"{base}/pages/{node['id']}"
    for version, content in ((1, "需要恢复的正文"), (2, "当前已保存的正文")):
        response = client.put(page, headers=headers, json={"version": version, "blocks": make_blocks(content)})
        assert response.status_code == 200
    node_path = f"{base}/nodes/{node['id']}"
    assert client.patch(node_path, headers=headers, json={"title": "现有标题"}).status_code == 200
    assert client.patch(node_path, headers=headers, json={"parent_id": None}).status_code == 200
    originals = [client.get(f"{page}/revisions/{version}", headers=headers).json() for version in (1, 2, 3)]
    assert search(client, base, headers, "需要恢复") == []

    restored = client.post(page + "/revisions/2/restore", headers=headers, json={"version": 3})
    assert restored.status_code == 200
    assert restored.json() == {
        "id": node["id"], "title": "现有标题", "version": 4, "blocks": originals[1]["blocks"],
    }
    assert client.get(page, headers=headers).json() == restored.json()
    assert [client.get(f"{page}/revisions/{version}", headers=headers).json() for version in (1, 2, 3)] == originals
    history = client.get(page + "/revisions", headers=headers).json()
    assert [entry["version"] for entry in history] == [4, 3, 2, 1]
    assert all(datetime.fromisoformat(entry["created_at"]).utcoffset() == timedelta(0) for entry in history)
    assert client.get(page + "/revisions/4", headers=headers).json()["blocks"] == originals[1]["blocks"]
    assert search(client, base, headers, "当前已保存") == []
    assert search(client, base, headers, "需要恢复")[0]["path"] == []


def test_restore_and_save_compete_for_the_same_current_version(tree, database):
    first, auth, headers, base = tree
    node = create_node(first, base + "/nodes", headers, "page", "并发恢复")
    page = f"{base}/pages/{node['id']}"
    first_snapshot = first.get(page + "/revisions/1", headers=headers).json()
    assert first.put(page, headers=headers, json={"version": 1, "blocks": make_blocks("第二版")}).status_code == 200
    start = Barrier(2, timeout=10)

    def restore():
        start.wait()
        return first.post(page + "/revisions/1/restore", headers=headers, json={"version": 2})

    with workspace_client(database, auth) as second, ThreadPoolExecutor(2) as executor:
        def save():
            start.wait()
            return second.put(page, headers=headers, json={"version": 2, "blocks": make_blocks("另一窗口")})

        requests = [executor.submit(restore), executor.submit(save)]
        responses = [request.result(timeout=15) for request in requests]

    assert sorted(response.status_code for response in responses) == [200, 409]
    current = first.get(page, headers=headers).json()
    assert current == next(response.json() for response in responses if response.status_code == 200)
    assert current["version"] == 3
    assert first.post(page + "/revisions/1/restore", headers=headers, json={"version": 2}).status_code == 409
    assert first.get(page, headers=headers).json() == current
    assert [entry["version"] for entry in first.get(page + "/revisions", headers=headers).json()] == [3, 2, 1]
    assert first.get(page + "/revisions/1", headers=headers).json() == first_snapshot


def test_restore_rejects_foreign_workspaces_unknown_versions_and_trashed_pages(tree, database):
    client, auth, headers, base = tree
    node = create_node(client, base + "/nodes", headers, "page", "权限")
    page = f"{base}/pages/{node['id']}"
    route = page + "/revisions/1/restore"
    payload = {"version": 1}
    sibling = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=sibling, owner_id=auth.owner_id, name="另一个 Workspace"))
    finally:
        engine.dispose()
    assert client.post(route, json=payload).status_code == 401
    assert client.post(route, headers=headers, json={}).status_code == 422
    assert client.post(route, headers=headers, json={"version": "1"}).status_code == 422
    assert client.post(page + "/revisions/999/restore", headers=headers, json=payload).status_code == 404
    assert client.post(f"/api/workspaces/{sibling}/pages/{node['id']}/revisions/1/restore",
                       headers=headers, json=payload).status_code == 404

    other = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, other) as foreign:
        foreign_headers = credentials(other)
        foreign_id = foreign.post(default_path, headers=foreign_headers).json()["id"]
        assert foreign.post(route, headers=foreign_headers, json=payload).status_code == 404
        assert foreign.post(f"/api/workspaces/{foreign_id}/pages/{node['id']}/revisions/1/restore",
                            headers=foreign_headers, json=payload).status_code == 404
    assert client.get(page, headers=headers).json()["version"] == 1
    assert client.delete(f"{base}/nodes/{node['id']}", headers=headers).status_code == 204
    assert client.get(page + "/revisions", headers=headers).status_code == 404
    assert client.post(route, headers=headers, json=payload).status_code == 404


def test_restore_rolls_back_body_revision_and_backlinks_if_index_write_fails(tree, database):
    client, auth, headers, base = tree
    nodes = base + "/nodes"
    target = create_node(client, nodes, headers, "page", "引用目标")
    source = create_node(client, nodes, headers, "page", "恢复来源")
    page = f"{base}/pages/{source['id']}"
    backlinks = f"{base}/pages/{target['id']}/backlinks"
    linked = make_blocks("带引用的快照")
    linked[0]["content"].append({
        "type": "folioPageLink",
        "props": {"pageId": target["id"], "titleSnapshot": target["title"]},
    })
    assert client.put(page, headers=headers, json={"version": 1, "blocks": linked}).status_code == 200
    assert client.get(backlinks, headers=headers).json()["source_count"] == 1
    assert client.put(page, headers=headers, json={"version": 2, "blocks": make_blocks("当前正文")}).status_code == 200
    before = client.get(page, headers=headers).json()
    history = client.get(page + "/revisions", headers=headers).json()
    assert client.get(backlinks, headers=headers).json()["source_count"] == 0

    engine = build_engine(database)

    def fail_link_insert(_conn, _cursor, statement, *_args):
        if "INSERT INTO page_links" in statement:
            raise RuntimeError("forced restore link failure")

    event.listen(engine, "before_cursor_execute", fail_link_insert)
    try:
        with pytest.raises(RuntimeError, match="forced restore link failure"):
            KnowledgeTreeService(engine).restore_page(auth.owner_id, UUID(base.split("/")[-1]), UUID(source["id"]), 2, 3)
    finally:
        engine.dispose()

    assert client.get(page, headers=headers).json() == before
    assert client.get(page + "/revisions", headers=headers).json() == history
    assert client.get(backlinks, headers=headers).json()["source_count"] == 0
    assert client.post(page + "/revisions/2/restore", headers=headers, json={"version": 3}).status_code == 200
    assert client.get(backlinks, headers=headers).json()["source_count"] == 1
