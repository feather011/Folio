import os
import json
from secrets import token_hex
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.main import create_app
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, WorkspaceNodeRow
from folio.retrieval_models import IndexChunk, IndexGeneration, IndexJob, PageIndexState
from folio.retrieval_store import Scope
from folio.retrieval_worker import RetrievalWorker
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_page_versions import make_blocks


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
@pytest.mark.parametrize("blocked_stage", ["chunking", "embedding"])
def test_worker_heartbeats_while_processing_exceeds_original_lease(database, monkeypatch, blocked_stage):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic
    from folio import retrieval_worker

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires the pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)

    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "3" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Slow model"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("heartbeat test")))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})

    entered = Event()
    release = Event()

    def pause(stage):
        if blocked_stage == stage:
            entered.set()
            assert release.wait(15), "test did not release the blocked stage"

    original_chunk_page = retrieval_worker.chunk_page

    def chunk_page(*args, **kwargs):
        pause("chunking")
        return original_chunk_page(*args, **kwargs)

    monkeypatch.setattr(retrieval_worker, "chunk_page", chunk_page)

    class ControlledProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            pause("embedding")
            return [tuple([0.001] * 1024) for _ in inputs]

    worker = RetrievalWorker(engine, provider_factory=ControlledProvider, lease_seconds=2)
    with ThreadPoolExecutor(max_workers=1) as executor:
        running = executor.submit(worker.run_once)
        try:
            assert entered.wait(10), "worker never reached the blocked stage"
            with engine.connect() as connection:
                snapshot = text("SELECT clock_timestamp(), lease_until, attempt, fence FROM index_jobs "
                                "WHERE page_id=:id AND kind='index'")
                _, first_expiry, attempt, fence = connection.execute(snapshot, {"id": page.id}).one()
                assert attempt == 1 and fence == 1
                deadline = monotonic() + 8
                while True:
                    now, expiry, current_attempt, current_fence = connection.execute(
                        snapshot, {"id": page.id},
                    ).one()
                    if now >= first_expiry:
                        assert expiry > now, f"lease was not renewed during {blocked_stage}"
                        assert (current_attempt, current_fence) == (attempt, fence)
                        break
                    assert monotonic() < deadline, "database never reached the original expiry"
                    release.wait(0.025)
            # 此时已经越过最早观测到的租约期限，第二个执行者仍不能领取。
            assert RetrievalWorker(engine, worker_id="contender").run_once() is None
        finally:
            release.set()
        assert running.result(timeout=10) == "succeeded"
    with Session(engine) as session:
        state = session.scalar(select(PageIndexState).where(
            PageIndexState.workspace_id == workspace.id,
            PageIndexState.page_id == page.id,
        ))
        generation = session.get(IndexGeneration, state.active_generation_id) if state and state.active_generation_id else None
        job = session.get(IndexJob, generation.job_id) if generation else None
        assert generation is not None and generation.status == "active"
        assert job is not None and job.status == "succeeded" and job.attempt == 1
    engine.dispose()


@pytest.mark.skipif(os.getenv("FOLIO_TEST_REAL_RETRIEVAL") != "1",
                    reason="requires the isolated local PostgreSQL and Ollama fixture")
