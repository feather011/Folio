from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodePatch, PageRevisionRow
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_workspaces import credentials, default_path, workspace_client


@pytest.fixture
def tree(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        workspace_id = client.post(default_path, headers=headers).json()["id"]
        yield client, auth, headers, f"/api/workspaces/{workspace_id}"


def stored_nodes(client, path, headers):
    return {node["id"]: node for node in client.get(path, headers=headers).json()}


def test_move_folder_subtree_and_page_preserves_history(tree):
    client, _, headers, base = tree
    nodes = f"{base}/nodes"
    branch = create_node(client, nodes, headers, "folder", "读书")
    child = create_node(client, nodes, headers, "folder", "资料", branch["id"])
    page = create_node(client, nodes, headers, "page", "笔记", child["id"])
    subpage = create_node(client, nodes, headers, "page", "小结", page["id"])
    destination = create_node(client, nodes, headers, "folder", "项目")
    destination_page = create_node(client, nodes, headers, "page", "项目说明", destination["id"])
    page_url = f"{base}/pages/{page['id']}"
    saved = client.put(page_url, headers=headers, json={"version": 1, "blocks": make_blocks("保留历史")}).json()
    history = client.get(page_url + "/revisions", headers=headers).json()
    first_snapshot = client.get(page_url + "/revisions/1", headers=headers).json()

    moved_branch = client.patch(f"{nodes}/{branch['id']}", headers=headers, json={"parent_id": destination["id"]})
    assert moved_branch.status_code == 200
    assert stored_nodes(client, nodes, headers) == {item["id"]: item for item in (
        {**branch, "parent_id": destination["id"]}, child, page, subpage, destination, destination_page,
    )}
    moved_under_page = client.patch(f"{nodes}/{page['id']}", headers=headers, json={"parent_id": destination_page["id"]})
    assert moved_under_page.status_code == 200
    assert moved_under_page.json() == {**page, "parent_id": destination_page["id"]}
    moved_page = client.patch(f"{nodes}/{page['id']}", headers=headers, json={"parent_id": None})
    assert moved_page.status_code == 200 and moved_page.json() == {**page, "parent_id": None}
    assert stored_nodes(client, nodes, headers)[subpage["id"]] == subpage
    assert client.get(page_url, headers=headers).json() == saved
    assert client.get(page_url + "/revisions", headers=headers).json() == history
    assert client.get(page_url + "/revisions/1", headers=headers).json() == first_snapshot
    assert client.get(page_url + "/revisions/2", headers=headers).json()["blocks"] == saved["blocks"]


def test_reject_invalid_moves_and_nonempty_deletions(tree):
    client, _, headers, base = tree
    nodes = f"{base}/nodes"
    top = create_node(client, nodes, headers, "folder", "父文件夹")
    child = create_node(client, nodes, headers, "folder", "子文件夹", top["id"])
    page = create_node(client, nodes, headers, "page", "父页面", child["id"])
    subpage = create_node(client, nodes, headers, "page", "子页面", page["id"])
    before = stored_nodes(client, nodes, headers)
    for source, destination in ((top, top), (top, child), (child, page), (page, subpage)):
        assert client.patch(f"{nodes}/{source['id']}", headers=headers, json={"parent_id": destination["id"]}).status_code == 409
    assert client.patch(f"{nodes}/{top['id']}", headers=headers, json={"parent_id": str(uuid4())}).status_code == 404
    for nonempty in (top, child, page):
        denied = client.delete(f"{nodes}/{nonempty['id']}", headers=headers)
        assert denied.status_code == 409 and "包含子项" in denied.json()["detail"]
    assert stored_nodes(client, nodes, headers) == before
    assert client.get(f"{base}/pages/{page['id']}/revisions/1", headers=headers).status_code == 200


def test_delete_leaf_keeps_revisions_until_trash_is_emptied(tree, database):
    client, _, headers, base = tree
    nodes = f"{base}/nodes"
    keep = create_node(client, nodes, headers, "page", "保留")
    folder = create_node(client, nodes, headers, "folder", "空文件夹")
    leaf = create_node(client, nodes, headers, "page", "待删除")
    page_url = f"{base}/pages/{leaf['id']}"
    assert client.put(page_url, headers=headers, json={"version": 1, "blocks": make_blocks("第二版")}).status_code == 200
    assert client.delete(f"{nodes}/{folder['id']}", headers=headers).status_code == 204
    deleted = client.delete(f"{nodes}/{leaf['id']}", headers=headers)
    assert deleted.status_code == 204 and deleted.content == b""
    for suffix in ("", "/revisions", "/revisions/1", "/revisions/2"):
        assert client.get(page_url + suffix, headers=headers).status_code == 404
    assert client.delete(f"{nodes}/{leaf['id']}", headers=headers).status_code == 404
    assert stored_nodes(client, nodes, headers) == {keep["id"]: keep}
    engine = build_engine(database)
    try:
        with Session(engine) as session:
            assert session.scalars(select(PageRevisionRow.revision).where(
                PageRevisionRow.page_id == UUID(leaf["id"]),
            ).order_by(PageRevisionRow.revision)).all() == [1, 2]
        scope = client.get(f"{base}/trash/empty-preview", headers=headers).json()
        assert (scope["node_count"], scope["page_count"]) == (2, 1)
        assert client.post(f"{base}/trash/empty", headers=headers, json={"confirmation": scope["confirmation"]}).status_code == 204
        with Session(engine) as session:
            assert session.scalars(select(PageRevisionRow.page_id)).all() == [UUID(keep["id"])]
    finally:
        engine.dispose()


def test_move_and_delete_enforce_owner_and_workspace(tree, database):
    client, auth, headers, base = tree
    nodes = f"{base}/nodes"
    page = create_node(client, nodes, headers, "page", "本人页面")
    own_node = f"{nodes}/{page['id']}"
    other_workspace = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=other_workspace, owner_id=auth.owner_id, name="同所有者的另一个 Workspace"))
    finally:
        engine.dispose()
    sibling_nodes = f"/api/workspaces/{other_workspace}/nodes"
    sibling = create_node(client, sibling_nodes, headers, "folder", "其他 Workspace")
    stranger = LocalWorkspaceAuth(uuid4(), token_hex(32))
    other_headers = credentials(stranger)
    with workspace_client(database, stranger) as other:
        foreign_id = other.post(default_path, headers=other_headers).json()["id"]
        foreign_nodes = f"/api/workspaces/{foreign_id}/nodes"
        foreign = create_node(other, foreign_nodes, other_headers, "folder", "其他所有者")
        assert client.patch(own_node, json={"parent_id": None}).status_code == 401
        assert client.delete(own_node).status_code == 401
        for parent in (sibling, foreign):
            assert client.patch(own_node, headers=headers, json={"parent_id": parent["id"]}).status_code == 404
        for actor, credential, url in (
            (other, other_headers, own_node),
            (client, headers, f"{sibling_nodes}/{page['id']}"),
            (client, headers, f"{foreign_nodes}/{foreign['id']}"),
        ):
            assert actor.patch(url, headers=credential, json={"parent_id": None}).status_code == 404
            assert actor.delete(url, headers=credential).status_code == 404
        assert stored_nodes(other, foreign_nodes, other_headers) == {foreign["id"]: foreign}
    assert stored_nodes(client, sibling_nodes, headers) == {sibling["id"]: sibling}
    assert stored_nodes(client, nodes, headers) == {page["id"]: page}


