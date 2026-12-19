from uuid import uuid4
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from folio.auth import LocalWorkspaceAuth
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, NodePatch, PageEdit, WorkspaceNodeRow
from folio.main import create_app
from folio.retrieval_embedding import EmbeddingUnavailable
from folio.retrieval_models import IndexJob
from folio.retrieval_store import IndexStore
from folio.retrieval_worker import RetrievalWorker
from folio.retrieval_api import FINAL_SNAPSHOT_ATTEMPTS, _literal_sources, _ready_generations
from folio.retrieval_config import profile_from_environment
from folio.workspaces import WorkspaceService
from tests.db import migrate


def test_source_ranges_report_codepoints_and_utf16_offsets():
    page_id = uuid4()
    blocks = [{"id": "unicode", "type": "paragraph", "content": [
        {"type": "text", "text": "A😀Cafe\u0301"},
    ], "children": []}]
    evidence = _literal_sources(page_id, 1, blocks, "Cafe\u0301")
    assert len(evidence) == 1
    assert (evidence[0].start_cp, evidence[0].end_cp) == (2, 7)
    assert (evidence[0].start_utf16, evidence[0].end_utf16) == (3, 8)


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_retrieval_api_rejects_cross_owner_page_ids_and_short_circuits_empty_scope(
    database, monkeypatch,
):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "1" * 64)
    migrate(database)
    owner_a, owner_b = uuid4(), uuid4()
    engine = create_engine(database)
    workspace_a = WorkspaceService(engine).ensure_default(owner_a)
    workspace_b = WorkspaceService(engine).ensure_default(owner_b)
    page_b = KnowledgeTreeService(engine).create_node(
        owner_b, workspace_b.id, NodeCreate(kind="page", title="Private"),
    )
    page_a = KnowledgeTreeService(engine).create_node(
        owner_a, workspace_a.id, NodeCreate(kind="page", title="Owned"),
    )
    token = "test-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner_a, token))
    with TestClient(app, client=("127.0.0.1", 50001)) as client:
        auth = {"Authorization": f"Bearer {token}"}
        wrong_page = client.post(
            f"/api/workspaces/{workspace_a.id}/retrieval/search",
            headers=auth,
            json={"query": "private", "page_ids": [str(page_b.id)]},
        )
        assert wrong_page.status_code == 404
        empty = client.post(
            f"/api/workspaces/{workspace_a.id}/retrieval/search",
            headers=auth,
            json={"query": "anything", "page_ids": []},
        )
        assert empty.status_code == 200
        assert empty.json() == {
            "kind": "candidates", "mode": "hybrid", "complete": True,
            "eligible_count": 0, "ready_count": 0, "candidates": [],
        }
        assert client.post(
            f"/api/workspaces/{workspace_a.id}/retrieval/search",
            headers={"Authorization": "Bearer invalid"},
            json={"query": "x"},
        ).status_code == 401
        assert client.post(
            f"/api/workspaces/{workspace_a.id}/retrieval/search",
            headers=auth, json={"query": "owned", "limit": 51},
        ).status_code == 422
        monkeypatch.delenv("FOLIO_RETRIEVAL_MODEL_DIGEST")
        unavailable = client.post(
            f"/api/workspaces/{workspace_a.id}/retrieval/search",
            headers=auth, json={"query": "owned", "page_ids": [str(page_a.id)]},
        )
        assert unavailable.status_code == 503
        assert unavailable.json()["detail"]["code"] == "model_digest_missing"
    engine.dispose()


