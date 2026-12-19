import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.knowledge_tree import (
    KnowledgeItemNotFound, KnowledgeTreeService, NodeCreate, NodePatch, PageRevisionRow, TrashScopeChanged,
    WorkspaceNodeRow,
)
from folio.proposal_models import ProposalRow
from folio.research_report_models import ResearchReportSaveRow
from folio.research_report_service import (
    ResearchReportApplicationService, ResearchReportConflict, ResearchReportSourceUnavailable,
    ResearchReportUnavailable,
)
import folio.session_service as session_service_module
from folio.session_models import SessionMessageRow, SessionMessageSourceRow, SessionTurnRow
from tests.research_model import research_model
from tests.test_agent_runtime_service import DeterministicCounter
from tests.test_research_runtime import research_db


def _wait_for_postgres_lock_waiter(engine, timeout=5):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        with engine.connect() as connection:
            waiting = connection.scalar(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock' "
                "AND pid <> pg_backend_pid()"
            ))
        if waiting:
            return
        sleep(0.025)
    raise AssertionError("competing PostgreSQL transaction never waited on a lock")


def _run_research(engine, actor, session_id):
    model = research_model()
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, None, session_id, uuid4())

    async def execute():
        return [json.loads(line) async for line in runtime.events(
            actor, None, session_id, admission, "研究索引可靠性",
        )]

    events = asyncio.run(execute())
    assert events[-1]["type"] == "run-completed", events[-1]
    report = next(message for message in runtime.sessions.history(actor, None, session_id).messages
                  if message.role == "assistant")
    assert report.retention_state == "source_bound" and report.source_refs
    return report


def _run_external_research(engine, actor, session_id, monkeypatch):
    from hashlib import sha256
    from time import time

    from folio.agent_runtime import web_research
    from folio.agent_runtime.web_research import ReadableWebPage, WebSearchHit
    from tests.research_model import web_research_model

    quote = "RSA02_CONCURRENT_EXTERNAL_QUOTE"
    body = f"公开网页来源包含可验证的短引文：{quote}。"

    class Searcher:
        async def search(self, _query):
            return "free-test", [WebSearchHit(
                "free-test", "并发测试来源", "https://public.example.test/race", "只作为检索线索",
            )]

    class Reader:
        async def read(self, url):
            return ReadableWebPage("并发测试来源", url, url, body,
                sha256(body.encode()).hexdigest(), time())

    monkeypatch.setattr(web_research, "FreeWebSearch", Searcher)
    monkeypatch.setattr(web_research, "SafeHtmlReader", Reader)
    model = web_research_model(quote=quote)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, None, session_id, uuid4(), web_enabled=True)

    async def execute():
        return [json.loads(line) async for line in runtime.events(
            actor, None, session_id, admission, "研究这个公开网页并引用原文。",
        )]

    assert asyncio.run(execute())[-1]["type"] == "run-completed"
    report = runtime.sessions.history(actor, None, session_id).messages[-1]
    source_id = report.citations[0].external_source_ids[0]
    return report, source_id, runtime.sessions


def test_report_save_creates_new_page_under_folder_and_replay_is_idempotent(research_db):
    engine, actor, _context, session_id, _pages = research_db
    report = _run_research(engine, actor, session_id)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id,
                               NodeCreate(kind="folder", title="Research reports"))
    service = ResearchReportApplicationService(engine)
    request_id = uuid4()

    saved = service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                         title="索引一致性研究", destination_folder_id=folder.id)
    assert saved == {"page_id": saved["page_id"], "title": "索引一致性研究",
                     "parent_id": folder.id, "idempotent_replay": False}
    page = tree.read_page(actor.owner_id, actor.workspace_id, saved["page_id"])
    text = "\n".join(
        item.get("text", "") for block in page.blocks for item in block.get("content", [])
    )
    assert "索引通过事务意图和完整代次原子激活保持一致性" in text
    assert page.version == 1
    assert tree.read_page(actor.owner_id, actor.workspace_id, _pages[0].id).version == 2

    replay = service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                          title="索引一致性研究", destination_folder_id=folder.id)
    assert replay["page_id"] == saved["page_id"] and replay["idempotent_replay"] is True
    with pytest.raises(ResearchReportConflict):
        service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                     title="改过的标题", destination_folder_id=folder.id)

    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, saved["page_id"], "keep-children")
    tree.delete_node(actor.owner_id, actor.workspace_id, saved["page_id"], confirmation=preview.confirmation)
    empty_preview = tree.preview_empty_trash(actor.owner_id, actor.workspace_id)
    tree.empty_trash(actor.owner_id, actor.workspace_id, empty_preview.confirmation)
    with pytest.raises(ResearchReportUnavailable):
        service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                     title="索引一致性研究", destination_folder_id=folder.id)
    with pytest.raises(KnowledgeItemNotFound):
        tree.read_page(actor.owner_id, actor.workspace_id, saved["page_id"])
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 1
        assert db.scalar(select(func.count()).select_from(SessionTurnRow)) == 1
        assert db.scalar(select(func.count()).select_from(ProposalRow)) == 0


