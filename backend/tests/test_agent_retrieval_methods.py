import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session

from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, WorkspaceNodeRow
from folio.context_service import ContextApplicationService
from folio.source_access import SourceUnavailable
from folio.agent_runtime.contracts import ActorIdentity
from folio.run_tool_gateway import RunToolGateway
from folio.retrieval_api import RetrievalRequest, _search
from folio.retrieval_config import profile_from_environment
from folio.retrieval_worker import RetrievalWorker
from folio.retrieval_models import IndexJob
from folio.run_service import RunAdmissionService
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_method_specific_sql_is_separate_and_incomplete_scope_never_semantic_falls_back(database, monkeypatch):
    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires locked local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    migrate(database, "0016")
    engine = create_engine(database, hide_parameters=True)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Folio knowledge"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "one", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "索引事务保障版本一致。", "styles": {}}],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})

    class Provider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    assert RetrievalWorker(engine, provider_factory=Provider).run_once() == "succeeded"
    sql = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cur, statement, _p, _ctx, _m: sql.append(statement.lower()))
    profile = profile_from_environment("postgresql")
    request = RetrievalRequest(query="事务", page_ids=[page.id])
    with Session(engine) as session:
        page_row = session.get_one(WorkspaceNodeRow, page.id)
        keyword = _search(session, workspace.id, [page_row], request, profile, None, method="keyword")
        assert keyword.mode == "keyword" and keyword.candidates
        assert not any("<=>" in statement for statement in sql)
        sql.clear()
        semantic = _search(session, workspace.id, [page_row], request, profile, [0.001] * 1024, method="semantic")
        assert semantic.mode == "semantic" and semantic.candidates
        assert any("<=>" in statement for statement in sql)
        assert not any("similarity(" in statement or "page_links" in statement for statement in sql)
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=2, blocks=[{
        "id": "two", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "新正文。", "styles": {}}],
    }]))
    with Session(engine) as session:
        page_row = session.get_one(WorkspaceNodeRow, page.id)
        sql.clear()
        unavailable = _search(session, workspace.id, [page_row], request, profile, [0.001] * 1024, method="semantic")
        assert unavailable.mode == "semantic_unavailable" and not unavailable.candidates
        assert not any("similarity(" in statement or "page_links" in statement for statement in sql)
    engine.dispose()


def test_semantic_gateway_uses_frozen_scope_and_skips_embedding_when_incomplete(run_admission_db, monkeypatch):
    engine, actor, context_id, session_id, service = run_admission_db
    if engine.dialect.name != "postgresql":
        pytest.skip("semantic Retrieval requires PostgreSQL")
    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires locked local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="语义资料"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=[{
        "id": "one", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "一致性索引保护知识版本。", "styles": {}}],
    }]))
    contexts = ContextApplicationService(engine)
    preview = contexts.preview_refresh(actor.owner_id, actor.workspace_id, context_id)
    contexts.refresh(actor.owner_id, actor.workspace_id, context_id, preview.expected_config_version, preview.fingerprint)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("search_semantic",))
    start_run(service, actor, context_id, session_id, run.run_id)
    calls = []

    class Provider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            calls.append(tuple(inputs))
            return [tuple([0.001] * 1024) for _ in inputs]

    gateway = RunToolGateway(service, embedding_provider_factory=Provider)
    missing = gateway.search(actor, context_id, session_id, run.run_id, fence=1, method="semantic", query="知识")
    assert missing == {"mode": "semantic_unavailable", "complete": False, "candidates": []}
    assert calls == []
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    assert RetrievalWorker(engine, provider_factory=Provider).run_once() == "succeeded"
    calls.clear()
    result = gateway.search(actor, context_id, session_id, run.run_id, fence=1, method="semantic", query="知识")
    assert result["mode"] == "semantic" and result["candidates"][0]["page_id"] == str(page.id)
    assert len(calls) == 1


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_real_ollama_worker_and_semantic_gateway(database, monkeypatch):
    if os.getenv("FOLIO_TEST_REAL_OLLAMA") != "1":
        pytest.skip("real local Ollama test is opt-in")
    migrate(database)
    engine = create_engine(database, hide_parameters=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.skip("semantic Retrieval requires PostgreSQL")
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST",
                       "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d")
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    service = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    context_id, session_id = None, session.id
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="事务一致性"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=[{
        "id": "real-embedding", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "数据库事务可以保证知识保存与索引意图同时提交。", "styles": {}}],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    worker_result = RetrievalWorker(engine).run_once()
    if worker_result != "succeeded":
        with Session(engine) as db:
            job = db.scalar(select(IndexJob).where(IndexJob.page_id == page.id))
            failure = (job.status, job.error_code) if job else None
        pytest.fail(f"real Ollama index did not complete: result={worker_result}, job={failure}")
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("search_semantic",))
    start_run(service, actor, context_id, session_id, run.run_id)
    result = RunToolGateway(service).search(actor, context_id, session_id, run.run_id, fence=1,
                                            method="semantic", query="怎样保证保存与索引意图一致？")
    assert result["mode"] == "semantic" and result["candidates"][0]["page_id"] == str(page.id)
    assert result["candidates"][0]["revision_id"]
    assert result["candidates"][0]["sources"]
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=2, blocks=[{
        "id": "real-embedding-new", "type": "paragraph", "props": {}, "children": [],
        "content": [{"type": "text", "text": "新的事务记录保障提交一致。", "styles": {}}],
    }]))
    worker = RetrievalWorker(engine)
    with engine.begin() as connection:
        connection.execute(text("SELECT id FROM workspaces WHERE id=:id FOR UPDATE"), {"id": workspace.id})
        # 明确安排新版本索引先于清理，并验证另一连接不会领取被锁定的 Workspace。
        queued = connection.execute(text(
            "UPDATE index_jobs SET not_before=transaction_timestamp() - interval '1 day' "
            "WHERE page_id=:id AND kind='index' AND status='queued' RETURNING revision"
        ), {"id": page.id}).scalars().all()
        assert queued == [3]
        assert worker.run_once() is None
    status = worker.run_once()
    if status != "succeeded":
        # 保留隔离事务内的任务状态，区分没有到期任务、失效领取与索引执行失败。
        with Session(engine) as db:
            jobs = db.scalars(select(IndexJob).where(IndexJob.page_id == page.id)
                              .order_by(IndexJob.not_before, IndexJob.id)).all()
            state = [(job.kind, job.status, job.revision, job.attempt, job.error_code,
                      job.not_before.isoformat()) for job in jobs]
        pytest.fail(f"index update worker result={status!r}; jobs={state!r}")
    assert worker.run_once() == "cleanup_succeeded"
    assert service.heartbeat(actor, context_id, session_id, run.run_id, fence=1)
    with pytest.raises(SourceUnavailable):
        RunToolGateway(service).search(actor, context_id, session_id, run.run_id, fence=1,
                                       method="semantic", query="一致性事务")
