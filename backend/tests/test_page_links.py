from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, PageEdit
from folio.page_links import PageLinkRow
from folio.workspaces import WorkspaceRow
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import tree
from tests.test_workspaces import credentials, workspace_client


def link_to(page_id, title="插入时标题"):
    return {"type": "folioPageLink", "props": {"pageId": page_id, "titleSnapshot": title}}


def linked_blocks(*links):
    return [{**make_blocks("来源正文")[0], "content": [*make_blocks("来源正文")[0]["content"], *links]}]


def backlinks(client, base, headers, target):
    response = client.get(f"{base}/pages/{target}/backlinks", headers=headers)
    assert response.status_code == 200
    return response.json()


def resolve(client, base, headers, target):
    response = client.post(base + "/link-targets/resolve", headers=headers, json={"ids": [target]})
    assert response.status_code == 200
    return response.json()[0]


def trash(client, base, headers, node_id):
    assert client.delete(f"{base}/nodes/{node_id}", headers=headers).status_code == 204
    return next(row["id"] for row in client.get(base + "/trash", headers=headers).json() if row["node_id"] == node_id)


def test_link_lifecycle_keeps_snapshot_and_uses_current_source_metadata(tree, database):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    source_folder = create_node(client, nodes, headers, "folder", "原目录")
    new_folder = create_node(client, nodes, headers, "folder", "新目录")
    source = create_node(client, nodes, headers, "page", "原来源", source_folder["id"])
    target = create_node(client, nodes, headers, "page", "插入时标题")
    key = source["id"]
    target_id = target["id"]
    path = f"{base}/pages/{key}"
    link = link_to(target_id)
    inline = linked_blocks(link)
    inline[0]["children"] = [{
        **make_blocks("table")[0], "id": "nested-table", "type": "table",
        "content": {"type": "tableContent", "rows": [{"cells": [{"type": "tableCell", "content": [link]}]}]},
    }]
    assert client.put(path, headers=headers, json={"version": 1, "blocks": inline}).status_code == 200
    original = client.get(path + "/revisions/2", headers=headers).json()
    assert original["blocks"] == inline
    assert backlinks(client, base, headers, target_id) == {
        "source_count": 1, "sources": [{"page_id": key, "path": ["原目录"], "title": "原来源"}],
    }
    for node, patch in ((target, {"title": "改名目标"}), (target, {"parent_id": new_folder["id"]}),
                        (source, {"title": "改名来源"}), (source, {"parent_id": new_folder["id"]})):
        assert client.patch(f"{nodes}/{node['id']}", headers=headers, json=patch).status_code == 200
    assert resolve(client, base, headers, target_id) == {"page_id": target_id, "status": "active", "title": "改名目标"}
    assert backlinks(client, base, headers, target_id)["sources"] == [
        {"page_id": key, "path": ["新目录"], "title": "改名来源"},
    ]
    hits = client.get(base + "/search", headers=headers, params={"q": "改名目标"}).json()
    assert {row["page_id"] for row in hits} == {key, target_id}
    entry = trash(client, base, headers, key)
    assert backlinks(client, base, headers, target_id)["source_count"] == 0
    assert client.post(f"{base}/trash/{entry}/restore", headers=headers).status_code == 200
    assert backlinks(client, base, headers, target_id)["source_count"] == 1
    target_entry = trash(client, base, headers, target_id)
    assert resolve(client, base, headers, target_id)["status"] == "trash"
    assert client.get(f"{base}/pages/{target_id}/backlinks", headers=headers).status_code == 404
    assert client.post(f"{base}/trash/{target_entry}/restore", headers=headers).status_code == 200
    assert resolve(client, base, headers, target_id)["status"] == "active"
    assert client.get(path + "/revisions/2", headers=headers).json() == original
    trash(client, base, headers, target_id)
    confirmation = client.get(base + "/trash/empty-preview", headers=headers).json()["confirmation"]
    assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": confirmation}).status_code == 204
    assert resolve(client, base, headers, target_id) == {"page_id": target_id, "status": "missing", "title": None}
    assert client.get(path, headers=headers).json()["blocks"] == inline
    assert client.put(path, headers=headers, json={"version": 2, "blocks": linked_blocks(link, link, link)}).status_code == 404
    kept = [*inline, {**make_blocks("额外编辑")[0], "id": "additional"}]
    assert client.put(path, headers=headers, json={"version": 2, "blocks": kept}).status_code == 200
    assert client.get(path + "/revisions/2", headers=headers).json() == original

    trash(client, base, headers, key)
    confirmation = client.get(base + "/trash/empty-preview", headers=headers).json()["confirmation"]
    assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": confirmation}).status_code == 204
    engine = build_engine(database)
    try:
        with Session(engine) as session:
            assert session.scalars(select(PageLinkRow)).all() == []
    finally:
        engine.dispose()


