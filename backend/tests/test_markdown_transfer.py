from secrets import token_hex
from concurrent.futures import ThreadPoolExecutor
import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio import markdown_transfer
from folio.knowledge import BlockPayload, build_engine
from folio.knowledge_tree import KnowledgeTreeService
from folio.markdown_import import PreviewRequest, apply_import, prepare_import, relative_target, rewrite_body
from folio.markdown_paths import MANIFEST, TransferError
from folio.markdown_sources import parse_files
from folio.workspaces import WorkspaceRow
from tests.db import migrate
from tests.test_markdown_sources import make_zip
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import tree
from tests.test_workspace_tags import create_tag


def test_markdown_import_preserves_math_mermaid_and_warns_on_nonportable_citation_identity():
    blocks = [
        BlockPayload.model_validate({"id": "inline", "type": "paragraph", "props": {}, "children": [], "content": [
            {"type": "math", "content": "x^2"},
            {"type": "folioCitation", "props": {"documentCitationId": "not-trusted", "displayLabel": "[3]"}},
        ]}),
        BlockPayload.model_validate({"id": "math", "type": "mathBlock", "props": {}, "children": [],
                                    "content": [{"type": "text", "text": "E = mc^2", "styles": {}}]}),
        BlockPayload.model_validate({"id": "diagram", "type": "folioMermaid", "props": {"label": "Flow"}, "children": [],
                                     "content": [{"type": "text", "text": "graph TD\\nA-->B", "styles": {}}]}),
    ]
    result, warnings = rewrite_body(blocks, "note.md", {})
    assert result[0]["content"] == [{"type": "math", "content": "x^2"}, {"type": "text", "text": "[3]", "styles": {}}]
    assert result[1]["type"] == "mathBlock" and result[1]["content"][0]["text"] == "E = mc^2"
    assert result[2]["type"] == "folioMermaid" and result[2]["props"]["label"] == "Flow"
    assert "文档引用身份无法从 Markdown 恢复" in warnings[0]
from tests.test_workspaces import credentials, default_path, workspace_client


def test_markdown_export_reads_only_authorized_current_active_pages(tree, database):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "资料")
    empty = create_node(client, nodes, headers, "folder", "空目录")
    root = create_node(client, nodes, headers, "page", "计划", folder["id"])
    duplicate = create_node(client, nodes, headers, "page", "计划", folder["id"])
    child = create_node(client, nodes, headers, "page", "CON", root["id"])
    trash = create_node(client, nodes, headers, "page", "回收页面")
    current = f"{base}/pages/{root['id']}"
    tag = create_tag(client, base, headers, "计划标签")
    assert client.put(f"{current}/tags/{tag['id']}", headers=headers).status_code == 204
    for version, content in ((1, "旧正文"), (2, "当前正文")):
        assert client.put(current, headers=headers, json={"version": version, "blocks": make_blocks(content)}).status_code == 200
    assert client.delete(f"{nodes}/{trash['id']}", headers=headers).status_code == 204
    endpoint = base + "/markdown/export"
    assert client.get(endpoint).status_code == 401
    stranger = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, stranger) as other:
        assert other.get(endpoint, headers=credentials(stranger)).status_code == 404
    result = client.get(endpoint, headers=headers)
    assert result.status_code == 200
    snapshot = result.json()
    paths = {node["id"]: node for node in snapshot["nodes"]}
    assert trash["id"] not in paths
    assert paths[empty["id"]]["kind"] == "folder"
    assert paths[child["id"]]["parent"] == paths[root["id"]]["path"]
    assert paths[child["id"]]["path"].endswith("/_CON.md")
    assert paths[root["id"]]["path"] != paths[duplicate["id"]]["path"]
    single = client.get(endpoint, headers=headers, params={"page_id": root["id"]}).json()
    assert len(single["pages"]) == 1
    assert single["pages"][0]["blocks"] == make_blocks("当前正文")
    assert "计划标签" in single["pages"][0]["front_matter"]
    assert client.get(endpoint, headers=headers, params={"page_id": trash["id"]}).status_code == 404
    assert client.get(current + "/revisions/2", headers=headers).json()["blocks"] == make_blocks("旧正文")


