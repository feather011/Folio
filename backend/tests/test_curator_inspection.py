import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic_ai import ModelRetry
from sqlalchemy import update
from sqlalchemy.orm import Session

from folio.agent_runtime.run_domain import RunState
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.source_ledger import SourceLedger
from folio.agent_runtime.tool_adapter import (
    ToolDependencies, compare_pages, inspect_knowledge, read_page, recommend_organization,
)
from folio.curator_inspection import CuratorInspectionService, _canonical_blocks
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, WorkspaceNodeRow
from folio.page_links import PageLinkRow
from folio.run_tool_gateway import RunToolGateway
from folio.source_access import SourceUnavailable
from folio.session_service import SessionApplicationService, SessionNotFound
from folio.workspace_tags import TagName
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401


def _blocks(text, block_id="body"):
    return [{"id": block_id, "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": text, "styles": {}}], "children": []}]


def _curator_run(engine, actor, context_id, session_id, service, *, mentions=(), disable_search=False):
    sessions = SessionApplicationService(engine)
    current = sessions.get(actor, context_id, session_id)
    configured = sessions.set_mode(
        actor, context_id, session_id, expected_config_version=current.config_version, mode_id="curator",
    )
    if disable_search:
        sessions.put_search_override(actor, context_id, session_id,
            expected_override_version=configured.override_version, mode_id="curator", scope_mode="disabled",
            keyword_enabled=False, semantic_enabled=False)
    admission = service.admit(actor, context_id, session_id, uuid4(), capability_ids=None, mentions=mentions)
    start_run(service, actor, context_id, session_id, admission.run_id)
    return admission


def test_inspection_uses_only_frozen_scope_and_reports_deterministic_findings(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Selected"))
    first = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="page", title="Duplicate title", parent_id=folder.id))
    second = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="page", title="Duplicate title", parent_id=folder.id))
    third = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Outside"))
    tree.save_page(actor.owner_id, actor.workspace_id, first.id, PageEdit(version=1, blocks=_blocks("same text", "one")))
    tree.save_page(actor.owner_id, actor.workspace_id, second.id, PageEdit(version=1, blocks=_blocks("same text", "two")))
    tree.save_page(actor.owner_id, actor.workspace_id, third.id, PageEdit(version=1, blocks=_blocks("same text", "three")))
    tag = tree.write_tag(actor.owner_id, actor.workspace_id, TagName(name="kept"))
    tree.set_page_tag(actor.owner_id, actor.workspace_id, first.id, tag.id, True)
    with Session(engine) as db, db.begin():
        db.add(PageLinkRow(workspace_id=actor.workspace_id, source_page_id=first.id, target_page_id=second.id))
        db.add(PageLinkRow(workspace_id=actor.workspace_id, source_page_id=first.id, target_page_id=uuid4()))

    orphan = tree.create_node(actor.owner_id, actor.workspace_id,
                               NodeCreate(kind="page", title="Orphan", parent_id=folder.id))
    tree.save_page(actor.owner_id, actor.workspace_id, orphan.id, PageEdit(version=1, blocks=_blocks("orphan body")))
    run = _curator_run(engine, actor, context_id, session_id, service,
                       mentions=((folder.id, "folder"),), disable_search=True)
    result = RunToolGateway(service).inspect_knowledge(actor, context_id, session_id, run.run_id, fence=1)
    kinds = [finding.kind for finding in result.findings]
    assert set(result.scoped_page_ids) == {first.id, second.id, orphan.id}
    assert "untagged_page" in kinds
    assert "repeated_title" in kinds
    assert "exact_duplicate" in kinds
    assert "broken_link" in kinds
    assert "orphan_page" in kinds
    assert all(source.page_id in {first.id, second.id, orphan.id}
               for finding in result.findings for source in finding.sources)
    assert result.coverage.status == "complete"
    # The scan is read-only; its deterministic duplicate is only a comparison candidate.
    assert tree.read_page(actor.owner_id, actor.workspace_id, first.id).blocks == _blocks("same text", "one")


