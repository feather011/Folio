"""独立合成评测夹具。数据经 Knowledge 和 Proposal 领域服务创建。"""
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.document_citation_domain import DocumentCitation, DocumentCitationSource
from folio.document_citation_service import resolve_document_citation
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow, TagName
from folio.proposal_domain import ProposalCandidate, ProposalSource
from folio.proposal_service import ProposalApplicationService
from folio.session_domain import (FrozenSource, PersistedBusinessMessage, PersistedHistoryBundle,
                                  SessionRunBasis, SuccessfulTurnCommit)
from folio.session_models import RunInputSnapshotRow
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService


def paragraph(block_id, text):
    return {"id": block_id, "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": text, "styles": {}}]}


def _revision(engine, page, version):
    with Session(engine) as db:
        return db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == page, PageRevisionRow.revision == version))


def _page(tree, actor, title, blocks):
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title=title))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=blocks))
    return page.id


def _citation_page(engine, tree, actor):
    source = _page(tree, actor, "填写依据", [paragraph("source", "根据实际情况填写检查结果。")])
    source_revision = _revision(engine, source, 2)
    target = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="检查记录")).id
    target_revision = _revision(engine, target, 1)
    citation_id = uuid4()
    blocks = [{"id": "rich", "type": "paragraph", "props": {}, "children": [], "content": [
        {"type": "link", "href": "https://example.org/checklist", "content": [
            {"type": "text", "text": "检查清单", "styles": {"bold": True}}]},
        {"type": "text", "text": "请记录结果", "styles": {}},
        {"type": "folioCitation", "props": {"documentCitationId": str(citation_id), "displayLabel": "[1]"}},
    ]}]
    session_service = SessionApplicationService(engine)
    session = session_service.create_for_workspace(actor)
    snapshot = uuid4()
    with Session(engine) as db, db.begin():
        db.add(RunInputSnapshotRow(id=snapshot, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
            session_id=session.id, schema_version=1, basis={"fixture": True}, fingerprint="a" * 64))
    basis = SessionRunBasis(context_snapshot_id=snapshot, context_snapshot_fingerprint="a" * 64,
        context_config_version=1, session_config_version=1, session_override_version=1,
        mode="research", capability_ids=("read_page",), search_policy={"research": {
            "scope_mode": "workspace", "keyword_enabled": True, "semantic_enabled": True}},
        effective_sources=(FrozenSource(page_id=source, revision_id=source_revision, revision_number=2,
                                        title_snapshot="填写依据", origin="workspace"),
                           FrozenSource(page_id=target, revision_id=target_revision, revision_number=1,
                                        title_snapshot="检查记录", origin="workspace")))
    candidate = ProposalCandidate(target_page_id=target, base_revision_id=target_revision,
        blocks=tuple(blocks), retention_class="source_bound",
        required_sources=(ProposalSource(page_id=source, revision_id=source_revision),),
        document_citations=(DocumentCitation(citation_id=citation_id, sources=(
            DocumentCitationSource(source_id=uuid4(), source_kind="internal", page_id=source,
                                   revision_id=source_revision, granularity="page"),)),))
    commit = SuccessfulTurnCommit(run_id=uuid4(), expected_history_version=0, basis=basis,
        user_message=PersistedBusinessMessage(role="user", content="建立引用夹具", retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content=None, retention_state="omitted", retention_class="unknown"),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0, omission_reason="policy"),
        proposals=(candidate,))
    result = session_service.commit_successful_turn(actor, None, session.id, commit)
    accepted = ProposalApplicationService(engine).accept(actor, None, session.id, result.proposal_ids[0],
                                                          expected_status_version=1)
    if accepted.status != "accepted":
        raise ValueError("Fixture citation proposal was not accepted")
    with Session(engine) as db:
        resolved = resolve_document_citation(db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                                             page_id=target, revision=2, citation_id=citation_id)
    if resolved.status != "available" or resolved.sources[0].revision_id != source_revision:
        raise ValueError("Fixture document citation is unavailable")
    return target, source, citation_id


def build_workspaces(engine):
    """每个场景使用独立所有者、Workspace 及正式领域写入。"""
    results = {}
    for name in ("local-polish", "cursor-rich-text", "follow-up", "relationship-advice"):
        owner = uuid4()
        actor = ActorIdentity(owner_id=owner, workspace_id=WorkspaceService(engine).ensure_default(owner).id)
        tree = KnowledgeTreeService(engine)
        entry = {"actor": actor, "pages": {}}
        if name == "local-polish":
            entry["pages"]["target"] = _page(tree, actor, "设备检查", [paragraph("before", "保留这一段。"),
                paragraph("selected", "设备每周二检查一次，发现异常时暂停使用，不得自行拆卸。"),
                paragraph("after", "后续记录保持原样。")])
        elif name == "cursor-rich-text":
            target, source, citation = _citation_page(engine, tree, actor)
            entry["pages"] = {"target": target, "source": source}
            entry["citation_id"] = citation
        elif name == "follow-up":
            for title, body in (("晨场", "晨场 9:00 开始，迟到观众等工作人员引导后入场。"),
                                ("午场", "午场 14:00 开始，开场后停止入场。")):
                entry["pages"][title] = _page(tree, actor, title, [paragraph(title, body)])
        else:
            source = _page(tree, actor, "引用", [paragraph("ref", "引用记录页面和正文版本，资料修改后仍可定位当时的原文。")])
            link = {"type": "folioPageLink", "props": {"pageId": str(source), "titleSnapshot": "引用"}}
            block = paragraph("index", "检索索引记录页面的正文版本，正文修改后需要更新索引。")
            block["content"].append(link)
            target = _page(tree, actor, "索引", [block])
            tag = tree.write_tag(actor.owner_id, actor.workspace_id, TagName(name="检索"))
            tree.set_page_tag(actor.owner_id, actor.workspace_id, target, tag.id, True)
            garden = _page(tree, actor, "园艺", [paragraph("garden", "薄荷喜欢湿润的土壤，浇水前先检查土壤湿度。")])
            entry["pages"] = {"索引": target, "引用": source, "园艺": garden}
        results[name] = entry
    return results