def test_single_export_uses_only_its_own_safe_path_and_referenced_active_titles(tree, monkeypatch):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    origin = create_node(client, nodes, headers, "page", "CON")
    target = create_node(client, nodes, headers, "page", "目标页")
    deleted = create_node(client, nodes, headers, "page", "回收页")
    root = create_node(client, nodes, headers, "folder", "不相关目录")
    for index in range(24):
        root = create_node(client, nodes, headers, "folder", f"目录 {index}", root["id"])
    blocks = make_blocks("当前正文")
    blocks[0]["content"].extend({"type": "folioPageLink", "props": {
        "pageId": node["id"], "titleSnapshot": node["title"],
    }} for node in (origin, target, deleted))
    assert client.put(f"{base}/pages/{origin['id']}", headers=headers,
                      json={"version": 1, "blocks": blocks}).status_code == 200
    assert client.delete(f"{nodes}/{deleted['id']}", headers=headers).status_code == 204
    assert client.patch(f"{nodes}/{target['id']}", headers=headers, json={"title": "最新目标名"}).status_code == 200
    endpoint = base + "/markdown/export"
    assert client.get(endpoint, headers=headers).status_code == 422
    monkeypatch.setattr(markdown_transfer, "ENTRY_COUNT", 2)
    assert client.get(endpoint, headers=headers).status_code == 413
    response = client.get(endpoint, params={"page_id": origin["id"]}, headers=headers)
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["nodes"] == [{"id": origin["id"], "kind": "page", "title": "CON", "path": "_CON.md", "parent": None}]
    assert snapshot["pages"][0]["blocks"] == blocks
    assert snapshot["link_targets"] == {target["id"]: "最新目标名"}


def staged(client, base, headers, files):
    r = client.post(base + "/markdown/import/sources", headers=headers, json={
        "files": [{"name": file, "content": content} for file, content in files.items()],
    })
    assert r.status_code == 200, r.text
    return r.json()["source_id"]


def preview(client, base, headers, source, documents, **options):
    return client.post(base + "/markdown/import/preview", headers=headers, json={
        "source_id": source, "documents": [{"path": path, "blocks": body} for path, body in documents.items()], **options,
    })


def apply(client, base, headers, preview_id):
    return client.post(base + "/markdown/import/apply", headers=headers, json={"preview_id": preview_id})


def link_blocks(*destinations):
    blocks = make_blocks("链接：")
    blocks[0]["content"] += [
        {"type": "link", "href": href, "content": [{"type": "text", "text": f"链接 {index}", "styles": {}}]}
        for index, href in enumerate(destinations)
    ]
    return blocks