@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_real_index_retrieve_and_edit_falls_back_then_recovers(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST",
                       "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d")
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    auth = LocalWorkspaceAuth(owner, token_hex(32))
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Quasar notes"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks(
        "Opening context. " + "background evidence " * 650
        + "The quasar emits polarized radio jets beyond the event horizon. 季节交替。 "
        + "closing context " * 650
    )))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    worker = RetrievalWorker(engine)
    outcomes = [worker.run_once() for _ in range(3)]
    assert "succeeded" in outcomes
    with Session(engine) as session:
        state = session.get(PageIndexState, (workspace.id, page.id, "qwen3-embedding-0.6b:1024:folio-v1"))
        generation = session.get(IndexGeneration, state.active_generation_id)
        assert generation.status == "active"
        assert session.scalar(select(IndexJob.status).where(IndexJob.id == generation.job_id)) == "succeeded"

    with TestClient(create_app(database, app_mode="workspace", local_auth=auth),
                    client=("127.0.0.1", 50000)) as client:
        headers = {"Authorization": f"Bearer {auth.token}"}
        base = f"/api/workspaces/{workspace.id}"
        result = client.post(base + "/retrieval/search", headers=headers,
                             json={"query": "polarized radio jets", "page_ids": [str(page.id)]})
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["mode"] == "hybrid" and body["complete"] is True
        assert body["candidates"][0]["page_id"] == str(page.id)
        assert len(body["candidates"][0]["sources"]) >= 2  # Adjacent chunks expand inside this Page.
        single_character = client.post(base + "/retrieval/search", headers=headers,
            json={"query": "季", "page_ids": [str(page.id)]})
        assert single_character.status_code == 200 and single_character.json()["mode"] == "hybrid"
        assert single_character.json()["candidates"][0]["page_id"] == str(page.id)

        tree.save_page(owner, workspace.id, page.id, PageEdit(version=2, blocks=make_blocks(
            "Changed content invalidates the old generation immediately."
        )))
        with engine.begin() as connection:
            connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                               {"id": page.id})
        fallback = client.post(base + "/retrieval/search", headers=headers,
                               json={"query": "Changed content", "page_ids": [str(page.id)]})
        assert fallback.status_code == 200
        assert fallback.json()["mode"] == "literal_fallback"
        assert fallback.json()["ready_count"] == 0
    outcomes = [worker.run_once() for _ in range(3)]
    assert "succeeded" in outcomes
    with TestClient(create_app(database, app_mode="workspace", local_auth=auth),
                    client=("127.0.0.1", 50000)) as client:
        result = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
                             headers={"Authorization": f"Bearer {auth.token}"},
                             json={"query": "Changed content", "page_ids": [str(page.id)]})
        assert result.status_code == 200
        assert result.json()["mode"] == "hybrid"
        assert result.json()["ready_count"] == 1

        trash_preview = tree.preview_delete(owner, workspace.id, page.id, "keep-children")
        tree.delete_node(owner, workspace.id, page.id, confirmation=trash_preview.confirmation)
        trashed_search = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {auth.token}"},
            json={"query": "Changed content", "page_ids": [str(page.id)]})
        assert trashed_search.status_code == 404
        trash_entry = tree.list_trash(owner, workspace.id)[0]
        tree.restore_trash(owner, workspace.id, trash_entry.id)
        with engine.begin() as connection:
            connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                               {"id": page.id})
        outcomes = [worker.run_once() for _ in range(5)]
        assert "succeeded" in outcomes
        restored_search = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {auth.token}"},
            json={"query": "Changed content", "page_ids": [str(page.id)]})
        assert restored_search.status_code == 200 and restored_search.json()["mode"] == "hybrid"

        delete_preview = tree.preview_delete(owner, workspace.id, page.id, "keep-children")
        tree.delete_node(owner, workspace.id, page.id, confirmation=delete_preview.confirmation)
        empty_preview = tree.preview_empty_trash(owner, workspace.id)
        tree.empty_trash(owner, workspace.id, empty_preview.confirmation)
        for _ in range(12):
            with engine.begin() as connection:
                connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() "
                                        "WHERE status IN ('queued','retry_wait')"))
            worker.run_once()
        with Session(engine) as session:
            assert session.scalar(select(IndexChunk.id).join(IndexGeneration,
                IndexGeneration.id == IndexChunk.generation_id).where(IndexGeneration.page_id == page.id)) is None
            assert session.get(WorkspaceNodeRow, page.id) is None
            remaining = session.scalars(select(IndexGeneration).where(IndexGeneration.page_id == page.id)).all()
            assert remaining and all(row.purged_at is not None for row in remaining)
    engine.dispose()


@pytest.mark.skipif(os.getenv("FOLIO_TEST_REAL_RETRIEVAL") != "1",
                    reason="requires isolated PostgreSQL and the pinned local Ollama model")