def test_report_save_requires_a_successful_source_bound_turn(research_db):
    engine, actor, _context, session_id, _pages = research_db
    service = ResearchReportApplicationService(engine)
    with pytest.raises(ResearchReportUnavailable):
        service.save(actor, session_id, request_id=uuid4(), turn_id=uuid4(),
                     title="不存在的研究结果", destination_folder_id=None)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(WorkspaceNodeRow)) == 2
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 0


def test_report_save_revalidates_turn_sources_beyond_visible_citation_anchors(research_db):
    engine, actor, _context, session_id, _pages = research_db
    report = _run_research(engine, actor, session_id)
    tree = KnowledgeTreeService(engine)
    uncited_dependency = tree.create_node(
        actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="未显示引用的正式来源"),
    )
    with Session(engine) as db:
        revision = db.get(PageRevisionRow, (uncited_dependency.id, 1))
        assistant_message_id = db.scalar(select(SessionMessageRow.id).where(
            SessionMessageRow.turn_id == report.turn_id,
            SessionMessageRow.role == "assistant",
        ))
        db.add(SessionMessageSourceRow(
            message_id=assistant_message_id, page_id=uncited_dependency.id, revision_id=revision.revision_id,
        ))
        db.commit()
    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, uncited_dependency.id, "keep-children")
    tree.delete_node(actor.owner_id, actor.workspace_id, uncited_dependency.id,
                     confirmation=preview.confirmation)
    with Session(engine) as db:
        page_count = db.scalar(select(func.count()).select_from(WorkspaceNodeRow))
    with pytest.raises(ResearchReportSourceUnavailable):
        ResearchReportApplicationService(engine).save(
            actor, session_id, request_id=uuid4(), turn_id=report.turn_id,
            title="不能保存缺失来源报告", destination_folder_id=None,
        )
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(WorkspaceNodeRow)) == page_count
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 0


def test_report_save_failure_rolls_back_page_revision_retrieval_intent_and_binding(research_db, monkeypatch):
    engine, actor, _context, session_id, _pages = research_db
    report = _run_research(engine, actor, session_id)
    service = ResearchReportApplicationService(engine)
    before = KnowledgeTreeService(engine)
    with Session(engine) as db:
        page_count = db.scalar(select(func.count()).select_from(WorkspaceNodeRow))
        revision_count = db.scalar(select(func.count()).select_from(PageRevisionRow))
    original = KnowledgeTreeService.create_page_in_uow

    def fail_after_page_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("isolated failure after Page and Retrieval intent writes")

    monkeypatch.setattr(KnowledgeTreeService, "create_page_in_uow", fail_after_page_write)
    with pytest.raises(RuntimeError, match="isolated failure"):
        service.save(actor, session_id, request_id=uuid4(), turn_id=report.turn_id,
                     title="必须回滚", destination_folder_id=None)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(WorkspaceNodeRow)) == page_count
        assert db.scalar(select(func.count()).select_from(PageRevisionRow)) == revision_count
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 0