def test_inspection_marks_trashed_frozen_source_unavailable_without_content(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Private former title"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=_blocks("secret body")))
    run = _curator_run(engine, actor, context_id, session_id, service, mentions=((page.id, "page"),))
    tree.delete_node(actor.owner_id, actor.workspace_id, page.id)
    result = RunToolGateway(service).inspect_knowledge(actor, context_id, session_id, run.run_id, fence=1)
    assert result.coverage.status == "partial"
    assert result.coverage.unavailable_page_count == 1
    assert all("secret body" not in finding.summary for finding in result.findings)


def test_inspection_reports_active_page_with_trashed_parent_as_tree_anomaly(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Folder"))
    page = tree.create_node(actor.owner_id, actor.workspace_id,
                            NodeCreate(kind="page", title="Child", parent_id=folder.id))
    run = _curator_run(engine, actor, context_id, session_id, service, mentions=((page.id, "page"),))
    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, folder.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, folder.id, "subtree", preview.confirmation)
    # Inject a broken active/parent lifecycle relation to exercise the scanner's
    # defensive invariant check; normal Knowledge transactions keep both states aligned.
    with Session(engine) as db, db.begin():
        db.execute(update(WorkspaceNodeRow).where(WorkspaceNodeRow.id == page.id)
                   .values(trash_entry_id=None))
    result = RunToolGateway(service).inspect_knowledge(actor, context_id, session_id, run.run_id, fence=1)
    assert "tree_anomaly" in [finding.kind for finding in result.findings]


def test_inspection_requires_curator_capability_and_authenticated_owner(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Authorized"))
    current = SessionApplicationService(engine).get(actor, context_id, session_id)
    SessionApplicationService(engine).set_mode(
        actor, context_id, session_id, expected_config_version=current.config_version, mode_id="curator",
    )
    admission = service.admit(actor, context_id, session_id, uuid4(), capability_ids=(),
                              mentions=((page.id, "page"),))
    start_run(service, actor, context_id, session_id, admission.run_id)
    gateway = RunToolGateway(service)
    with pytest.raises(PermissionError):
        gateway.inspect_knowledge(actor, context_id, session_id, admission.run_id, fence=1)
    with pytest.raises(SessionNotFound):
        gateway.inspect_knowledge(actor.model_copy(update={"owner_id": uuid4()}), context_id,
                                  session_id, admission.run_id, fence=1)


def test_inspection_tool_keeps_uuid_identities_for_final_source_revalidation(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Ledger UUID"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id,
                   PageEdit(version=1, blocks=_blocks("deterministic inspection metadata")))
    run = _curator_run(engine, actor, context_id, session_id, service, mentions=((page.id, "page"),))
    ledger = SourceLedger()
    deps = ToolDependencies(
        actor=actor, context_id=context_id, session_id=session_id, run_id=run.run_id, fence=1,
        gateway=RunToolGateway(service), ledger=ledger, capability_ids=("inspect_knowledge",),
    )
    output = asyncio.run(inspect_knowledge(SimpleNamespace(deps=deps)))

    assert output["findings"]
    assert all(isinstance(entry.page_id, UUID) and isinstance(entry.revision_id, UUID)
               for entry in ledger.entries)
    # Final commit performs this same authoritative check. Passing a JSON string
    # here used to raise a SQLAlchemy StatementError on SQLite and roll back the Run.
    with service.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                               session_id=session_id, write=True) as db:
        row = service.require_fence_in_uow(db, run.run_id, session_id=session_id, fence=1,
                                           allowed_states=frozenset({"running"}))
        service.validate_ledger_in_uow(db, actor, row, ledger)


def test_page_body_canonicalization_ignores_generated_block_ids_but_preserves_content():
    assert _canonical_blocks(_blocks("e\u0301", "random-a")) == _canonical_blocks(_blocks("é", "random-b"))
    assert _canonical_blocks(_blocks("content", "random-a")) != _canonical_blocks(_blocks("other", "random-b"))


def test_compare_pages_reads_exact_frozen_revisions_and_rejects_stale_page(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    first = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Comparison A"))
    second = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Comparison B"))
    tree.save_page(actor.owner_id, actor.workspace_id, first.id, PageEdit(version=1, blocks=_blocks("Alpha content")))
    tree.save_page(actor.owner_id, actor.workspace_id, second.id, PageEdit(version=1, blocks=_blocks("Beta content")))
    run = _curator_run(engine, actor, context_id, session_id, service)
    gateway = RunToolGateway(service)
    ledger = SourceLedger()
    deps = ToolDependencies(actor=actor, context_id=context_id, session_id=session_id,
                            run_id=run.run_id, fence=1, gateway=gateway, ledger=ledger,
                            capability_ids=("compare_pages",), mode_id="curator")
    result = asyncio.run(compare_pages(SimpleNamespace(deps=deps), page_ids=(first.id, second.id)))
    assert {item["excerpt"] for item in result["pages"]} == {"Alpha content", "Beta content"}
    assert all(item["source_id"] for item in result["pages"])

    tree.save_page(actor.owner_id, actor.workspace_id, first.id, PageEdit(version=2, blocks=_blocks("Newer")))
    with pytest.raises(SourceUnavailable):
        gateway.compare_pages(actor, context_id, session_id, run.run_id, fence=1,
                             page_ids=(first.id, second.id))


def test_comparison_excerpt_retains_exact_fragment_locations(run_admission_db):
    from folio.evidence_domain import validate_candidate
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    first = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='A'))
    second = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='B'))
    blocks = _blocks('第一段😀', 'one') + _blocks('第二段证据', 'two')
    tree.save_page(actor.owner_id, actor.workspace_id, first.id, PageEdit(version=1, blocks=blocks))
    tree.save_page(actor.owner_id, actor.workspace_id, second.id, PageEdit(version=1, blocks=_blocks('另外资料')))
    run = _curator_run(engine, actor, context_id, session_id, service)
    ledger = SourceLedger()
    deps = ToolDependencies(actor=actor, context_id=context_id, session_id=session_id,
                            run_id=run.run_id, fence=1, gateway=RunToolGateway(service), ledger=ledger,
                            capability_ids=('compare_pages',), mode_id='curator')
    result = asyncio.run(compare_pages(SimpleNamespace(deps=deps), page_ids=(first.id, second.id)))
    page = next(p for p in result['pages'] if p['page_id'] == str(first.id))
    entry = ledger.entry(UUID(page['source_id']))
    assert entry.granularity == 'fragment'
    assert len(entry.spans) == 2
    assert {span.block_id for span in entry.spans} == {'one', 'two'}
    candidate = ledger.evidence_candidate(UUID(page['source_id']), retention_basis='cited')
    assert [span.text for span in validate_candidate(candidate, blocks)] == ['第一段😀', '第二段证据']