def test_import_restores_typed_tree_tags_and_cross_directory_links(tree):
    client, _, headers, base = tree
    nodes = [
        {"kind": "folder", "path": "资料", "parent": None, "title": "资料"},
        {"kind": "folder", "path": "空目录", "parent": None, "title": "空目录"},
        {"kind": "folder", "path": "空目录 (2)", "parent": None, "title": "空目录"},
        {"kind": "page", "path": "资料/甲.md", "parent": "资料", "title": "甲"},
        {"kind": "page", "path": "资料/甲/子页.md", "parent": "资料/甲.md", "title": "子页"},
        {"kind": "page", "path": "目标.md", "parent": None, "title": "目标"},
    ]
    payload = make_zip([
        ("资料/", b""), ("空目录/", b""), ("空目录 (2)/", b""),
        ("资料/甲.md", "---\ntitle: 甲\ntags: [试验]\nid: 00000000-0000-0000-0000-000000000001\n---\n甲正文"),
        ("资料/甲/子页.md", "子页正文"), ("目标.md", "目标正文"),
        (MANIFEST, json.dumps({"version": 1, "nodes": nodes})),
    ])
    uploaded = client.post(base + "/markdown/import/sources", headers={**headers, "Content-Type": "application/zip"}, content=payload)
    assert uploaded.status_code == 200, uploaded.text
    data = {
        "资料/甲.md": link_blocks("../%E7%9B%AE%E6%A0%87.md#标题", "../缺失.md"),
        "资料/甲/子页.md": make_blocks("子页正文"), "目标.md": make_blocks("目标正文"),
    }
    planned = preview(client, base, headers, uploaded.json()["source_id"], data)
    assert planned.status_code == 200, planned.text
    plan = planned.json()
    assert (plan["folders"], plan["pages"], plan["tags"]) == (3, 3, 1)
    assert any("未解析" in issue for issue in plan["warnings"])
    assert any("锚点" in issue for issue in plan["warnings"])
    assert client.get(base + "/nodes", headers=headers).json() == []
    written = apply(client, base, headers, plan["preview_id"])
    assert written.status_code == 200, written.text
    created = {item["path"]: item["id"] for item in written.json()["created"]}
    stored = {node["id"]: node for node in client.get(base + "/nodes", headers=headers).json()}
    root = created["资料/甲.md"]
    target = created["目标.md"]
    assert root != "00000000-0000-0000-0000-000000000001"
    assert stored[created["资料/甲/子页.md"]]["parent_id"] == root
    assert stored[root]["parent_id"] == created["资料"]
    page = client.get(f"{base}/pages/{root}", headers=headers).json()
    assert page["version"] == 1
    internal, unresolved = page["blocks"][0]["content"][1:]
    assert internal == {"type": "folioPageLink", "props": {"pageId": target, "titleSnapshot": "目标"}}
    assert unresolved["type"] == "text" and "../缺失.md" in unresolved["text"]
    assert client.get(f"{base}/pages/{root}/tags", headers=headers).json()[0]["name"] == "试验"
    assert client.get(f"{base}/pages/{target}/backlinks", headers=headers).json()["source_count"] == 1
    repeat = preview(client, base, headers, uploaded.json()["source_id"], data, conflicts="rename").json()
    assert (repeat["folders"], repeat["pages"], repeat["renamed"]) == (0, 0, 0)
    assert sum(node["title"] == "空目录" for node in stored.values()) == 2


@pytest.mark.parametrize("policy", ["skip", "rename"])
def test_same_name_source_folders_cannot_share_a_destination_branch(tree, policy):
    client, _, headers, base = tree
    common = create_node(client, base + "/nodes", headers, "folder", "资料")
    create_node(client, base + "/nodes", headers, "page", "资料 (2)")
    manifest = [
        {"kind": "folder", "path": "a", "parent": None, "title": "资料"},
        {"kind": "folder", "path": "b", "parent": None, "title": "资料"},
        {"kind": "page", "path": "a/来源.md", "parent": "a", "title": "来源"},
        {"kind": "page", "path": "b/目标.md", "parent": "b", "title": "目标"},
    ]
    payload = make_zip([("a/", b""), ("b/", b""), ("a/来源.md", "来源"), ("b/目标.md", "目标"),
                        (MANIFEST, json.dumps({"version": 1, "nodes": manifest}))])
    staged = client.post(base + "/markdown/import/sources", headers={**headers, "Content-Type": "application/zip"}, content=payload)
    assert staged.status_code == 200
    source = staged.json()["source_id"]
    data = {"a/来源.md": link_blocks("../b/目标.md"), "b/目标.md": make_blocks("目标")}
    response = preview(client, base, headers, source, data, conflicts=policy)
    assert response.status_code == 200
    plan = response.json()
    assert {item["path"]: item["action"] for item in plan["items"]} == {
        "a": "reuse", "b": policy, "a/来源.md": "create", "b/目标.md": "create" if policy == "rename" else "skip",
    }
    applied = apply(client, base, headers, plan["preview_id"])
    assert applied.status_code == 200
    created = {item["path"]: item for item in applied.json()["created"]}
    rows = {node["id"]: node for node in client.get(base + "/nodes", headers=headers).json()}
    source_id = created["a/来源.md"]["id"]
    assert rows[source_id]["parent_id"] == common["id"]
    link = client.get(f"{base}/pages/{source_id}", headers=headers).json()["blocks"][0]["content"][1]
    if policy == "rename":
        assert rows[created["b"]["id"]]["title"] == "资料 (2)"
        assert rows[created["b/目标.md"]["id"]]["parent_id"] == created["b"]["id"] != common["id"]
        assert link["props"]["pageId"] == created["b/目标.md"]["id"]
    else:
        assert set(created) == {"a/来源.md"}
        assert link["type"] == "text" and "../b/目标.md" in link["text"]
    repeated = preview(client, base, headers, source, data, conflicts=policy).json()
    assert repeated["pages"] == repeated["folders"] == 0