@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_real_multiline_table_index_retrieval_resolves_exact_cell_sources(database, monkeypatch):
    """A real indexed table returns its header and matching row at exact BlockNote paths."""
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST",
                       "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d")
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    auth = LocalWorkspaceAuth(owner, token_hex(32))
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Release matrix"))
    blocks = [{
        "id": "release-table", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [
            {"cells": [[{"type": "text", "text": "Component"}], [{"type": "text", "text": "Limit"}]]},
            {"cells": [[{"type": "text", "text": "Atlas"}], [{"type": "text", "text": "37 Nm beta-row-anchor"}]]},
            {"cells": [[{"type": "text", "text": "Borealis"}], [{"type": "text", "text": "42 Nm"}]]},
        ]},
    }]
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=blocks))
    with Session(engine) as session:
        expected_revision = session.get(WorkspaceNodeRow, page.id).current_revision
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    worker = RetrievalWorker(engine)
    outcomes = [worker.run_once() for _ in range(3)]
    assert "succeeded" in outcomes, outcomes

    with TestClient(create_app(database, app_mode="workspace", local_auth=auth),
                    client=("127.0.0.1", 50020)) as client:
        result = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {auth.token}"},
            json={"query": "beta-row-anchor", "page_ids": [str(page.id)]})
        assert result.status_code == 200, result.text
        payload = result.json()
        assert payload["mode"] == "hybrid" and payload["complete"] is True
        candidate = payload["candidates"][0]
        assert candidate["page_id"] == str(page.id) and candidate["revision"] == expected_revision
        assert candidate["sources"]
        fragments = []
        for source in candidate["sources"]:
            assert source["block_id"] == "release-table"
            assert source["block_path"] == [0]
            assert source["revision"] == expected_revision
            raw = blocks[0]["content"]["rows"][source["text_path"][2]]["cells"][
                source["text_path"][4]][0]["text"]
            assert raw[source["start_cp"]:source["end_cp"]] == source["text"]
            assert len(raw[:source["start_cp"]].encode("utf-16-le")) // 2 == source["start_utf16"]
            assert len(raw[:source["end_cp"]].encode("utf-16-le")) // 2 == source["end_utf16"]
            fragments.append(source["text"])
        assert "Component" in fragments and "Limit" in fragments
        assert "Atlas" in fragments and "37 Nm beta-row-anchor" in fragments
        assert "Borealis" in fragments and "42 Nm" in fragments
    engine.dispose()


@pytest.mark.skipif(os.getenv("FOLIO_TEST_REAL_RETRIEVAL") != "1",
                    reason="requires isolated PostgreSQL and the pinned local Ollama model")