def test_concurrent_duplicate_report_save_creates_one_page(research_db):
    engine, actor, _context, session_id, _pages = research_db
    report = _run_research(engine, actor, session_id)
    service = ResearchReportApplicationService(engine)
    request_id = uuid4()

    def save_once():
        return service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                            title="并发重放报告", destination_folder_id=None)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: save_once(), range(2)))
    assert results[0]["page_id"] == results[1]["page_id"]
    assert {result["idempotent_replay"] for result in results} == {False, True}
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 1
        assert db.scalar(select(func.count()).select_from(WorkspaceNodeRow).where(
            WorkspaceNodeRow.id == results[0]["page_id"],
        )) == 1


def test_concurrent_request_id_with_different_parameters_conflicts(research_db):
    engine, actor, _context, session_id, _pages = research_db
    if engine.dialect.name != "postgresql":
        pytest.skip("concurrent request-binding conflict is verified on PostgreSQL")
    report = _run_research(engine, actor, session_id)
    tree = KnowledgeTreeService(engine)
    first_folder = tree.create_node(actor.owner_id, actor.workspace_id,
                                    NodeCreate(kind="folder", title="Concurrent target A"))
    second_folder = tree.create_node(actor.owner_id, actor.workspace_id,
                                     NodeCreate(kind="folder", title="Concurrent target B"))
    service = ResearchReportApplicationService(engine)
    request_id = uuid4()
    barrier = Barrier(3)

    def save(title, destination):
        barrier.wait(timeout=5)
        return service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                            title=title, destination_folder_id=destination)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(save, "并发请求 A", first_folder.id),
            executor.submit(save, "并发请求 B", second_folder.id),
        ]
        barrier.wait(timeout=5)
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=8))
            except ResearchReportConflict as error:
                outcomes.append(error)

    success = [outcome for outcome in outcomes if isinstance(outcome, dict)]
    conflicts = [outcome for outcome in outcomes if isinstance(outcome, ResearchReportConflict)]
    assert len(success) == len(conflicts) == 1
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 1
        assert db.scalar(select(func.count()).select_from(WorkspaceNodeRow).where(
            WorkspaceNodeRow.id == success[0]["page_id"],
        )) == 1


def test_concurrent_request_id_with_different_parameters_conflicts_sqlite(research_db):
    engine, actor, _context, session_id, _pages = research_db
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite writer serialization is covered by the PostgreSQL concurrency case")
    report = _run_research(engine, actor, session_id)
    service = ResearchReportApplicationService(engine)
    request_id = uuid4()
    destinations = [None, None]
    barrier = Barrier(3)

    def save(title, destination):
        barrier.wait(timeout=5)
        return service.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
                            title=title, destination_folder_id=destination)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(save, "并发内容 A", destinations[0]),
                   executor.submit(save, "并发内容 B", destinations[1])]
        barrier.wait(timeout=5)
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=8))
            except ResearchReportConflict as error:
                outcomes.append(error)
    assert sum(isinstance(outcome, dict) for outcome in outcomes) == 1
    assert sum(isinstance(outcome, ResearchReportConflict) for outcome in outcomes) == 1
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ResearchReportSaveRow)) == 1