def test_revision_uuid_upgrade_preserves_page_links_tags_and_history(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    headers = credentials(auth)
    with workspace_client(database, auth) as client:
        workspace = client.post(default_path, headers=headers).json()["id"]
        base = f"/api/workspaces/{workspace}"
        source = create_node(client, base + "/nodes", headers, "page", "原页面")
        target = create_node(client, base + "/nodes", headers, "page", "原链接目标")
        tag = create_tag(client, base, headers, "原有标签")
        path = f"{base}/pages/{source['id']}"
        assert client.put(f"{path}/tags/{tag['id']}", headers=headers).status_code == 204
        blocks = make_blocks("原有正文")
        blocks[0]["content"].append({"type": "folioPageLink", "props": {
            "pageId": target["id"], "titleSnapshot": target["title"],
        }})
        assert client.put(path, headers=headers, json={"version": 1, "blocks": blocks}).status_code == 200
        history = client.get(path + "/revisions", headers=headers).json()
    migrate(database, "0007")
    migrate(database)
    with workspace_client(database, auth) as client:
        assert client.get(path, headers=headers).json()["blocks"] == blocks
        assert client.get(path + "/revisions", headers=headers).json() == history
        assert client.get(path + "/tags", headers=headers).json() == [tag]
        assert client.get(f"{base}/pages/{target['id']}/backlinks", headers=headers).json()["source_count"] == 1
        source_id = staged(client, base, headers, {"迁移后.md": "迁移后正文"})
        plan = preview(client, base, headers, source_id, {"迁移后.md": make_blocks("迁移后正文")}).json()
        assert apply(client, base, headers, plan["preview_id"]).status_code == 200


def test_collision_plan_is_rechecked_and_reimport_never_overwrites(tree):
    client, _, headers, base = tree
    destination = create_node(client, base + "/nodes", headers, "folder", "目的地")
    sources = staged(client, base, headers, {"甲.md": "新文件"})
    content = {"甲.md": make_blocks("新正文")}
    plan = preview(client, base, headers, sources, content, destination_id=destination["id"]).json()
    existing = create_node(client, base + "/nodes", headers, "page", "甲", destination["id"])
    assert apply(client, base, headers, plan["preview_id"]).status_code == 409
    assert len(client.get(base + "/nodes", headers=headers).json()) == 2
    skipped = preview(client, base, headers, sources, content, destination_id=destination["id"]).json()
    assert skipped["skipped"] == 1 and skipped["pages"] == 0
    renamed = preview(client, base, headers, sources, content, destination_id=destination["id"], conflicts="rename").json()
    assert renamed["renamed"] == 1 and renamed["pages"] == 1
    success = apply(client, base, headers, renamed["preview_id"])
    assert success.status_code == 200, success.text
    imported = success.json()["created"][0]
    assert imported["title"] == "甲 (2)" and imported["id"] != existing["id"]
    assert client.get(f"{base}/pages/{existing['id']}", headers=headers).json()["blocks"][0]["content"] == []
    repeated = preview(client, base, headers, sources, content, destination_id=destination["id"], conflicts="rename").json()
    assert repeated["pages"] == 0 and repeated["items"][0]["note"] == "已导入相同来源"
    assert client.delete(f"{base}/nodes/{imported['id']}", headers=headers).status_code == 204
    trashed = preview(client, base, headers, sources, content, destination_id=destination["id"], conflicts="rename").json()
    assert trashed["pages"] == 0 and trashed["items"][0]["note"] == "相同来源在回收站"
    confirmation = client.get(base + "/trash/empty-preview", headers=headers).json()["confirmation"]
    assert client.post(base + "/trash/empty", headers=headers, json={"confirmation": confirmation}).status_code == 204
    assert preview(client, base, headers, sources, content, destination_id=destination["id"], conflicts="rename").json()["pages"] == 1


def test_import_revalidates_workspace_owner_destination_and_stage(tree, database):
    client, auth, headers, base = tree
    sibling_id = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=sibling_id, owner_id=auth.owner_id, name="其他空间"))
    finally:
        engine.dispose()
    sibling = f"/api/workspaces/{sibling_id}"
    source = staged(client, base, headers, {"甲.md": "正文"})
    data = {"甲.md": make_blocks("正文")}
    folder = create_node(client, sibling + "/nodes", headers, "folder", "外部位置")
    assert preview(client, base, headers, source, data, destination_id=folder["id"]).status_code == 404
    assert preview(client, sibling, headers, source, data).status_code == 404
    local = create_node(client, base + "/nodes", headers, "folder", "本空间")
    current = preview(client, base, headers, source, data, destination_id=local["id"]).json()
    assert apply(client, sibling, headers, current["preview_id"]).status_code == 404
    outsider = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, outsider) as other:
        assert apply(other, base, credentials(outsider), current["preview_id"]).status_code == 404
        assert other.post(base + "/markdown/import/sources", headers=credentials(outsider), content=b"invalid").status_code == 404
    assert client.delete(f"{base}/nodes/{local['id']}", headers=headers).status_code == 204
    assert apply(client, base, headers, current["preview_id"]).status_code == 409
    assert client.get(base + "/nodes", headers=headers).json() == []