def test_comparison_excerpt_truncation_retains_only_visible_source():
    from folio.run_tool_gateway import _comparison_excerpt
    from folio.evidence_domain import EvidenceCandidate, validate_candidate
    blocks = _blocks('  中文😀后续未发送  ', 'one') + _blocks('未发送', 'two')
    excerpt, spans = _comparison_excerpt(blocks, limit=3)
    assert excerpt == '中文😀'
    assert len(spans) == 1 and spans[0].start_cp == 2 and spans[0].end_cp == 5
    candidate = EvidenceCandidate(page_id=uuid4(), revision_id=uuid4(), granularity='fragment',
                                  retention_basis='cited', spans=spans)
    assert [item.text for item in validate_candidate(candidate, blocks)] == ['中文😀']


def test_recommendation_preserves_multiple_fragments_from_same_revision(run_admission_db):
    from hashlib import sha256
    from folio.evidence_domain import EvidenceSpan
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind='page', title='A'))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1,
                   blocks=_blocks('甲', 'one') + _blocks('乙', 'two')))
    run = _curator_run(engine, actor, context_id, session_id, service)
    frozen = next(item for item in run.basis.effective_sources if item.page_id == page.id)
    ledger = SourceLedger()
    refs = []
    for index, block_id, text in [(0, 'one', '甲'), (1, 'two', '乙')]:
        span = EvidenceSpan(block_id=block_id, block_path=(index,), text_path=('content', 0, 'text'),
                            start_cp=0, end_cp=1, fragment_hash=sha256(text.encode()).hexdigest())
        refs.append(ledger.register_formal(origin='tool', page_id=page.id, revision_id=frozen.revision_id,
                                           granularity='fragment', spans=(span,)))
    deps = ToolDependencies(actor=actor, context_id=context_id, session_id=session_id,
        run_id=run.run_id, fence=1, gateway=RunToolGateway(service), ledger=ledger,
        capability_ids=('recommend_organization',), mode_id='curator')
    result = asyncio.run(recommend_organization(SimpleNamespace(deps=deps), kind='suggested_tag',
        summary='整理主题', source_ids=tuple(refs), suggested_value='主题'))
    sources = result['recommendation']['sources']
    assert len(sources) == 1
    assert {item['block_id'] for item in sources[0]['spans']} == {'one', 'two'}
    from folio.agent_runtime.final_output import finish_curator_answer, resolve_answer_citations
    answer = finish_curator_answer('已完成分析', None, ledger, deps.curator_recommendations)
    evidence, _, citations = resolve_answer_citations(answer, ledger)
    assert len(evidence) == len(citations) == 1
    assert {span.block_id for span in evidence[0].spans} == {'one', 'two'}