def test_report_save_and_external_source_delete_serialize_both_orders(research_db, monkeypatch):
    engine, actor, _context, session_id, _pages = research_db
    if engine.dialect.name != "postgresql":
        pytest.skip("report/source row-lock race is verified on PostgreSQL")
    report, source_id, sessions = _run_external_research(engine, actor, session_id, monkeypatch)
    folder = KnowledgeTreeService(engine).create_node(
        actor.owner_id, actor.workspace_id, NodeCreate(kind="folder", title="Race target"),
    )
    reports = ResearchReportApplicationService(engine)
    original_delete = session_service_module.delete_external_source_in_uow

    # First ordering: the report validates its source while holding the Workspace/Session
    # write UoW; a concurrent source deletion waits, then the committed report stays intact.
    entered, release = Event(), Event()
    original_create = KnowledgeTreeService.create_page_in_uow

    def pause_report_write(self, *args, **kwargs):
        entered.set()
        if not release.wait(timeout=5):
            raise TimeoutError("report-save race was not released")
        return original_create(self, *args, **kwargs)

    monkeypatch.setattr(KnowledgeTreeService, "create_page_in_uow", pause_report_write)
    request_id = uuid4()
    with ThreadPoolExecutor(max_workers=2) as executor:
        saving = executor.submit(reports.save, actor, session_id, request_id=request_id,
            turn_id=report.turn_id, title="删除并发报告", destination_folder_id=folder.id)
        assert entered.wait(timeout=5)
        deleting = executor.submit(sessions.delete_external_source, actor, session_id, source_id)
        _wait_for_postgres_lock_waiter(engine)
        release.set()
        saved = saving.result(timeout=8)
        assert deleting.result(timeout=8) is True
    page = KnowledgeTreeService(engine).read_page(actor.owner_id, actor.workspace_id, saved["page_id"])
    assert any("https://public.example.test/race" in str(block) for block in page.blocks)

    # Second ordering: deletion holds the same Workspace/Session UoW after tombstoning;
    # a concurrent save resumes after commit and must observe the deleted-source marker.
    report, source_id, sessions = _run_external_research(engine, actor, session_id, monkeypatch)
    entered, release = Event(), Event()

    def pause_delete(db, **kwargs):
        result = original_delete(db, **kwargs)
        entered.set()
        if not release.wait(timeout=5):
            raise TimeoutError("source-delete race was not released")
        return result

    monkeypatch.setattr(session_service_module, "delete_external_source_in_uow", pause_delete)
    request_id = uuid4()

    def save_after_delete_lock():
        return reports.save(actor, session_id, request_id=request_id, turn_id=report.turn_id,
            title="不得保存删除来源", destination_folder_id=folder.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        deleting = executor.submit(sessions.delete_external_source, actor, session_id, source_id)
        assert entered.wait(timeout=5)
        saving = executor.submit(save_after_delete_lock)
        _wait_for_postgres_lock_waiter(engine)
        release.set()
        assert deleting.result(timeout=8) is True
        with pytest.raises(ResearchReportSourceUnavailable):
            saving.result(timeout=8)


def test_report_save_serializes_with_destination_folder_move_and_trash(research_db, monkeypatch):
    engine, actor, _context, session_id, _pages = research_db
    if engine.dialect.name != "postgresql":
        pytest.skip("destination lifecycle races are verified on PostgreSQL")
    report = _run_research(engine, actor, session_id)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(actor.owner_id, actor.workspace_id,
                              NodeCreate(kind="folder", title="Move target"))
    elsewhere = tree.create_node(actor.owner_id, actor.workspace_id,
                                 NodeCreate(kind="folder", title="Elsewhere"))
    service = ResearchReportApplicationService(engine)
    entered, release = Event(), Event()
    original_create = KnowledgeTreeService.create_page_in_uow

    def pause_report_write(self, *args, **kwargs):
        entered.set()
        if not release.wait(timeout=5):
            raise TimeoutError("folder-move race was not released")
        return original_create(self, *args, **kwargs)

    monkeypatch.setattr(KnowledgeTreeService, "create_page_in_uow", pause_report_write)
    request_id = uuid4()
    with ThreadPoolExecutor(max_workers=2) as executor:
        saving = executor.submit(service.save, actor, session_id, request_id=request_id,
            turn_id=report.turn_id, title="随目录移动的报告", destination_folder_id=folder.id)
        assert entered.wait(timeout=5)
        moving = executor.submit(tree.patch_node, actor.owner_id, actor.workspace_id, folder.id,
                                 NodePatch(parent_id=elsewhere.id))
        _wait_for_postgres_lock_waiter(engine)
        release.set()
        saved = saving.result(timeout=8)
        moving.result(timeout=8)
    with Session(engine) as db:
        page_node = db.get(WorkspaceNodeRow, saved["page_id"])
        folder_node = db.get(WorkspaceNodeRow, folder.id)
        assert page_node.parent_id == folder.id
        assert folder_node.parent_id == elsewhere.id

    # If trash wins, the destination is no longer an active Folder and the save fails.
    preview = tree.preview_delete(actor.owner_id, actor.workspace_id, folder.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, folder.id, "subtree", preview.confirmation)
    report = _run_research(engine, actor, session_id)
    with pytest.raises(KnowledgeItemNotFound):
        service.save(actor, session_id, request_id=uuid4(), turn_id=report.turn_id,
                     title="不应写入已回收目录", destination_folder_id=folder.id)

    # Race a new report against a destination Folder subtree deletion. The stale
    # confirmation must fail because the report became a new child under the lock.
    trash_folder = tree.create_node(actor.owner_id, actor.workspace_id,
                                    NodeCreate(kind="folder", title="Concurrent trash target"))
    report = _run_research(engine, actor, session_id)
    stale_preview = tree.preview_delete(actor.owner_id, actor.workspace_id, trash_folder.id, "subtree")
    entered, release = Event(), Event()
    def pause_before_trashable_write(self, *args, **kwargs):
        entered.set()
        if not release.wait(timeout=5):
            raise TimeoutError("folder-trash race was not released")
        return original_create(self, *args, **kwargs)

    monkeypatch.setattr(KnowledgeTreeService, "create_page_in_uow", pause_before_trashable_write)
    request_id = uuid4()
    with ThreadPoolExecutor(max_workers=2) as executor:
        saving = executor.submit(service.save, actor, session_id, request_id=request_id,
            turn_id=report.turn_id, title="并发回收目录报告", destination_folder_id=trash_folder.id)
        assert entered.wait(timeout=5)
        deleting = executor.submit(tree.delete_node, actor.owner_id, actor.workspace_id, trash_folder.id,
                                   "subtree", stale_preview.confirmation)
        _wait_for_postgres_lock_waiter(engine)
        release.set()
        saved = saving.result(timeout=8)
        with pytest.raises(TrashScopeChanged):
            deleting.result(timeout=8)

    fresh_preview = tree.preview_delete(actor.owner_id, actor.workspace_id, trash_folder.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, trash_folder.id, "subtree", fresh_preview.confirmation)
    with pytest.raises(KnowledgeItemNotFound):
        tree.read_page(actor.owner_id, actor.workspace_id, saved["page_id"])
    empty_preview = tree.preview_empty_trash(actor.owner_id, actor.workspace_id)
    tree.empty_trash(actor.owner_id, actor.workspace_id, empty_preview.confirmation)
    with Session(engine) as db:
        assert db.get(WorkspaceNodeRow, saved["page_id"]) is None

    # Permanent Folder cleanup also serializes with saves: if cleanup owns the
    # Workspace lock first, a concurrent save must not recreate/use its target.
    permanent_target = tree.create_node(actor.owner_id, actor.workspace_id,
                                        NodeCreate(kind="folder", title="Permanent cleanup target"))
    folder_preview = tree.preview_delete(actor.owner_id, actor.workspace_id, permanent_target.id, "subtree")
    tree.delete_node(actor.owner_id, actor.workspace_id, permanent_target.id, "subtree",
                     folder_preview.confirmation)
    report = _run_research(engine, actor, session_id)
    empty_preview = tree.preview_empty_trash(actor.owner_id, actor.workspace_id)
    original_empty_preview = tree._empty_preview
    cleanup_entered, cleanup_release = Event(), Event()

    def pause_permanent_cleanup(session, workspace_id):
        result = original_empty_preview(session, workspace_id)
        cleanup_entered.set()
        if not cleanup_release.wait(timeout=5):
            raise TimeoutError("permanent-delete race was not released")
        return result

    monkeypatch.setattr(tree, "_empty_preview", pause_permanent_cleanup)
    request_id = uuid4()
    with ThreadPoolExecutor(max_workers=2) as executor:
        deleting = executor.submit(tree.empty_trash, actor.owner_id, actor.workspace_id,
                                   empty_preview.confirmation)
        assert cleanup_entered.wait(timeout=5)
        saving = executor.submit(service.save, actor, session_id, request_id=request_id,
            turn_id=report.turn_id, title="不得写入永久删除目录", destination_folder_id=permanent_target.id)
        _wait_for_postgres_lock_waiter(engine)
        cleanup_release.set()
        deleting.result(timeout=8)
        with pytest.raises(KnowledgeItemNotFound):
            saving.result(timeout=8)
    with Session(engine) as db:
        assert db.get(WorkspaceNodeRow, permanent_target.id) is None