def test_import_rolls_back_on_index_failure_and_serializes_repeated_apply(tree, database):
    client, auth, headers, base = tree
    workspace_id = UUID(base.rsplit("/", 1)[1])
    raw = json.dumps({"files": [{"name": "一.md", "content": "一"}, {"name": "二.md", "content": "二"}]}).encode()
    package = parse_files(raw)
    request = PreviewRequest.model_validate({
        "source_id": uuid4(), "documents": [
            {"path": "一.md", "blocks": link_blocks("./二.md")}, {"path": "二.md", "blocks": make_blocks("二")},
        ],
    })
    engine = build_engine(database)
    service = KnowledgeTreeService(engine)
    try:
        plan = prepare_import(service, auth.owner_id, workspace_id, request, package)

        def fail_index(_conn, _cursor, statement, *_):
            if statement.upper().startswith("INSERT INTO PAGE_LINKS"):
                raise RuntimeError("intentional import rollback")

        event.listen(engine, "before_cursor_execute", fail_index)
        with pytest.raises(RuntimeError, match="intentional import rollback"):
            apply_import(service, auth.owner_id, workspace_id, plan)
        event.remove(engine, "before_cursor_execute", fail_index)
        assert client.get(base + "/nodes", headers=headers).json() == []

        def attempt():
            try:
                return len(apply_import(service, auth.owner_id, workspace_id, plan)["created"])
            except TransferError as error:
                assert error.status == 409
                return 0

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(lambda _: attempt(), range(2))) == [0, 2]
        assert len(client.get(base + "/nodes", headers=headers).json()) == 2
    finally:
        engine.dispose()


def test_relative_targets_are_portable_and_cannot_escape_the_package():
    assert relative_target("资料/A.md", "../%E7%9B%AE%E6%A0%87.md#section") == ("目标.md", True)
    assert relative_target("资料/A.md", "./A.md") == ("资料/A.md", False)
    assert relative_target("资料/A.md", "../../其他.md") == (None, False)
    assert relative_target("资料/A.md", "%2Fother.md") == (None, False)