@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_real_chinese_semantic_and_keyword_retrieval_with_verified_sources(database, monkeypatch):
    """Repeatable Chinese human-acceptance evidence using real PostgreSQL + Ollama."""
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST",
                       "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d")
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    auth = LocalWorkspaceAuth(owner, token_hex(32))
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(owner, workspace.id, NodeCreate(kind="folder", title="检索与权限"))
    secure = tree.create_node(owner, workspace.id, NodeCreate(
        kind="page", title="工作空间检索权限", parent_id=folder.id))
    distractor = tree.create_node(owner, workspace.id, NodeCreate(
        kind="page", title="页面版本恢复", parent_id=folder.id))
    tree.save_page(owner, workspace.id, secure.id, PageEdit(version=1, blocks=[{
        "id": "scope-rule", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": (
            "检索服务必须先从可信认证上下文识别所有者，再将查询限制在该所有者有权访问的工作空间和页面白名单内。"
            "数据库查询同时按工作空间和页面身份过滤；客户端不能通过伪造工作空间编号扩大可见范围。"
            "每条候选结果都返回当前正文版本、原始 Block 标识和可核验的正文片段，供调用方查看来源。"
        )}], "children": [],
    }]))
    tree.save_page(owner, workspace.id, distractor.id, PageEdit(version=1, blocks=[{
        "id": "history-rule", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": (
            "历史版本恢复不会改写旧快照，而是将选定正文保存为一个新的版本。"
            "如果编辑期间发生并发冲突，用户的本地草稿仍须保留，不能静默覆盖。"
        )}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id IN (:a,:b)"),
                           {"a": secure.id, "b": distractor.id})
    worker = RetrievalWorker(engine)
    outcomes = [worker.run_once() for _ in range(4)]
    assert outcomes.count("succeeded") >= 2, outcomes

    with TestClient(create_app(database, app_mode="workspace", local_auth=auth),
                    client=("127.0.0.1", 50010)) as client:
        headers = {"Authorization": f"Bearer {auth.token}"}
        endpoint = f"/api/workspaces/{workspace.id}/retrieval/search"
        semantic_request = {"query": "怎样防止搜索把别人的私人笔记展示出来？",
                            "page_ids": [str(secure.id), str(distractor.id)]}
        semantic = client.post(endpoint, headers=headers, json=semantic_request)
        assert semantic.status_code == 200, semantic.text
        semantic_body = semantic.json()
        assert semantic_body["mode"] == "hybrid" and semantic_body["complete"] is True
        semantic_result = semantic_body["candidates"][0]
        assert semantic_result["page_id"] == str(secure.id), semantic_body
        assert "vector" in semantic_result["matched_by"]
        assert semantic_result["sources"] and semantic_result["sources"][0]["block_id"] == "scope-rule"

        keyword_request = {"query": "可信认证上下文", "page_ids": [str(secure.id), str(distractor.id)]}
        keyword = client.post(endpoint, headers=headers, json=keyword_request)
        assert keyword.status_code == 200, keyword.text
        keyword_body = keyword.json()
        keyword_result = next(row for row in keyword_body["candidates"] if row["page_id"] == str(secure.id))
        assert "keyword" in keyword_result["matched_by"]
        assert keyword_result["sources"]

        # Print only sanitized API request/response evidence; no bearer token or DSN.
        for label, request, response_body in (
            ("semantic", semantic_request, semantic_body),
            ("keyword", keyword_request, keyword_body),
        ):
            print(json.dumps({"case": label, "request": request, "response": {
                "mode": response_body["mode"], "complete": response_body["complete"],
                "candidates": [{"page_id": row["page_id"], "title": row["title"],
                    "revision": row["revision"], "path": row["path"],
                    "matched_by": row["matched_by"], "sources": row["sources"]}
                    for row in response_body["candidates"]],
            }}, ensure_ascii=False))

        # A saved edit invalidates the old generation, so the whole authorized
        # scope falls back to literal search until its replacement is active.
        tree.save_page(owner, workspace.id, secure.id, PageEdit(version=2, blocks=[{
            "id": "scope-rule-v2", "type": "paragraph", "props": {},
            "content": [{"type": "text", "text": "新的权限规则要求每次检索重新验证页面访问范围。"}],
            "children": [],
        }]))
        fallback = client.post(endpoint, headers=headers, json={
            "query": "新的权限规则", "page_ids": [str(secure.id), str(distractor.id)],
        })
        assert fallback.status_code == 200 and fallback.json()["mode"] == "literal_fallback"
        with engine.begin() as connection:
            connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                               {"id": secure.id})
        for _ in range(4):
            worker.run_once()
        rebuilt = client.post(endpoint, headers=headers, json={
            "query": "怎样重新确认谁能阅读页面？", "page_ids": [str(secure.id)],
        })
        assert rebuilt.status_code == 200 and rebuilt.json()["mode"] == "hybrid"
        assert rebuilt.json()["candidates"][0]["revision"] == 3

        preview = tree.preview_delete(owner, workspace.id, secure.id, "keep-children")
        tree.delete_node(owner, workspace.id, secure.id, confirmation=preview.confirmation)
        inaccessible = client.post(endpoint, headers=headers, json={
            "query": "新的权限规则", "page_ids": [str(secure.id)],
        })
        assert inaccessible.status_code == 404
        trash_entry = tree.list_trash(owner, workspace.id)[0]
        tree.restore_trash(owner, workspace.id, trash_entry.id)
        with engine.begin() as connection:
            connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                               {"id": secure.id})
        for _ in range(4):
            worker.run_once()
        restored = client.post(endpoint, headers=headers, json={
            "query": "新的权限规则", "page_ids": [str(secure.id)],
        })
        assert restored.status_code == 200 and restored.json()["mode"] == "hybrid"
        preview = tree.preview_delete(owner, workspace.id, secure.id, "keep-children")
        tree.delete_node(owner, workspace.id, secure.id, confirmation=preview.confirmation)
        empty = tree.preview_empty_trash(owner, workspace.id)
        tree.empty_trash(owner, workspace.id, empty.confirmation)
        for _ in range(12):
            with engine.begin() as connection:
                connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() "
                                        "WHERE status IN ('queued','retry_wait')"))
            worker.run_once()
        with Session(engine) as session:
            assert session.scalar(select(IndexChunk.id).join(IndexGeneration,
                IndexGeneration.id == IndexChunk.generation_id).where(IndexGeneration.page_id == secure.id)) is None
    engine.dispose()