@pytest.mark.parametrize("database", ["sqlite"], indirect=True)
def test_retrieval_api_keeps_sqlite_knowledge_available_but_reports_unsupported(database):
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    token = "local-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50002)) as client:
        response = client.post(
            f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": "anything"},
        )
    assert response.status_code == 501
    assert response.json()["detail"]["code"] == "retrieval_unsupported"
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_search_revalidates_page_after_embedding_and_falls_back_to_current_revision(database, monkeypatch):
    """Embedding runs outside the response snapshot; stale chunks are never returned."""
    import os

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Snapshot boundary"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "snapshot-body", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "The original indexed source remains consistent."}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})

    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    assert RetrievalWorker(engine, provider_factory=DeterministicProvider).run_once() == "succeeded"
    with Session(engine) as session:
        indexed_page = session.get(WorkspaceNodeRow, page.id)
        assert len(_ready_generations(session, workspace.id, [indexed_page],
                                      profile_from_environment("postgresql"))) == 1
    token = "snapshot-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    class ConcurrentEditProvider(DeterministicProvider):
        def embed(self, inputs, batch_size=16):
            tree.save_page(owner, workspace.id, page.id, PageEdit(version=2, blocks=[{
                "id": "snapshot-body-v2", "type": "paragraph", "props": {},
                "content": [{"type": "text", "text": "The current source still contains the original indexed source phrase."}],
                "children": [],
            }]))
            return super().embed(inputs, batch_size)

    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", ConcurrentEditProvider)
    with TestClient(app, client=("127.0.0.1", 50009)) as client:
        response = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": "original indexed source", "page_ids": [str(page.id)]})
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "literal_fallback"
    assert response.json()["candidates"][0]["revision"] == 3
    assert response.json()["candidates"][0]["sources"]
    with Session(engine) as session:
        assert session.get(WorkspaceNodeRow, page.id).current_revision == 3
    engine.dispose()


