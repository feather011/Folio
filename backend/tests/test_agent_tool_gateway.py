from uuid import uuid4

import pytest

from folio.agent_runtime.source_ledger import SourceLedger
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.run_service import RunFenceLost
from folio.run_tool_gateway import RunToolGateway
from folio.source_access import SourceUnavailable
from folio.session_service import SessionNotFound
from tests.test_page_versions import make_blocks

# Reuse the real isolated SQLite/PostgreSQL Run fixture without changing shared production data.
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401


def test_read_page_uses_frozen_scope_revision_and_current_source_access(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    selected = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="allowed"))
    outside = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="outside"))
    tree.save_page(actor.owner_id, actor.workspace_id, selected.id, PageEdit(version=1, blocks=make_blocks("old")))
    # V2 scopes a Run only from explicit @ mentions; legacy Focus selectors no
    # longer narrow the Workspace source set.
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("read_page",),
                        mentions=((selected.id, "page"),))
    start_run(service, actor, context_id, session_id, run.run_id)
    tree.save_page(actor.owner_id, actor.workspace_id, selected.id, PageEdit(version=2, blocks=make_blocks("new")))
    gateway = RunToolGateway(service)
    browsed = gateway.browse(actor, context_id, session_id, run.run_id, fence=1)
    assert {item["page_id"] for item in browsed} == {selected.id}
    read = gateway.read_page(actor, context_id, session_id, run.run_id, fence=1, page_id=selected.id)
    assert read.revision_number == 2 and "old" in str(read.blocks)
    ledger = SourceLedger()
    ledger.register_formal(origin="tool", page_id=selected.id, revision_id=read.revision_id, granularity="page")
    gateway.revalidate_sources(actor, context_id, session_id, run.run_id, fence=1, ledger=ledger)
    out_of_scope = SourceLedger()
    out_of_scope.register_formal(origin="history", page_id=outside.id, revision_id=read.revision_id,
                                 granularity="page")
    with pytest.raises(SourceUnavailable):
        gateway.revalidate_sources(actor, context_id, session_id, run.run_id, fence=1, ledger=out_of_scope)
    wrong_revision = SourceLedger()
    wrong_revision.register_formal(origin="history", page_id=selected.id, revision_id=uuid4(), granularity="page")
    with pytest.raises(SourceUnavailable):
        gateway.revalidate_sources(actor, context_id, session_id, run.run_id, fence=1, ledger=wrong_revision)
    with pytest.raises(SourceUnavailable):
        gateway.read_page(actor, context_id, session_id, run.run_id, fence=1, page_id=outside.id)
    with pytest.raises(RunFenceLost):
        gateway.read_page(actor, context_id, session_id, run.run_id, fence=2, page_id=selected.id)
    with pytest.raises(SessionNotFound):
        gateway.read_page(actor.model_copy(update={"owner_id": uuid4()}), context_id, session_id,
                          run.run_id, fence=1, page_id=selected.id)
    tree.delete_node(actor.owner_id, actor.workspace_id, selected.id)
    with pytest.raises(SourceUnavailable):
        gateway.read_page(actor, context_id, session_id, run.run_id, fence=1, page_id=selected.id)
    with pytest.raises(SourceUnavailable):
        gateway.revalidate_sources(actor, context_id, session_id, run.run_id, fence=1, ledger=ledger)


def test_cancelled_run_cannot_dispatch_another_read(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="allowed"))
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("read_page",),
                        mentions=((page.id, "page"),))
    start_run(service, actor, context_id, session_id, run.run_id)
    assert service.request_cancel(actor, context_id, session_id, run.run_id)
    with pytest.raises(RunFenceLost):
        RunToolGateway(service).read_page(actor, context_id, session_id, run.run_id, fence=1, page_id=page.id)


def test_keyword_tool_is_explicit_and_rejects_frozen_revision_mismatch(run_admission_db, monkeypatch):
    engine, actor, context_id, session_id, service = run_admission_db
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="索引资料"))
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=1, blocks=make_blocks("事务原理")))
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("search_keywords",),
                        mentions=((page.id, "page"),))
    start_run(service, actor, context_id, session_id, run.run_id)
    gateway = RunToolGateway(service)
    result = gateway.search(actor, context_id, session_id, run.run_id, fence=1, method="keyword", query="事务")
    assert result["candidates"][0]["page_id"] == str(page.id)
    assert result["candidates"][0]["revision_id"]
    with pytest.raises(PermissionError):
        gateway.search(actor, context_id, session_id, run.run_id, fence=1, method="semantic", query="事务")
    tree.save_page(actor.owner_id, actor.workspace_id, page.id, PageEdit(version=2, blocks=make_blocks("事务发生修改")))
    with pytest.raises(SourceUnavailable):
        gateway.search(actor, context_id, session_id, run.run_id, fence=1, method="keyword", query="事务")


def test_empty_frozen_search_scope_never_calls_embedding(run_admission_db):
    _engine, actor, context_id, session_id, service = run_admission_db
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=("search_semantic",))
    start_run(service, actor, context_id, session_id, run.run_id)

    def forbidden(_profile):
        pytest.fail("empty scope called an embedding provider")

    result = RunToolGateway(service, embedding_provider_factory=forbidden).search(
        actor, context_id, session_id, run.run_id, fence=1, method="semantic", query="知识")
    assert result == {"mode": "semantic", "complete": True, "candidates": []}