def test_concurrent_moves_and_create_delete_are_serialized(tree, database):
    client, auth, headers, base = tree
    nodes = f"{base}/nodes"
    first = create_node(client, nodes, headers, "folder", "甲")
    second = create_node(client, nodes, headers, "folder", "乙")
    contested = create_node(client, nodes, headers, "folder", "竞争删除")
    with workspace_client(database, auth) as another:
        def race(left, right):
            start = Barrier(2, timeout=10)

            def run(action):
                start.wait()
                return action().status_code

            with ThreadPoolExecutor(2) as executor:
                pending = [executor.submit(run, call) for call in (left, right)]
                return [job.result(timeout=15) for job in pending]

        moves = race(
            lambda: client.patch(f"{nodes}/{first['id']}", headers=headers, json={"parent_id": second["id"]}),
            lambda: another.patch(f"{nodes}/{second['id']}", headers=headers, json={"parent_id": first["id"]}),
        )
        assert sorted(moves) == [200, 409]
        after = stored_nodes(client, nodes, headers)
        assert (after[first["id"]]["parent_id"], after[second["id"]]["parent_id"]) in (
            (second["id"], None), (None, first["id"]),
        )

        create_delete = race(
            lambda: client.post(nodes, headers=headers, json={"kind": "page", "title": "竞争创建", "parent_id": contested["id"]}),
            lambda: another.delete(f"{nodes}/{contested['id']}", headers=headers),
        )
        assert create_delete in ([201, 409], [404, 204])
        after = stored_nodes(client, nodes, headers)
        assert (contested["id"] in after) == any(item["parent_id"] == contested["id"] for item in after.values())


def test_structure_transaction_rolls_back_after_sql_write(tree, database):
    client, auth, headers, base = tree
    nodes = f"{base}/nodes"
    folder = create_node(client, nodes, headers, "folder", "目标")
    page = create_node(client, nodes, headers, "page", "事务验证")
    page_url = f"{base}/pages/{page['id']}"
    assert client.put(page_url, headers=headers, json={"version": 1, "blocks": make_blocks("第二版")}).status_code == 200
    workspace_id = UUID(base.rsplit("/", 1)[1])
    page_id = UUID(page["id"])
    engine = build_engine(database)
    service = KnowledgeTreeService(engine)

    @event.listens_for(engine, "after_cursor_execute")
    def fail_after_change(_conn, _cur, statement, _params, _ctx, _many):
        if statement.startswith(("UPDATE workspace_nodes", "DELETE FROM workspace_nodes")):
            raise RuntimeError("forced failure after SQL write")

    try:
        with pytest.raises(RuntimeError, match="forced failure"):
            service.patch_node(auth.owner_id, workspace_id, page_id, NodePatch(parent_id=UUID(folder["id"])))
        with pytest.raises(RuntimeError, match="forced failure"):
            service.delete_node(auth.owner_id, workspace_id, page_id)
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(PageRevisionRow).where(PageRevisionRow.page_id == page_id)) == 2
    finally:
        engine.dispose()
    assert stored_nodes(client, nodes, headers) == {folder["id"]: folder, page["id"]: page}
    assert client.get(page_url + "/revisions/2", headers=headers).json()["blocks"] == make_blocks("第二版")