def test_curator_recommendation_requires_actual_read_source_and_is_run_local(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    first = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Topic A"))
    second = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Topic B"))
    for page, body in ((first, "A verified shared topic"), (second, "A verified shared topic")):
        tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=_blocks(body)))
    run = _curator_run(engine, actor, context_id, session_id, service)
    gateway, ledger = RunToolGateway(service), SourceLedger()
    deps = ToolDependencies(actor=actor, context_id=context_id, session_id=session_id,
                            run_id=run.run_id, fence=1, gateway=gateway, ledger=ledger,
                            capability_ids=("recommend_organization",), mode_id="curator")
    ctx = SimpleNamespace(deps=deps)
    read_a = asyncio.run(read_page(ctx, page_id=first.id))
    read_b = asyncio.run(read_page(ctx, page_id=second.id))
    result = asyncio.run(recommend_organization(
        ctx, kind="suggested_link", summary="两篇页面讨论同一主题，可以考虑建立关联。",
        source_ids=(UUID(read_a["source_id"]), UUID(read_b["source_id"])),
    ))
    assert result["status"] == "recommendation_staged"
    assert result["recommendation_scope"] == "run_only"
    assert result["curation_plan_status"] == "not_staged"
    assert len(deps.curator_recommendations) == 1
    assert len(deps.curator_recommendations[0].sources) == 2
    alias_result = asyncio.run(recommend_organization(
        ctx, kind="suggested_link", summary="两篇页面讨论同一主题，可以考虑建立关联。",
        source_ids=(ledger.alias_for(UUID(read_a['source_id'])), ledger.alias_for(UUID(read_b['source_id']))),
    ))
    assert len(alias_result['recommendation']['sources']) == 2
    other_run = SourceLedger()
    other_source = other_run.register_formal(origin='tool', page_id=first.id,
        revision_id=ledger.entry(UUID(read_a['source_id'])).revision_id, granularity='page')
    with pytest.raises(ModelRetry):
        asyncio.run(recommend_organization(ctx, kind='suggested_tag', summary='跨运行来源',
            suggested_value='tag', source_ids=(other_run.alias_for(other_source),)))
    replay = asyncio.run(recommend_organization(
        ctx, kind="suggested_link", summary="两篇页面讨论同一主题，可以考虑建立关联。",
        source_ids=(UUID(read_a["source_id"]), UUID(read_b["source_id"])),
    ))
    assert replay["recommendation"]["recommendation_id"] == result["recommendation"]["recommendation_id"]
    assert len(deps.curator_recommendations) == 1

    # 读取和比较同一页面会产生不同的来源 ID，建议仍只保留一份页面来源。
    compared = asyncio.run(compare_pages(SimpleNamespace(deps=deps), page_ids=(first.id, second.id)))
    first_compare = next(item["source_id"] for item in compared["pages"] if item["page_id"] == str(first.id))
    combined = asyncio.run(recommend_organization(
        ctx, kind="suggested_link", summary="重复读取的来源仍支持关联建议。",
        source_ids=(UUID(read_a["source_id"]), UUID(first_compare), UUID(read_b["source_id"])),
    ))
    assert len(combined["recommendation"]["sources"]) == 2
    repeated = asyncio.run(recommend_organization(
        ctx, kind="suggested_link", summary="重复 ID 不应中断有效建议。",
        source_ids=(UUID(read_a["source_id"]), UUID(read_a["source_id"]), UUID(read_b["source_id"])),
    ))
    assert len(repeated["recommendation"]["sources"]) == 2

    metadata_source = ledger.register_formal(origin="tool", page_id=first.id,
        revision_id=ledger.entry(UUID(read_a["source_id"])).revision_id,
        granularity="page", evidence_eligible=False, metadata_only=True)
    with pytest.raises(ModelRetry):
        asyncio.run(recommend_organization(
            ctx, kind="suggested_tag", summary="目录来源不能自动升级。", suggested_value="tag",
            source_ids=(metadata_source,),
        ))
    unread_source = ledger.register_formal(origin="tool", page_id=uuid4(),
        revision_id=uuid4(), granularity="page", evidence_eligible=False, metadata_only=True)
    with pytest.raises(ModelRetry):
        asyncio.run(recommend_organization(
            ctx, kind="suggested_tag", summary="不可由元数据支持。", suggested_value="tag",
            source_ids=(unread_source,),
        ))


