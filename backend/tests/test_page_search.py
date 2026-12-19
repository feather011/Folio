from secrets import token_hex
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge import build_engine
from folio.document_citation_service import persist_page_revision_citations
from folio.editing_draft_domain import DraftDocumentCitation, DraftDocumentCitationSource
from folio.knowledge_tree import PageRevisionRow
from folio.page_search import find_page_matches
from folio.workspaces import WorkspaceRow
from tests.test_knowledge_tree import create_node
from tests.test_page_versions import make_blocks
from tests.test_tree_structure import tree
from tests.test_workspaces import credentials, default_path, workspace_client


def search(client, base, headers, q):
    response = client.get(base + "/search", headers=headers, params={"q": q})
    assert response.status_code == 200
    return response.json()


def test_search_matches_title_and_visible_nested_body_text(tree):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "团队资料")
    parent = create_node(client, nodes, headers, "page", "周报", folder["id"])
    body = create_node(client, nodes, headers, "page", "详情", parent["id"])
    title = create_node(client, nodes, headers, "page", "DETAIL 季度目标")
    create_node(client, nodes, headers, "folder", "季度目标目录")
    blocks = [{
        "id": "ignored-annotation", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "前文" * 70, "styles": {}}],
        "children": [{
            "id": "nested", "type": "folioCallout", "props": {"tone": "sage"},
            "content": [
                {"type": "text", "text": "季度", "styles": {"bold": True}},
                {"type": "link", "href": "https://example.invalid/hidden-url", "content": [
                    {"type": "text", "text": "目标: 100%_complete", "styles": {}},
                ]},
            ],
            "children": [],
        }],
    }, {
        "id": "tabular", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [
            {"cells": [[{"type": "text", "text": "旧表格", "styles": {}}]]},
            {"cells": [{"type": "tableCell", "props": {}, "content": [
                {"type": "text", "text": "新表格", "styles": {}},
            ]}]},
        ]},
    }, {"id": "media", "type": "image", "props": {"caption": "媒体说明"}, "children": []}]
    page_url = f"{base}/pages/{body['id']}"
    assert client.put(page_url, headers=headers, json={"version": 1, "blocks": blocks}).status_code == 200

    results = search(client, base, headers, "季度目")
    assert [result["page_id"] for result in results] == [title["id"], body["id"]]
    assert results[0] == {"page_id": title["id"], "title": title["title"], "excerpt": title["title"], "path": []}
    assert results[1]["title"] == "详情"
    assert results[1]["path"] == ["团队资料", "周报"]
    assert "季度目标" in results[1]["excerpt"]
    assert results[1]["excerpt"].startswith("…") and len(results[1]["excerpt"]) <= 122
    assert search(client, base, headers, "detail")[0]["page_id"] == title["id"]
    assert {result["page_id"] for result in search(client, base, headers, "季")} == {title["id"], body["id"]}
    for term in ("旧表格", "新表格", "媒体说明", "%_", "100%_COMPLETE"):
        assert [result["page_id"] for result in search(client, base, headers, term)] == [body["id"]]
    for term in ("hidden-url", "ignored-annotation", "没有结果"):
        assert search(client, base, headers, term) == []


def test_search_tracks_current_revision_path_and_active_status(tree):
    client, _, headers, base = tree
    nodes = base + "/nodes"
    folder = create_node(client, nodes, headers, "folder", "旧目录")
    page = create_node(client, nodes, headers, "page", "旧标题", folder["id"])
    page_url = f"{base}/pages/{page['id']}"
    assert client.put(page_url, headers=headers, json={"version": 1, "blocks": make_blocks("旧版本词")}).status_code == 200
    assert search(client, base, headers, "旧版本词")[0]["path"] == ["旧目录"]
    assert client.put(page_url, headers=headers, json={"version": 2, "blocks": make_blocks("新版本词")}).status_code == 200
    assert search(client, base, headers, "旧版本词") == []
    assert client.patch(f"{nodes}/{page['id']}", headers=headers, json={"title": "新标题"}).status_code == 200
    assert client.patch(f"{nodes}/{page['id']}", headers=headers, json={"parent_id": None}).status_code == 200
    assert search(client, base, headers, "旧标题") == []
    assert search(client, base, headers, "新版本词") == [
        {"page_id": page["id"], "title": "新标题", "excerpt": "新版本词", "path": []},
    ]
    assert client.delete(f"{nodes}/{page['id']}", headers=headers).status_code == 204
    assert search(client, base, headers, "新标题") == []
    assert search(client, base, headers, "新版本词") == []
    entry = client.get(base + "/trash", headers=headers).json()[0]["id"]
    assert client.post(f"{base}/trash/{entry}/restore", headers=headers).status_code == 200
    assert search(client, base, headers, "新版本词")[0]["page_id"] == page["id"]


