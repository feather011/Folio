"""使用真实服务和隔离数据库验证四个工作区与合法引用夹具。"""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from eval.aq06.final_retest_fixture import build_workspaces
from eval.aq06.final_retest_collect import payload, tasks
from folio.document_citation_service import resolve_document_citation
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService
from folio.page_links import PageLinkRow
from tests.conftest import database  # noqa: F401
from tests.db import migrate


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_four_real_workspaces_and_approved_revision_citation(database):
    migrate(database, "head")
    engine = build_engine(database)
    try:
        fixtures = build_workspaces(engine)
        assert len(fixtures) == 4
        actors = [entry["actor"] for entry in fixtures.values()]
        assert len({a.owner_id for a in actors}) == len({a.workspace_id for a in actors}) == 4
        rich = fixtures["cursor-rich-text"]
        tree = KnowledgeTreeService(engine)
        actor = rich["actor"]
        page = tree.read_page(actor.owner_id, actor.workspace_id, rich["pages"]["target"])
        assert page.version == 2
        assert [item["type"] for item in page.blocks[0]["content"]] == ["link", "text", "folioCitation"]
        with Session(engine) as db:
            resolution = resolve_document_citation(db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                page_id=rich["pages"]["target"], revision=2, citation_id=rich["citation_id"])
            assert resolution.status == "available" and resolution.sources[0].page_id == rich["pages"]["source"]
            organization = fixtures["relationship-advice"]
            assert db.scalar(select(PageLinkRow).where(
                PageLinkRow.workspace_id == organization["actor"].workspace_id,
                PageLinkRow.source_page_id == organization["pages"]["索引"],
                PageLinkRow.target_page_id == organization["pages"]["引用"])) is not None
        org = fixtures["relationship-advice"]
        assert [x.name for x in tree.list_tags(org["actor"].owner_id, org["actor"].workspace_id,
                                               org["pages"]["索引"])] == ["检索"]
        for task in tasks():
            if task.get("scope") not in ("selection", "cursor"):
                continue
            entry = fixtures[task["id"]]
            post = payload(task, entry, engine)
            segment = post["editable_anchor"]["segments"][0]
            doc = tree.read_page(entry["actor"].owner_id, entry["actor"].workspace_id, entry["pages"]["target"])
            content = doc.blocks[segment["block_path"][0]]["content"][segment["text_path"][1]]["text"]
            assert content[segment["start_cp"]:segment["end_cp"]] == segment["expected_text"]
            assert post["editable_anchor"]["revision_number"] == doc.version
        selected = fixtures["local-polish"]
        actor = selected["actor"]
        selected_doc = tree.read_page(actor.owner_id, actor.workspace_id, selected["pages"]["target"])
        assert selected_doc.blocks[1]["content"][0]["text"] == tasks()[0]["selected_text"]
        research = fixtures["follow-up"]
        actor = research["actor"]
        actual_bodies = [tree.read_page(actor.owner_id, actor.workspace_id, research["pages"][name])
                         .blocks[0]["content"][0]["text"] for name in ("晨场", "午场")]
        assert actual_bodies == tasks()[2]["documents"]
        for spec in tasks()[3]["documents"]:
            actor = org["actor"]
            actual = tree.read_page(actor.owner_id, actor.workspace_id, org["pages"][spec["topic"]])
            assert actual.blocks[0]["content"][0]["text"] == spec["body"]
    finally:
        engine.dispose()
