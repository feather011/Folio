from secrets import token_hex
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.document_citation_models import DocumentCitationSourceRow, DocumentRevisionCitationRow
from folio.document_citation_service import (
    persist_page_revision_citations, resolve_document_citation,
)
from folio.editing_draft_domain import DraftDocumentCitation, DraftDocumentCitationSource
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_workspaces import credentials, workspace_client


def _citation_blocks(citation_id):
    return [{
        "id": "body", "type": "paragraph", "props": {},
        "content": [
            {"type": "text", "text": "结论", "styles": {}},
            {"type": "folioCitation", "props": {
                "documentCitationId": str(citation_id), "displayLabel": "[1]",
            }},
        ], "children": [],
    }]


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_document_citation_survives_revision_restore_but_source_delete_hides_content(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    tree = KnowledgeTreeService(engine)
    source = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="来源资料"))
    destination = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="研究结论"))
    source_revision = tree.read_page(auth.owner_id, workspace.id, source.id)
    with Session(engine) as db, db.begin():
        exact_source_revision_id = db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == source.id,
            PageRevisionRow.revision == source_revision.version,
        ))
        destination_revision_id = db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == destination.id, PageRevisionRow.revision == 1,
        ))
        assert destination_revision_id is not None
        citation_id = uuid4()
        blocks = _citation_blocks(citation_id)
        db.get_one(PageRevisionRow, (destination.id, 1)).blocks = blocks
        candidate = DraftDocumentCitation(
            citation_id=citation_id,
            sources=(DraftDocumentCitationSource(
                source_id=uuid4(), source_kind="internal", page_id=source.id,
                revision_id=exact_source_revision_id, granularity="page",
            ),),
        )
        persist_page_revision_citations(
            db, owner_id=auth.owner_id, workspace_id=workspace.id,
            session_id=uuid4(), turn_id=uuid4(), page_id=destination.id,
            revision=1, blocks=blocks, citations=(candidate,),
        )

    resolved = _resolve(engine, auth.owner_id, workspace.id, destination.id, 1, citation_id)
    assert resolved.status == "available"
    assert resolved.sources[0].status == "available"
    assert resolved.sources[0].revision_id == exact_source_revision_id
    assert resolved.sources[0].title == "来源资料"

    tree.save_page(auth.owner_id, workspace.id, destination.id,
                   PageEdit.model_validate({"version": 1, "blocks": blocks}))
    assert _resolve(engine, auth.owner_id, workspace.id, destination.id, 2, citation_id).status == "available"
    tree.restore_page(auth.owner_id, workspace.id, destination.id, revision=1, version=2)
    assert _resolve(engine, auth.owner_id, workspace.id, destination.id, 3, citation_id).status == "available"

    preview = tree.preview_delete(auth.owner_id, workspace.id, source.id, "subtree")
    tree.delete_node(auth.owner_id, workspace.id, source.id, "subtree", preview.confirmation)
    assert _resolve(engine, auth.owner_id, workspace.id, destination.id, 3, citation_id).sources[0].status == "unavailable"
    empty = tree.preview_empty_trash(auth.owner_id, workspace.id)
    tree.empty_trash(auth.owner_id, workspace.id, empty.confirmation)
    assert _resolve(engine, auth.owner_id, workspace.id, destination.id, 3, citation_id).sources[0].status == "unavailable"
    with Session(engine) as db:
        assert db.scalar(select(DocumentCitationSourceRow.source_id).where(
            DocumentCitationSourceRow.page_id == source.id,
        )) is not None
        ref = db.scalar(select(DocumentRevisionCitationRow).where(
            DocumentRevisionCitationRow.page_id == destination.id,
            DocumentRevisionCitationRow.revision == 3,
            DocumentRevisionCitationRow.citation_id == citation_id,
        ))
        assert ref is not None
    engine.dispose()