def test_curator_folder_destination_is_resolved_inside_workspace(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Research"))
    run = _curator_run(engine, actor, context_id, session_id, service)
    result = RunToolGateway(service).verify_folder_target(
        actor, context_id, session_id, run.run_id, fence=1, folder_id=folder.id,
    )
    assert result["folder_id"] == folder.id
    assert result["path"] == ["Research"]
    with pytest.raises(SourceUnavailable):
        RunToolGateway(service).verify_folder_target(
            actor, context_id, session_id, run.run_id, fence=1, folder_id=uuid4(),
        )


def test_curator_freezes_visible_empty_workspace_folders_for_move_plans(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Page"))
    folder = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Empty destination"))
    run = _curator_run(engine, actor, context_id, session_id, service)
    late = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Created later"))
    gateway = RunToolGateway(service)
    folders = gateway.browse_curator_folders(actor, context_id, session_id, run.run_id, fence=1)
    assert folder.id in {item["folder_id"] for item in folders}
    assert late.id not in {item["folder_id"] for item in folders}
    result = gateway.prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
        action_type="move_node", target_id=page.id, value=str(folder.id), present=None)
    assert result["operation"]["parent_id"] == str(folder.id)
    named = gateway.prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
        action_type="move_node", target_id=page.id, value="Empty destination", present=None)
    assert named["operation"]["parent_id"] == str(folder.id)
    # 当前已在根目录时，空目标不能被当作有效的分类操作。
    with pytest.raises(ValueError, match="already"):
        gateway.prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
            action_type="move_node", target_id=page.id, value=None, present=None)
    with pytest.raises(PermissionError):
        gateway.prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
            action_type="move_node", target_id=page.id, value=str(late.id), present=None)