def test_search_requires_authentication_and_selected_workspace_scope(tree, database):
    client, auth, headers, base = tree
    private = create_node(client, base + "/nodes", headers, "page", "共同关键词 一")
    sibling = uuid4()
    engine = build_engine(database)
    try:
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(id=sibling, owner_id=auth.owner_id, name="同一所有者的其他 Workspace"))
    finally:
        engine.dispose()
    sibling_base = f"/api/workspaces/{sibling}"
    other = create_node(client, sibling_base + "/nodes", headers, "page", "共同关键词 二")
    assert [row["page_id"] for row in search(client, base, headers, "共同关键词")] == [private["id"]]
    assert [row["page_id"] for row in search(client, sibling_base, headers, "共同关键词")] == [other["id"]]

    for unauthorized in ({}, {"Authorization": "Bearer invalid"}):
        assert client.get(base + "/search", headers=unauthorized, params={"q": "共同关键词"}).status_code == 401
    stranger = LocalWorkspaceAuth(uuid4(), token_hex(32))
    foreign_headers = credentials(stranger)
    with workspace_client(database, stranger) as foreign:
        foreign_id = foreign.post(default_path, headers=foreign_headers).json()["id"]
        foreign_base = f"/api/workspaces/{foreign_id}"
        create_node(foreign, foreign_base + "/nodes", foreign_headers, "page", "共同关键词 三")
        assert foreign.get(base + "/search", headers=foreign_headers, params={"q": "共同关键词"}).status_code == 404
        assert client.get(foreign_base + "/search", headers=headers, params={"q": "共同关键词"}).status_code == 404
    for bad_term in (" ", "x" * 121):
        assert client.get(base + "/search", headers=headers, params={"q": bad_term}).status_code == 422


def test_search_returns_the_first_fifty_matches_in_rank_and_id_order():
    rows = [(UUID(int=index), None, "相同标题", make_blocks("目标"))
            for index in range(54, 0, -1)]
    title_id = UUID(int=100)
    rows.append((title_id, None, "目标", []))
    result_ids = [match.page_id for match in find_page_matches(iter(rows), "目标")]
    assert result_ids == [title_id, *(UUID(int=index) for index in range(1, 50))]


def test_search_indexes_math_mermaid_code_and_citation_labels(tree, database):
    client, auth, headers, base = tree
    page = create_node(client, base + "/nodes", headers, "page", "丰富正文")
    source_page = create_node(client, base + "/nodes", headers, "page", "引用来源")
    source_response = client.put(base + f"/pages/{source_page['id']}", headers=headers, json={
        "version": 1, "blocks": make_blocks("可验证引用来源"),
    })
    assert source_response.status_code == 200
    engine = build_engine(database)
    with Session(engine) as db:
        source_revision_id = db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == UUID(source_page["id"]), PageRevisionRow.revision == 2,
        ))
    assert source_revision_id is not None
    citation_id, citation_source_id = uuid4(), uuid4()
    blocks = [
        {"id": "math-inline", "type": "paragraph", "props": {}, "children": [], "content": [
            {"type": "math", "content": "uniqueformula"},
            {"type": "folioCitation", "props": {
                "documentCitationId": str(citation_id), "displayLabel": "unique-source-label",
            }},
        ]},
        {"id": "code", "type": "codeBlock", "props": {"language": "python"}, "children": [],
         "content": [{"type": "text", "text": "unique_code_token = 1", "styles": {}}]},
        {"id": "diagram", "type": "folioMermaid", "props": {
            "label": "unique-diagram-label", "renderedSvg": "<svg>unique_svg_must_not_be_indexed</svg>",
        }, "children": [],
         "content": [{"type": "text", "text": "graph TD\n  A[unique_mermaid_source] --> B", "styles": {}}]},
        {"id": "math-block", "type": "mathBlock", "props": {}, "children": [],
         "content": [{"type": "text", "text": "unique_display_math", "styles": {}}]},
    ]
    # Seed a legitimate immutable Citation mapping on the initial revision;
    # ordinary save must preserve this real source mapping when it copies the
    # anchor into the next Revision.
    with Session(engine) as db, db.begin():
        revision = db.get_one(PageRevisionRow, (UUID(page["id"]), 1))
        revision.blocks = blocks
        persist_page_revision_citations(
            db, owner_id=auth.owner_id,
            workspace_id=UUID(base.rsplit("/", 1)[-1]), session_id=uuid4(), turn_id=uuid4(),
            page_id=UUID(page["id"]), revision=1, blocks=blocks,
            citations=(DraftDocumentCitation(
                citation_id=citation_id,
                sources=(DraftDocumentCitationSource(
                    source_id=citation_source_id, source_kind="internal", page_id=UUID(source_page["id"]),
                    revision_id=source_revision_id, granularity="page",
                ),),
            ),),
        )
    response = client.put(base + f"/pages/{page['id']}", headers=headers, json={"version": 1, "blocks": blocks})
    assert response.status_code == 200
    for term in ("uniqueformula", "unique-source-label", "unique_code_token", "unique-diagram-label",
                 "unique_mermaid_source", "unique_display_math"):
        results = search(client, base, headers, term)
        assert [item["page_id"] for item in results] == [page["id"]], term
    assert search(client, base, headers, "unique_svg_must_not_be_indexed") == []
    engine.dispose()
