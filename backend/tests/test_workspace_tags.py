from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import PageRevisionRow, WorkspaceNodeRow
from folio.workspace_tags import PageTagRow
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import tree
from tests.test_workspaces import credentials, default_path, workspace_client


def create_tag(client, base, headers, name):
    response = client.post(base + "/tags", headers=headers, json={"name": name})
    assert response.status_code == 201
    return response.json()


def test_tags_normalize_crud_and_idempotent_many_to_many(tree):
    client, _, headers, base = tree
    first = create_tag(client, base, headers, "  Cafe\u0301   Review  ")
    other = create_tag(client, base, headers, "草稿")
    assert first["name"] == "Café Review"
    for name in ("CAFE\u0301\u3000review", "café review"):
        assert client.post(base + "/tags", headers=headers, json={"name": name}).status_code == 409
    for name in ("   ", "x" * 65, "bad\u0000name"):
        assert client.post(base + "/tags", headers=headers, json={"name": name}).status_code == 422
    assert client.patch(f"{base}/tags/{other['id']}", headers=headers, json={"name": "café review"}).status_code == 409
    renamed_response = client.patch(f"{base}/tags/{first['id']}", headers=headers, json={"name": " Review  "})
    assert renamed_response.status_code == 200
    renamed = renamed_response.json()
    assert renamed == {**first, "name": "Review"}
    pages = [create_node(client, base + "/nodes", headers, "page", title) for title in ("一", "二")]
    paths = [f"{base}/pages/{node['id']}" for node in pages]
    initial = client.get(paths[0], headers=headers).json()
    for page, tag in ((paths[0], first), (paths[0], first), (paths[0], other), (paths[1], first)):
        assert client.put(f"{page}/tags/{tag['id']}", headers=headers).status_code == 204
    assert client.get(paths[0] + "/tags", headers=headers).json() == [renamed, other]
    assert client.get(paths[1] + "/tags", headers=headers).json() == [renamed]
    for _ in range(2):
        assert client.delete(f"{paths[0]}/tags/{other['id']}", headers=headers).status_code == 204
    assert client.delete(f"{base}/tags/{first['id']}", headers=headers).status_code == 204
    assert all(client.get(path + "/tags", headers=headers).json() == [] for path in paths)
    assert client.get(base + "/tags", headers=headers).json() == [other]
    assert client.get(paths[0], headers=headers).json() == initial


def test_concurrent_equivalent_tag_names_have_one_winner(tree, database):
    first, auth, headers, base = tree
    start = Barrier(2, timeout=10)

    def request(client, name):
        start.wait()
        return client.post(base + "/tags", headers=headers, json={"name": name})

    with workspace_client(database, auth) as second, ThreadPoolExecutor(2) as pool:
        work = [pool.submit(request, first, "Straße"), pool.submit(request, second, "STRASSE")]
        assert sorted(job.result(timeout=15).status_code for job in work) == [201, 409]
    assert len(first.get(base + "/tags", headers=headers).json()) == 1


def test_revision_uuid_upgrade_keeps_history_trash_and_tag_cascade(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        workspace = client.post(default_path, headers=headers).json()["id"]
        base = f"/api/workspaces/{workspace}"
        active = create_node(client, base + "/nodes", headers, "page", "保留历史")
        archived = create_node(client, base + "/nodes", headers, "page", "已有回收项")
        path = f"{base}/pages/{active['id']}"
        blocks = make_blocks("迁移前正文")
        engine = build_engine(database)
        try:
            with Session(engine) as session, session.begin():
                node_id = UUID(active["id"])
                session.get(WorkspaceNodeRow, node_id).current_revision = 2
                session.add(PageRevisionRow(page_id=node_id, revision=2, blocks=blocks))
        finally:
            engine.dispose()
        assert client.delete(f"{base}/nodes/{archived['id']}", headers=headers).status_code == 204
        old_trash = client.get(base + "/trash", headers=headers).json()
        old_history = client.get(path + "/revisions", headers=headers).json()

    migrate(database, "0007")
    migrate(database)
    with workspace_client(database, auth) as client:
        assert client.get(path, headers=headers).json()["blocks"] == blocks
        assert client.get(path + "/revisions", headers=headers).json() == old_history
        assert client.get(base + "/trash", headers=headers).json() == old_trash
        tag = create_tag(client, base, headers, "长期标签")
        dropped = create_tag(client, base, headers, "临时标签")
        for item in (tag, dropped):
            assert client.put(f"{path}/tags/{item['id']}", headers=headers).status_code == 204
        assert client.delete(f"{base}/nodes/{active['id']}", headers=headers).status_code == 204
        assert client.get(path + "/tags", headers=headers).status_code == 404
        assert client.delete(f"{base}/tags/{dropped['id']}", headers=headers).status_code == 204
        entry = next(item for item in client.get(base + "/trash", headers=headers).json() if item["node_id"] == active["id"])
        assert client.post(f"{base}/trash/{entry['id']}/restore", headers=headers).status_code == 200
        assert client.get(path + "/tags", headers=headers).json() == [tag]
        assert client.delete(f"{base}/nodes/{active['id']}", headers=headers).status_code == 204
        preview = client.get(base + "/trash/empty-preview", headers=headers).json()
        assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": preview["confirmation"]}).status_code == 204
    engine = build_engine(database)
    try:
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(PageTagRow)) == 0
    finally:
        engine.dispose()