def test_curator_rejects_ambiguous_destination_names(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="Page"))
    tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Same"))
    tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Same"))
    run = _curator_run(engine, actor, context_id, session_id, service)
    with pytest.raises(ValueError, match="ambiguous"):
        RunToolGateway(service).prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
            action_type="move_node", target_id=page.id, value="Same", present=None)
    from folio.agent_runtime.tool_adapter import stage_curation_plan
    from folio.curation_domain import CurationActionRequest
    from folio.session_domain import FrozenSource
    from pydantic_ai import ModelRetry
    ledger = SourceLedger()
    frozen = next(item for item in run.basis.effective_sources if item.page_id == page.id)
    source_id = ledger.register_formal(origin="tool", page_id=page.id, revision_id=frozen.revision_id,
                                       granularity="page")
    deps = ToolDependencies(actor=actor, context_id=context_id, session_id=session_id,
        run_id=run.run_id, fence=1, gateway=RunToolGateway(service), ledger=ledger,
        capability_ids=("stage_curation_plan",), mode_id="curator", frozen_sources=(
            FrozenSource(page_id=page.id, revision_id=frozen.revision_id,
                         revision_number=frozen.revision_number, title_snapshot=page.title, origin="workspace"),))
    with pytest.raises(ModelRetry, match="folder_id"):
        asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), summary="Move",
            actions=(CurationActionRequest(action_type="move_node", target_id=page.id,
                                           value="Same", source_ids=(source_id,)),)))
    assert deps.curation_plan_candidate is None

    duplicate = CurationActionRequest(action_type="add_tag", target_id=page.id, value="主题",
        source_ids=(source_id, ledger.alias_for(source_id)))
    with pytest.raises(ModelRetry, match="重复"):
        asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), summary="整理", actions=(duplicate,)))

    action = CurationActionRequest(action_type="add_tag", target_id=page.id, value="主题",
                                   source_ids=(ledger.alias_for(source_id),))
    with pytest.raises(ModelRetry, match="摘要"):
        asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps),
            summary=f"补充主题。[[cite:{uuid4()}]]", actions=(action,)))
    assert deps.curation_plan_candidate is None
    asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps),
        summary=f"补充主题。[[cite:{ledger.alias_for(source_id)}]]", actions=(action,)))
    assert deps.curation_plan_candidate.summary == "补充主题。"
    assert deps.curation_plan_candidate.actions[0].sources[0].revision_id == frozen.revision_id
    assert deps.curator_recommendations == []  # 真实 Gateway 可直接暂存方案，无须先创建重复建议。


def test_curation_plan_unknown_source_returns_recoverable_feedback():
    import asyncio
    from types import SimpleNamespace
    from pydantic_ai import ModelRetry
    from folio.agent_runtime.tool_adapter import stage_curation_plan
    from folio.curation_domain import CurationActionRequest

    deps = SimpleNamespace(mode_id='curator', capability_ids=('stage_curation_plan',),
                           curation_plan_candidate=None, frozen_sources=(), ledger=SourceLedger())
    action = CurationActionRequest(action_type='set_tag', target_id=uuid4(), source_ids=(uuid4(),),
                                   value='主题', present=True)
    with pytest.raises(ModelRetry, match='来源'):
        asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), summary='整理', actions=(action,)))
    assert deps.curation_plan_candidate is None