def _resolve(engine, owner_id, workspace_id, page_id, revision, citation_id):
    with Session(engine) as db:
        KnowledgeTreeService(engine)._require_workspace(db, owner_id, workspace_id, lock=True)
        return resolve_document_citation(db, owner_id=owner_id, workspace_id=workspace_id,
                                          page_id=page_id, revision=revision, citation_id=citation_id)


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_external_document_source_deletion_clears_attribution_but_keeps_tombstone(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    tree = KnowledgeTreeService(engine)
    destination = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="page", title="外部来源引用"))
    external_id, citation_id = uuid4(), uuid4()
    with Session(engine) as db, db.begin():
        db.add(DocumentCitationSourceRow(
            source_id=external_id, owner_id=auth.owner_id, workspace_id=workspace.id,
            source_kind="external", external_source_id=external_id, provider="tavily",
            source_url="https://example.com/source", title="公开资料", excerpt="可核对的短引文",
        ))
        db.flush()
        db.add(DocumentRevisionCitationRow(
            page_id=destination.id, revision=1, citation_id=citation_id,
            source_id=external_id, source_order=0,
        ))
    with workspace_client(database, auth) as client:
        base = f"/api/workspaces/{workspace.id}/pages/{destination.id}/revisions/1/citations/{citation_id}"
        removed = client.delete(f"{base}/sources/{external_id}", headers=credentials(auth))
        assert removed.status_code == 204
        unavailable = client.get(base, headers=credentials(auth))
        assert unavailable.status_code == 200 and unavailable.json()["status"] == "unavailable"
    with Session(engine) as db:
        row = db.get_one(DocumentCitationSourceRow, external_id)
        assert row.deleted_at is not None and row.source_url is None and row.title is None and row.excerpt is None
        result = resolve_document_citation(db, owner_id=auth.owner_id, workspace_id=workspace.id,
                                           page_id=destination.id, revision=1, citation_id=citation_id)
        assert result.status == "unavailable"
        assert result.sources[0].source_url is None and result.sources[0].title is None
    engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_multiple_external_citation_quotes_from_one_page_resolve_independently_and_delete(database):
    """One Web Read can support several claims with different exact quotations."""
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    destination = KnowledgeTreeService(engine).create_node(
        auth.owner_id, workspace.id, NodeCreate(kind="page", title="多段外部引用"),
    )
    external_id, first_citation, second_citation = uuid4(), uuid4(), uuid4()
    first_quote = "官方页面中的异常处理示例。"
    second_quote = "官方文档对异常传播的说明。"
    with Session(engine) as db, db.begin():
        db.add(DocumentCitationSourceRow(
            source_id=external_id, owner_id=auth.owner_id, workspace_id=workspace.id,
            source_kind="external", external_source_id=external_id, provider="web",
            source_url="https://example.com/python", title="Python 官方教程",
            excerpt=first_quote,
        ))
        db.flush()
        blocks = []
        for citation_id, quote, block_id in (
            (first_citation, first_quote, "first"),
            (second_citation, second_quote, "second"),
        ):
            db.add(DocumentRevisionCitationRow(
                page_id=destination.id, revision=1, citation_id=citation_id,
                source_id=external_id, source_order=0, excerpt=quote,
            ))
            blocks.append({
                "id": block_id, "type": "paragraph", "props": {},
                "content": [{"type": "folioCitation", "props": {
                    "documentCitationId": str(citation_id), "displayLabel": "[1]",
                }}], "children": [],
            })
        db.get_one(PageRevisionRow, (destination.id, 1)).blocks = blocks

    first = _resolve(engine, auth.owner_id, workspace.id, destination.id, 1, first_citation)
    second = _resolve(engine, auth.owner_id, workspace.id, destination.id, 1, second_citation)
    assert first.sources[0].excerpt == first_quote
    assert second.sources[0].excerpt == second_quote

    with workspace_client(database, auth) as client:
        base = f"/api/workspaces/{workspace.id}/pages/{destination.id}/revisions/1/citations"
        removed = client.delete(
            f"{base}/{first_citation}/sources/{external_id}", headers=credentials(auth),
        )
        assert removed.status_code == 204
        unavailable_first = client.get(f"{base}/{first_citation}", headers=credentials(auth))
        unavailable_second = client.get(f"{base}/{second_citation}", headers=credentials(auth))
        assert unavailable_first.json()["sources"][0]["status"] == "unavailable"
        assert unavailable_second.json()["sources"][0]["status"] == "unavailable"
    with Session(engine) as db:
        rows = db.scalars(select(DocumentRevisionCitationRow).where(
            DocumentRevisionCitationRow.page_id == destination.id,
        )).all()
        assert len(rows) == 2 and all(row.excerpt is None for row in rows)
    engine.dispose()