@pytest.mark.parametrize("change", ["edit", "trash", "delete", "revoke"])
@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_search_drops_scope_changes_committed_during_embedding(database, monkeypatch, change):
    import os

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "9" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Changing source"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "source-v1", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "retrieval source phrase before change"}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    class DeterministicIndexProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    assert RetrievalWorker(engine, provider_factory=DeterministicIndexProvider).run_once() == "succeeded"
    with Session(engine) as session:
        indexed_page = session.get(WorkspaceNodeRow, page.id)
        assert len(_ready_generations(session, workspace.id, [indexed_page],
                                      profile_from_environment("postgresql"))) == 1

    provider_calls = {"count": 0}
    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            provider_calls["count"] += 1
            if change == "edit":
                tree.save_page(owner, workspace.id, page.id, PageEdit(version=2, blocks=[{
                    "id": "source-v2", "type": "paragraph", "props": {},
                    "content": [{"type": "text", "text": "retrieval source phrase after edit"}], "children": [],
                }]))
            elif change in ("trash", "delete"):
                preview = tree.preview_delete(owner, workspace.id, page.id, mode="keep-children")
                tree.delete_node(owner, workspace.id, page.id, confirmation=preview.confirmation)
                if change == "delete":
                    empty = tree.preview_empty_trash(owner, workspace.id)
                    tree.empty_trash(owner, workspace.id, empty.confirmation)
            else:
                with engine.begin() as connection:
                    connection.execute(text("UPDATE workspaces SET owner_id=:new WHERE id=:id"),
                                       {"new": uuid4(), "id": workspace.id})
            return [tuple([0.001] * 1024) for _ in inputs]

    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", DeterministicProvider)
    token = "revalidation-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50010)) as client:
        response = client.post(f"/api/workspaces/{workspace.id}/retrieval/search",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": "phrase after edit", "page_ids": [str(page.id)]})
    assert provider_calls["count"] == 1
    if change == "edit":
        assert response.status_code == 200, response.text
        assert response.json()["mode"] == "literal_fallback"
        assert all(item["revision"] == 3 for item in response.json()["candidates"])
        assert response.json()["candidates"][0]["sources"][0]["text"] == "phrase after edit"
    else:
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "resource_unavailable"
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_final_snapshot_retries_a_concurrent_edit_once(database, monkeypatch):
    import os
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "a" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Retry source"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "retry-v1", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "retry snapshot phrase"}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})

    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    assert RetrievalWorker(engine, provider_factory=DeterministicProvider).run_once() == "succeeded"
    entered, release = Event(), Event()
    original_resolve = __import__("folio.retrieval_api", fromlist=["_resolve_scope"])._resolve_scope
    calls = 0

    def gated_resolve(session, actor, workspace_id, data, *, lock=False):
        nonlocal calls
        if lock and calls == 0:
            calls += 1
            session.scalar(select(WorkspaceNodeRow.current_revision).where(WorkspaceNodeRow.id == page.id))
            entered.set()
            assert release.wait(5)
        return original_resolve(session, actor, workspace_id, data, lock=lock)

    monkeypatch.setattr("folio.retrieval_api._resolve_scope", gated_resolve)
    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", DeterministicProvider)
    token = "snapshot-retry-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/api/workspaces/{workspace.id}/retrieval/search"
    with ThreadPoolExecutor(max_workers=1) as pool, TestClient(app, client=("127.0.0.1", 50011)) as client:
        request = pool.submit(client.post, url, headers=headers,
                              json={"query": "retry snapshot phrase", "page_ids": [str(page.id)]})
        assert entered.wait(5)
        tree.save_page(owner, workspace.id, page.id, PageEdit(version=2, blocks=[{
            "id": "retry-v2", "type": "paragraph", "props": {},
            "content": [{"type": "text", "text": "retry snapshot phrase after concurrent edit"}], "children": [],
        }]))
        release.set()
        response = request.result(timeout=10)
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "literal_fallback"
    assert response.json()["candidates"][0]["revision"] == 3
    assert calls == 1
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_final_snapshot_retry_exhaustion_fails_closed(database, monkeypatch):
    import os
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "b" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Unstable source"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
        "id": "unstable-v1", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "unstable snapshot phrase"}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})

    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    assert RetrievalWorker(engine, provider_factory=DeterministicProvider).run_once() == "succeeded"
    events = [Event(), Event()]
    releases = [Event(), Event()]
    original_resolve = __import__("folio.retrieval_api", fromlist=["_resolve_scope"])._resolve_scope
    calls = 0

    def gated_resolve(session, actor, workspace_id, data, *, lock=False):
        nonlocal calls
        if lock and calls < len(events):
            index = calls
            calls += 1
            session.scalar(select(WorkspaceNodeRow.current_revision).where(WorkspaceNodeRow.id == page.id))
            events[index].set()
            assert releases[index].wait(5)
        return original_resolve(session, actor, workspace_id, data, lock=lock)

    monkeypatch.setattr("folio.retrieval_api._resolve_scope", gated_resolve)
    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", DeterministicProvider)
    token = "snapshot-exhaustion-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/api/workspaces/{workspace.id}/retrieval/search"
    with ThreadPoolExecutor(max_workers=1) as pool, TestClient(app, client=("127.0.0.1", 50012)) as client:
        request = pool.submit(client.post, url, headers=headers,
                              json={"query": "unstable snapshot phrase", "page_ids": [str(page.id)]})
        for revision, (entered, release) in enumerate(zip(events, releases), start=2):
            assert entered.wait(5)
            tree.save_page(owner, workspace.id, page.id, PageEdit(version=revision, blocks=[{
                "id": f"unstable-v{revision}", "type": "paragraph", "props": {},
                "content": [{"type": "text", "text": "unstable snapshot phrase changed again"}], "children": [],
            }]))
            release.set()
        response = request.result(timeout=10)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "scope_changed"
    assert calls == FINAL_SNAPSHOT_ATTEMPTS
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_manual_retry_api_returns_idempotent_receipt_and_scoped_status(database, monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "4" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    page = KnowledgeTreeService(engine).create_node(owner, workspace.id, NodeCreate(kind="page", title="Retry"))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET status='failed',finished_at=clock_timestamp(),error_code='timeout' "
                                "WHERE page_id=:page_id AND kind='index'"), {"page_id": page.id})
        failed_id = connection.scalar(text("SELECT id FROM index_jobs WHERE page_id=:page_id AND kind='index'"),
                                      {"page_id": page.id})
    token = "retry-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50003)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        base = f"/api/workspaces/{workspace.id}/retrieval/index-jobs/{failed_id}"
        first = client.post(base + "/retry", headers=headers)
        assert first.status_code == 202
        replay = client.post(base + "/retry", headers=headers)
        assert replay.status_code == 200
        assert replay.json()["job_id"] == first.json()["job_id"]
        assert replay.json()["replayed"] is True
        status = client.get(f"/api/workspaces/{workspace.id}/retrieval/index-jobs/{first.json()['job_id']}",
                            headers=headers)
        assert status.status_code == 200 and status.json()["status"] == "queued"
        other = client.get(f"/api/workspaces/{uuid4()}/retrieval/index-jobs/{failed_id}", headers=headers)
        assert other.status_code == 404
    with Session(engine) as session:
        assert session.scalar(select(IndexJob.id).where(IndexJob.retry_of_job_id == failed_id)) is not None
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET status='succeeded',finished_at=clock_timestamp()-interval '100 days' "
                                "WHERE id=:id"), {"id": first.json()["job_id"]})
        connection.execute(text("UPDATE index_jobs SET finished_at=clock_timestamp()-interval '100 days' "
                                "WHERE id=:id"), {"id": failed_id})
    with Session(engine) as session, session.begin():
        IndexStore(session).retain_metadata(now=IndexStore(session)._now() + timedelta(days=120))
    with Session(engine) as session:
        assert session.scalar(select(IndexJob.id).where(IndexJob.id == failed_id)) is None
        assert session.scalar(select(IndexJob.id).where(IndexJob.id == first.json()["job_id"])) is None
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_link_title_matching_is_scoped_and_resolves_renames_live(database, monkeypatch):
    import os

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "5" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(owner, workspace.id, NodeCreate(kind="folder", title="Notes"))
    target = tree.create_node(owner, workspace.id,
                              NodeCreate(kind="page", title="Old Target", parent_id=folder.id))
    source = tree.create_node(owner, workspace.id,
                              NodeCreate(kind="page", title="Reference", parent_id=folder.id))
    tree.save_page(owner, workspace.id, target.id, PageEdit(version=1, blocks=[{
        "id": "target-body", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "A cited page."}], "children": [],
    }]))
    tree.save_page(owner, workspace.id, source.id, PageEdit(version=1, blocks=[{
        "id": "source-link", "type": "paragraph", "props": {},
        "content": [{"type": "folioPageLink", "props": {
            "pageId": str(target.id), "titleSnapshot": "Old Target",
        }}], "children": [],
    }]))
    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp()"))

    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    worker = RetrievalWorker(engine, provider_factory=DeterministicProvider)
    for _ in range(6):
        worker.run_once()
    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", DeterministicProvider)
    token = "link-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50004)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        base = f"/api/workspaces/{workspace.id}/retrieval/search"
        tree.patch_node(owner, workspace.id, target.id, NodePatch(title="Nebula Aurora"))
        with engine.begin() as connection:
            connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                               {"id": target.id})
        for _ in range(3):
            worker.run_once()
        out_of_scope = client.post(base, headers=headers, json={
            "query": "Nebula Aurora", "page_ids": [str(source.id)],
        })
        assert out_of_scope.status_code == 200
        scoped_source = next(row for row in out_of_scope.json()["candidates"]
                             if row["page_id"] == str(source.id))
        assert "keyword" not in scoped_source["matched_by"]
        renamed = client.post(base, headers=headers, json={
            "query": "Nebula Aurora", "page_ids": [str(source.id), str(target.id)],
        })
        assert renamed.status_code == 200
        assert str(source.id) in {row["page_id"] for row in renamed.json()["candidates"]}
        target_result = next(row for row in renamed.json()["candidates"] if row["page_id"] == str(target.id))
        assert target_result["path"] == ["Notes"]

        tree.patch_node(owner, workspace.id, folder.id, NodePatch(title="Renamed folder"))
        live_path = client.post(base, headers=headers, json={
            "query": "Nebula Aurora", "page_ids": [str(source.id), str(target.id)],
        })
        target_result = next(row for row in live_path.json()["candidates"] if row["page_id"] == str(target.id))
        assert target_result["path"] == ["Renamed folder"]
        tree.patch_node(owner, workspace.id, target.id, NodePatch(parent_id=None))
        moved_path = client.post(base, headers=headers, json={
            "query": "Nebula Aurora", "page_ids": [str(source.id), str(target.id)],
        })
        target_result = next(row for row in moved_path.json()["candidates"] if row["page_id"] == str(target.id))
        assert target_result["path"] == []
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_incomplete_authorized_page_scope_uses_only_literal_fallback(database, monkeypatch):
    import os

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "6" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    indexed = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Indexed"))
    pending = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Pending"))
    tree.save_page(owner, workspace.id, indexed.id, PageEdit(version=1, blocks=[{
        "id": "indexed-body", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "unique phrase in indexed page"}], "children": [],
    }]))
    tree.save_page(owner, workspace.id, pending.id, PageEdit(version=1, blocks=[{
        "id": "pending-body", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "unique phrase in pending page"}], "children": [],
    }]))

    class DeterministicProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            return [tuple([0.001] * 1024) for _ in inputs]

    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": indexed.id})
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp()+interval '1 day' WHERE page_id=:id"),
                           {"id": pending.id})
    worker = RetrievalWorker(engine, provider_factory=DeterministicProvider)
    for _ in range(2):
        worker.run_once()
    monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", DeterministicProvider)
    token = "scope-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50005)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        base = f"/api/workspaces/{workspace.id}/retrieval/search"
        mixed = client.post(base, headers=headers, json={
            "query": "unique phrase", "page_ids": [str(indexed.id), str(pending.id)],
        })
        assert mixed.status_code == 200
        assert mixed.json()["mode"] == "literal_fallback"
        assert mixed.json()["complete"] is False and mixed.json()["ready_count"] == 1
        narrowed = client.post(base, headers=headers, json={
            "query": "unique phrase", "page_ids": [str(indexed.id)],
        })
        assert narrowed.status_code == 200 and narrowed.json()["mode"] == "hybrid"
    engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_heading_only_page_activates_without_embedding_and_model_failure_is_503(database, monkeypatch):
    import os

    tokenizer = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not tokenizer:
        pytest.skip("requires pinned local tokenizer fixture")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", tokenizer)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "7" * 64)
    migrate(database)
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    page = KnowledgeTreeService(engine).create_node(owner, workspace.id,
        NodeCreate(kind="page", title="Heading only title"))

    class NoContentProvider:
        def __init__(self, _profile):
            pass

        def embed(self, inputs, batch_size=16):
            raise AssertionError("zero-chunk page must not make an embedding request")

    with engine.begin() as connection:
        connection.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE page_id=:id"),
                           {"id": page.id})
    assert RetrievalWorker(engine, provider_factory=NoContentProvider).run_once() == "succeeded"
    token = "model-failure-token"
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(owner, token))
    with TestClient(app, client=("127.0.0.1", 50006)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        class QueryProvider:
            def __init__(self, _profile):
                pass

            def embed(self, inputs, batch_size=16):
                return [tuple([0.001] * 1024) for _ in inputs]

        monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", QueryProvider)
        title_only = client.post(f"/api/workspaces/{workspace.id}/retrieval/search", headers=headers,
            json={"query": "Heading only", "page_ids": [str(page.id)]})
        assert title_only.status_code == 200
        assert title_only.json()["mode"] == "hybrid"
        assert title_only.json()["candidates"][0]["page_id"] == str(page.id)

        class OfflineProvider:
            def __init__(self, _profile):
                pass

            def embed(self, _inputs, batch_size=16):
                raise EmbeddingUnavailable("embedding_unavailable")

        monkeypatch.setattr("folio.retrieval_api.OllamaEmbeddingProvider", OfflineProvider)
        unavailable = client.post(f"/api/workspaces/{workspace.id}/retrieval/search", headers=headers,
            json={"query": "something", "page_ids": [str(page.id)]})
        assert unavailable.status_code == 503
        assert unavailable.json()["detail"]["code"] == "embedding_unavailable"
    engine.dispose()