def test_link_scope_validation_and_restore_update_only_current_references(tree, database):
    client, auth, headers, base = tree
    page = create_node(client, base + "/nodes", headers, "page", "来源")
    target = create_node(client, base + "/nodes", headers, "page", "目标")
    folder = create_node(client, base + "/nodes", headers, "folder", "不能引用")
    sibling_id = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=sibling_id, owner_id=auth.owner_id, name="另一个 Workspace"))
    finally:
        engine.dispose()
    sibling_base = f"/api/workspaces/{sibling_id}"
    foreign_page = create_node(client, sibling_base + "/nodes", headers, "page", "外部页面")
    path = f"{base}/pages/{page['id']}"
    for item in (folder, foreign_page, {"id": str(uuid4())}):
        assert client.put(path, headers=headers, json={"version": 1, "blocks": linked_blocks(link_to(item["id"]))}).status_code == 404
        assert resolve(client, base, headers, item["id"])["status"] == "missing"
    assert client.put(path, headers=headers, json={"version": 1, "blocks": linked_blocks(link_to("malformed"))}).status_code == 422
    assert client.get(path, headers=headers).json()["version"] == 1
    assert client.post(base + "/link-targets/resolve", json={"ids": [target["id"]]}).status_code == 401
    assert client.get(path + "/backlinks").status_code == 401
    other = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, other) as foreign:
        assert foreign.get(path + "/backlinks", headers=credentials(other)).status_code == 404
        assert foreign.post(base + "/link-targets/resolve", headers=credentials(other),
                            json={"ids": [target["id"]]}).status_code == 404
    body = linked_blocks(link_to(target["id"], target["title"]))
    assert client.put(path, headers=headers, json={"version": 1, "blocks": body}).status_code == 200
    assert client.put(path, headers=headers, json={"version": 2, "blocks": make_blocks("移除引用")}).status_code == 200
    assert backlinks(client, base, headers, target["id"])["source_count"] == 0
    assert client.post(path + "/revisions/2/restore", headers=headers, json={"version": 2}).status_code == 409
    assert backlinks(client, base, headers, target["id"])["source_count"] == 0
    restored = client.post(path + "/revisions/2/restore", headers=headers, json={"version": 3})
    assert restored.status_code == 200 and restored.json()["version"] == 4
    assert restored.json()["blocks"] == body
    assert backlinks(client, base, headers, target["id"])["source_count"] == 1
    assert client.get(path + "/revisions/2", headers=headers).json()["blocks"] == body


def test_link_index_write_failure_rolls_back_current_revision(tree, database):
    client, auth, headers, base = tree
    source = create_node(client, base + "/nodes", headers, "page", "事务")
    target = create_node(client, base + "/nodes", headers, "page", "目标")
    engine = build_engine(database)

    def fail_link_insert(_conn, _cursor, statement, *_args):
        if statement.upper().startswith("INSERT INTO PAGE_LINKS"):
            raise RuntimeError("test link index failure")

    event.listen(engine, "before_cursor_execute", fail_link_insert)
    try:
        with pytest.raises(RuntimeError, match="test link index failure"):
            KnowledgeTreeService(engine).save_page(
                auth.owner_id, UUID(base.rsplit("/", 1)[1]), UUID(source["id"]),
                PageEdit.model_validate({"version": 1, "blocks": linked_blocks(link_to(target["id"]))}),
            )
    finally:
        engine.dispose()
    path = f"{base}/pages/{source['id']}"
    assert client.get(path, headers=headers).json()["version"] == 1
    assert client.get(path + "/revisions/2", headers=headers).status_code == 404
    assert backlinks(client, base, headers, target["id"])["source_count"] == 0