def test_tag_access_requires_owner_workspace_and_active_page(tree, database):
    client, auth, headers, base = tree
    workspace = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=workspace, owner_id=auth.owner_id, name="隔离工作区"))
    finally:
        engine.dispose()
    sibling = f"/api/workspaces/{workspace}"
    foreign_tag = create_tag(client, sibling, headers, "独立标签")
    tag = create_tag(client, base, headers, "独立标签")
    page = create_node(client, base + "/nodes", headers, "page", "页面")
    folder = create_node(client, base + "/nodes", headers, "folder", "目录")
    path = f"{base}/pages/{page['id']}/tags"
    assert client.get(base + "/tags").status_code == 401
    assert client.put(f"{path}/{foreign_tag['id']}", headers=headers).status_code == 404
    assert client.get(base + "/search", headers=headers, params={"tag_id": foreign_tag["id"]}).status_code == 404
    assert client.get(f"{sibling}/pages/{page['id']}/tags", headers=headers).status_code == 404
    assert client.put(f"{base}/pages/{folder['id']}/tags/{tag['id']}", headers=headers).status_code == 404
    other = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, other) as caller:
        assert caller.get(base + "/tags", headers=credentials(other)).status_code == 404
        assert caller.put(f"{path}/{tag['id']}", headers=credentials(other)).status_code == 404
        assert caller.delete(f"{base}/tags/{tag['id']}", headers=credentials(other)).status_code == 404
    assert client.get(path, headers=headers).json() == []


def test_search_intersects_tag_and_keyword_without_losing_ancestor_paths(tree):
    client, _, headers, base = tree
    tag = create_tag(client, base, headers, "组合")
    folder = create_node(client, base + "/nodes", headers, "folder", "上级目录")
    page = create_node(client, base + "/nodes", headers, "page", "含标签命中", folder["id"])
    only_tag = create_node(client, base + "/nodes", headers, "page", "没有对应关键词", page["id"])
    other = create_node(client, base + "/nodes", headers, "page", "关键词命中")
    for node in (page, only_tag):
        assert client.put(f"{base}/pages/{node['id']}/tags/{tag['id']}", headers=headers).status_code == 204
    assert client.put(f"{base}/pages/{page['id']}", headers=headers, json={
        "version": 1, "blocks": make_blocks("只有正文匹配的关键部分"),
    }).status_code == 200
    result = client.get(base + "/search", headers=headers, params={"tag_id": tag["id"]}).json()
    assert {row["page_id"]: row["path"] for row in result} == {
        page["id"]: ["上级目录"], only_tag["id"]: ["上级目录", "含标签命中"],
    }
    result = client.get(base + "/search", headers=headers, params={"tag_id": tag["id"], "q": "匹配的关键"}).json()
    assert [row["page_id"] for row in result] == [page["id"]]
    assert client.get(base + "/search", headers=headers, params={"tag_id": tag["id"], "q": other["title"]}).json() == []
    assert client.get(base + "/search", headers=headers, params={"tag_id": str(uuid4())}).status_code == 404
    assert client.delete(f"{base}/nodes/{only_tag['id']}", headers=headers).status_code == 204
    result = client.get(base + "/search", headers=headers, params={"tag_id": tag["id"]}).json()
    assert [row["page_id"] for row in result] == [page["id"]]