def test_curation_plan_rejects_metadata_even_when_eligible_flag_is_set():
    from pydantic_ai import ModelRetry
    from folio.agent_runtime.tool_adapter import stage_curation_plan
    from folio.curation_domain import CurationActionRequest

    ledger = SourceLedger()
    page_id = uuid4()
    source_id = ledger.register_formal(origin='tool', page_id=page_id, revision_id=uuid4(),
                                       granularity='page', metadata_only=True)
    deps = SimpleNamespace(mode_id='curator', capability_ids=('stage_curation_plan',),
                           curation_plan_candidate=None, frozen_sources=(), ledger=ledger)
    action = CurationActionRequest(action_type='set_tag', target_id=page_id, source_ids=(source_id,),
                                   value='主题', present=True)
    with pytest.raises(ModelRetry, match='实际读取'):
        asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), summary='整理', actions=(action,)))
    assert deps.curation_plan_candidate is None


def test_curator_folder_mentions_do_not_disclose_or_authorize_other_folders(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    selected = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Selected"))
    inside = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="folder", title="Empty nested", parent_id=selected.id))
    page = tree.create_node(actor.owner_id, actor.workspace_id,
                            NodeCreate(kind="page", title="Page", parent_id=selected.id))
    outside = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Outside"))
    run = _curator_run(engine, actor, context_id, session_id, service, mentions=((selected.id, "folder"),))
    gateway = RunToolGateway(service)
    folders = gateway.browse_curator_folders(actor, context_id, session_id, run.run_id, fence=1)
    assert {item["folder_id"] for item in folders} == {selected.id, inside.id}
    with pytest.raises(PermissionError):
        gateway.prepare_curation_operation(actor, context_id, session_id, run.run_id, fence=1,
            action_type="move_node", target_id=page.id, value=str(outside.id), present=None)


def test_large_scope_stops_at_scan_budget_and_never_claims_complete(database):
    from sqlalchemy import create_engine
    from tests.db import migrate

    migrate(database, "head")
    engine = create_engine(database)
    scope = [{"page_id": str(uuid4()), "revision_id": str(uuid4()), "revision_number": 1}
             for _ in range(501)]
    try:
        with Session(engine) as db:
            result = CuratorInspectionService().inspect_in_uow(
                db, workspace_id=uuid4(), frozen_sources=scope,
                permitted_page_ids={item["page_id"] for item in scope},
            )
        assert result.coverage.scope_page_count == 501
        assert result.coverage.inspected_page_count == 0
        assert result.coverage.status == "partial"
        assert result.coverage.stop_reason == "page_limit"
    finally:
        engine.dispose()


@pytest.mark.parametrize('page_count', [3, 30, 60, 501])
def test_actual_inspection_scope_sizes_are_bounded(database, page_count):
    from sqlalchemy import create_engine
    from folio.knowledge_tree import PageRevisionRow
    from folio.workspaces import WorkspaceService
    from tests.db import migrate
    migrate(database, 'head')
    engine = create_engine(database)
    workspace = WorkspaceService(engine).ensure_default(uuid4())
    scope = []
    try:
        with Session(engine) as db, db.begin():
            for index in range(page_count):
                page, revision = uuid4(), uuid4()
                db.add(WorkspaceNodeRow(id=page, workspace_id=workspace.id, kind='page',
                                        title=f'Page {index}', current_revision=1))
                scope.append({'page_id': str(page), 'revision_id': str(revision), 'revision_number': 1})
            # PostgreSQL 强制外键；先写父行，再批量写隔离测试修订。
            db.flush()
            for index, item in enumerate(scope):
                db.add(PageRevisionRow(page_id=UUID(item['page_id']), revision=1,
                                       revision_id=UUID(item['revision_id']), blocks=_blocks(f'内容 {index}')))
        with Session(engine) as db:
            report = CuratorInspectionService().inspect_in_uow(db, workspace_id=workspace.id,
                frozen_sources=scope, permitted_page_ids={item['page_id'] for item in scope})
        assert report.coverage.scope_page_count == page_count
        assert report.coverage.inspected_page_count == min(page_count, 500)
        if page_count > 500:
            assert report.coverage.status == 'partial' and report.coverage.stop_reason == 'page_limit'
    finally:
        engine.dispose()
