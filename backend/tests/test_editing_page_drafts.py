from secrets import token_hex
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.run_domain import RunState
from folio.agent_runtime.tool_registry import WEB_TOOLS
from folio.agent_runtime.source_ledger import SourceLedger
from folio.auth import LocalWorkspaceAuth
from folio.editing_draft_domain import EditingDraftSource, EditingPageDraftCandidate
from folio.editing_draft_models import EditingPageDraftRow
from folio.evidence_models import ExternalEvidenceExcerptRow, ExternalEvidenceRow
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, WorkspaceNodeRow
from folio.run_service import RunAdmissionService
from folio.run_models import AgentRunRow
from folio.session_domain import PersistedBusinessMessage, PersistedHistoryBundle, SuccessfulTurnCommit
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_workspaces import credentials, workspace_client


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_editing_run_freezes_public_web_capabilities_on_by_default_with_opt_out(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())

    enabled_session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, enabled_session.id,
                      expected_config_version=enabled_session.config_version, mode_id="editing")
    enabled = runs.admit(actor, None, enabled_session.id, uuid4(), capability_ids=None)
    assert set(WEB_TOOLS).issubset(enabled.basis.capability_ids)

    disabled_session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, disabled_session.id,
                      expected_config_version=disabled_session.config_version, mode_id="editing")
    disabled = runs.admit(actor, None, disabled_session.id, uuid4(), capability_ids=None, web_enabled=False)
    assert not set(WEB_TOOLS).intersection(disabled.basis.capability_ids)
    engine.dispose()


def _create_draft_turn(engine, actor, session_id, *, title="草稿页面", blocks=None):
    sessions = SessionApplicationService(engine)
    session = sessions.get_for_workspace(actor, session_id)
    if session.mode_id != "editing":
        sessions.set_mode(actor, None, session_id, expected_config_version=session.config_version,
                          mode_id="editing")
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    admission = runs.admit(actor, None, session_id, uuid4(), capability_ids=None)
    assert admission.basis is not None and admission.expected_history_version is not None
    assert "create_page_draft_candidate" in admission.basis.capability_ids
    runs.transition(actor, None, session_id, admission.run_id, fence=1, target=RunState.PREPARING)
    runs.transition(actor, None, session_id, admission.run_id, fence=1, target=RunState.RUNNING)
    runs.transition(actor, None, session_id, admission.run_id, fence=1, target=RunState.COMMITTING)
    candidate = EditingPageDraftCandidate(
        title=title,
        blocks=tuple(blocks or [{
            "id": "paragraph", "type": "paragraph", "props": {},
            "content": [{"type": "text", "text": "候选文档正文", "styles": {}}], "children": [],
        }]),
    )
    commit = SuccessfulTurnCommit(
        run_id=admission.run_id, expected_history_version=admission.expected_history_version,
        basis=admission.basis,
        user_message=PersistedBusinessMessage(role="user", content="请新建一篇页面",
                                              retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content="页面草稿已准备好。",
                                                   retention_state="retained", retention_class="safe"),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                             omission_reason="policy"),
        new_page_draft=candidate,
    )
    result = runs.commit_successful_run(actor, None, session_id, admission.run_id,
                                        fence=1, commit=commit, ledger=SourceLedger())
    assert result.new_page_draft_id == candidate.draft_id
    return candidate.draft_id


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_partial_run_atomically_persists_editing_draft_without_claiming_success(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=session.config_version, mode_id="editing")
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    admitted = runs.admit(actor, None, session.id, uuid4(), capability_ids=None)
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.PREPARING)
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.RUNNING)
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.COMMITTING)
    candidate = EditingPageDraftCandidate(title="待审核草稿", blocks=({
        "id": "p1", "type": "paragraph", "props": {},
        "content": [{"type": "text", "text": "候选正文", "styles": {}}], "children": [],
    },))
    commit = SuccessfulTurnCommit(
        run_id=admitted.run_id, expected_history_version=admitted.expected_history_version,
        basis=admitted.basis,
        user_message=PersistedBusinessMessage(role="user", content="创建草稿",
                                              retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content="执行未完整完成，草稿已保留。",
                                                   retention_state="retained", retention_class="safe"),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                             omission_reason="policy"),
        new_page_draft=candidate,
    )
    first = runs.commit_partial_run(actor, None, session.id, admitted.run_id, fence=1,
                                    commit=commit, ledger=SourceLedger())
    replay = runs.commit_partial_run(actor, None, session.id, admitted.run_id, fence=1,
                                     commit=commit, ledger=SourceLedger())
    assert first.new_page_draft_id == candidate.draft_id
    assert replay.idempotent_replay and replay.turn_id == first.turn_id
    state = runs.status(actor, None, session.id, admitted.run_id)
    assert (state.status, state.terminal_code) == ("partial", "partial_result")
    with Session(engine) as db:
        assert db.get_one(AgentRunRow, admitted.run_id).committed_turn_id == first.turn_id
        draft = db.get(EditingPageDraftRow, candidate.draft_id)
        assert draft is not None and draft.title == "待审核草稿"
    history = sessions.history(actor, None, session.id)
    assert history.messages[-1].content == "执行未完整完成，草稿已保留。"
    engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_new_page_commit_distinguishes_content_sources_from_browse_only_leads(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    browse_page = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="目录线索"))
    read_page = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="正文资料"))
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=session.config_version, mode_id="editing")
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    admitted = runs.admit(actor, None, session.id, uuid4(), capability_ids=None)
    assert admitted.basis is not None
    frozen = {item.page_id: item.revision_id for item in admitted.basis.effective_sources}
    assert browse_page.id in frozen and read_page.id in frozen
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.PREPARING)
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.RUNNING)
    runs.transition(actor, None, session.id, admitted.run_id, fence=1, target=RunState.COMMITTING)

    ledger = SourceLedger()
    ledger.register_formal(origin="tool", page_id=browse_page.id, revision_id=frozen[browse_page.id],
                          granularity="page", evidence_eligible=False)
    ledger.register_formal(origin="tool", page_id=read_page.id, revision_id=frozen[read_page.id],
                          granularity="page", evidence_eligible=True)
    candidate = EditingPageDraftCandidate(
        title="依据正文资料的说明",
        blocks=({"id": "p1", "type": "paragraph", "props": {},
                 "content": [{"type": "text", "text": "候选正文", "styles": {}}], "children": []},),
        formal_sources=(EditingDraftSource(page_id=read_page.id, revision_id=frozen[read_page.id]),),
    )
    commit = SuccessfulTurnCommit(
        run_id=admitted.run_id, expected_history_version=admitted.expected_history_version,
        basis=admitted.basis,
        user_message=PersistedBusinessMessage(role="user", content="创建说明",
                                              retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content=None,
                                                   retention_state="omitted", retention_class="unknown"),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                             omission_reason="policy"),
        new_page_draft=candidate,
    )

    result = runs.commit_successful_run(actor, None, session.id, admitted.run_id, fence=1,
                                        commit=commit, ledger=ledger)
    assert result.new_page_draft_id == candidate.draft_id
    engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_staged_page_draft_refresh_cancel_confirm_and_idempotent_replay(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    tree = KnowledgeTreeService(engine)
    folder = tree.create_node(auth.owner_id, workspace.id, NodeCreate(kind="folder", title="Research"))
    draft_id = _create_draft_turn(engine, actor, session.id)
    base = f"/api/workspaces/{workspace.id}/sessions/{session.id}/document-drafts"
    try:
        with Session(engine) as db:
            draft = db.get_one(EditingPageDraftRow, draft_id)
            assert draft.status == "pending" and draft.blocks is not None
            assert db.scalar(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace.id,
                WorkspaceNodeRow.title == "草稿页面",
            )) is None
        with workspace_client(database, auth) as client:
            other = LocalWorkspaceAuth(uuid4(), token_hex(32))
            assert client.get(base, headers=credentials(other)).status_code in {401, 404}
            listed = client.get(base, headers=credentials(auth))
            assert listed.status_code == 200 and listed.json()[0]["id"] == str(draft_id)
            preview = client.get(f"{base}/{draft_id}", headers=credentials(auth))
            assert preview.status_code == 200
            assert preview.json()["blocks"][0]["content"][0]["text"] == "候选文档正文"
            assert client.get(f"{base}/{draft_id}", headers=credentials(other)).status_code in {401, 404}
            request = {"request_id": str(uuid4()), "title": "最终标题",
                       "destination_folder_id": str(folder.id)}
            created = client.post(f"{base}/{draft_id}/create", headers=credentials(auth), json=request)
            assert created.status_code == 201, created.text
            page_id = UUID(created.json()["page_id"])
            replay = client.post(f"{base}/{draft_id}/create", headers=credentials(auth), json=request)
            assert replay.status_code == 200 and replay.json()["idempotent_replay"] is True
            assert UUID(replay.json()["page_id"]) == page_id
            changed = {**request, "title": "不同参数"}
            assert client.post(f"{base}/{draft_id}/create", headers=credentials(auth), json=changed).status_code == 409
        other = LocalWorkspaceAuth(uuid4(), token_hex(32))
        with workspace_client(database, other) as other_client:
            assert other_client.get(f"{base}/{draft_id}", headers=credentials(other)).status_code == 404
        page = tree.read_page(auth.owner_id, workspace.id, page_id)
        assert page.title == "最终标题" and page.version == 1
        assert page.blocks[0]["content"][0]["text"] == "候选文档正文"
        with Session(engine) as db:
            row = db.get_one(EditingPageDraftRow, draft_id)
            assert row.status == "created" and row.blocks is None and row.source_refs is None
            assert db.scalar(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace.id,
                WorkspaceNodeRow.title == "最终标题",
            )) == page_id
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_confirmed_document_keeps_distinct_quotes_from_same_external_page(database):
    """Different claims may cite different exact excerpts from one verified page."""
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    draft_id = _create_draft_turn(engine, actor, session.id)
    first_id, second_id, source_id = uuid4(), uuid4(), uuid4()
    first_quote = "Python 文档给出了具体的异常处理示例。"
    second_quote = "Python 文档说明异常会沿调用栈传播。"
    blocks = []
    citations = []
    for citation_id, quote, block_id in (
        (first_id, first_quote, "first"), (second_id, second_quote, "second"),
    ):
        blocks.append({
            "id": block_id, "type": "paragraph", "props": {},
            "content": [
                {"type": "text", "text": "经核验的说明", "styles": {}},
                {"type": "folioCitation", "props": {
                    "documentCitationId": str(citation_id), "displayLabel": "[1]",
                }},
            ], "children": [],
        })
        citations.append({
            "citation_id": str(citation_id),
            "sources": [{"source_id": str(source_id), "source_kind": "external",
                         "provider": "web", "source_url": "https://example.com/python",
                         "title": "Python 官方教程", "excerpt": quote}],
        })
    with Session(engine) as db, db.begin():
        draft = db.get_one(EditingPageDraftRow, draft_id)
        draft.blocks = blocks
        draft.source_refs = {
            "formal": [], "external_source_ids": [str(source_id)],
            "document_citations": citations, "fingerprint": "test-only",
        }
        db.add(ExternalEvidenceRow(
            id=source_id, owner_id=auth.owner_id, workspace_id=workspace.id,
            session_id=session.id, turn_id=draft.turn_id, source_order=0,
            provider="web", requested_url="https://example.com/python",
            final_url="https://example.com/python", title="Python 官方教程",
            content_fingerprint=sha256(b"verified page").hexdigest(),
            fetched_at=datetime.now(UTC), deleted_at=None,
        ))
        db.flush()
        db.add_all([
            ExternalEvidenceExcerptRow(
                source_id=source_id, excerpt_order=order, session_id=session.id,
                turn_id=draft.turn_id, quote=quote, start_cp=order * 100,
                end_cp=order * 100 + len(quote), excerpt_hash=sha256(quote.encode()).hexdigest(),
            )
            for order, quote in enumerate((first_quote, second_quote))
        ])

    base = f"/api/workspaces/{workspace.id}/sessions/{session.id}/document-drafts/{draft_id}"
    try:
        with workspace_client(database, auth) as client:
            response = client.post(f"{base}/create", headers=credentials(auth), json={
                "request_id": str(uuid4()), "title": "异常处理入门", "destination_folder_id": None,
            })
            assert response.status_code == 201, response.text
            page_id = UUID(response.json()["page_id"])
            for citation_id, expected_quote in ((first_id, first_quote), (second_id, second_quote)):
                resolved = client.get(
                    f"/api/workspaces/{workspace.id}/pages/{page_id}/revisions/1/citations/{citation_id}",
                    headers=credentials(auth),
                )
                assert resolved.status_code == 200
                assert resolved.json()["sources"][0]["excerpt"] == expected_quote

            removed = client.delete(
                f"/api/workspaces/{workspace.id}/pages/{page_id}/revisions/1/citations/{first_id}/sources/{source_id}",
                headers=credentials(auth),
            )
            assert removed.status_code == 204
            for citation_id in (first_id, second_id):
                resolved = client.get(
                    f"/api/workspaces/{workspace.id}/pages/{page_id}/revisions/1/citations/{citation_id}",
                    headers=credentials(auth),
                )
                assert resolved.json()["sources"][0]["status"] == "unavailable"
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_concurrent_duplicate_page_create_serializes_to_one_page(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    draft_id = _create_draft_turn(engine, actor, session.id)
    service = __import__("folio.editing_draft_service", fromlist=["EditingPageDraftApplicationService"]).EditingPageDraftApplicationService(engine)
    request_id = uuid4()
    barrier = Barrier(2)

    def create_once():
        barrier.wait()
        return service.create(actor, session.id, draft_id, request_id=request_id,
                              title="竞争创建", destination_folder_id=None)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = tuple(pool.map(lambda _index: create_once(), range(2)))
        assert len({item.page_id for item in results}) == 1
        assert sorted(item.idempotent_replay for item in results) == [False, True]
        with Session(engine) as db:
            assert db.scalar(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace.id,
                WorkspaceNodeRow.title == "竞争创建",
            )) is not None
            assert db.scalar(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace.id,
                WorkspaceNodeRow.title == "竞争创建",
            )) == results[0].page_id
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_cancel_and_expiry_clear_staged_content_without_knowledge_write(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    draft_id = _create_draft_turn(engine, actor, session.id)
    base = f"/api/workspaces/{workspace.id}/sessions/{session.id}/document-drafts"
    try:
        with workspace_client(database, auth) as client:
            cancelled = client.delete(f"{base}/{draft_id}", headers=credentials(auth))
            assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
            assert client.get(f"{base}/{draft_id}", headers=credentials(auth)).json()["blocks"] == []
        with Session(engine) as db:
            row = db.get_one(EditingPageDraftRow, draft_id)
            assert row.title is None and row.blocks is None and row.source_refs is None
            assert row.content_cleared_at is not None

        # A new Run gets its own separately cancellable draft; expiry is a
        # database-time state transition that clears the full candidate body.
        second = _create_draft_turn(engine, actor, session.id, title="过期草稿")
        with Session(engine) as db, db.begin():
            row = db.get_one(EditingPageDraftRow, second)
            row.expires_at = row.created_at.replace(year=row.created_at.year - 1)
        with workspace_client(database, auth) as client:
            response = client.get(f"{base}/{second}", headers=credentials(auth))
            assert response.status_code == 200
            assert response.json()["summary"]["status"] == "expired"
            assert response.json()["blocks"] == []
        with Session(engine) as db:
            assert db.scalar(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace.id,
                WorkspaceNodeRow.title.in_(("草稿页面", "过期草稿")),
            )) is None
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
@pytest.mark.parametrize("malformed_refs", [[], {"formal": "not-an-array"},
                                             {"formal": [{"page_id": "invalid"}],
                                              "external_source_ids": ["invalid"]}])
def test_malformed_persisted_source_manifest_fails_closed(database, malformed_refs):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    draft_id = _create_draft_turn(engine, actor, session.id)
    base = f"/api/workspaces/{workspace.id}/sessions/{session.id}/document-drafts"
    try:
        with Session(engine) as db, db.begin():
            row = db.get_one(EditingPageDraftRow, draft_id)
            row.source_refs = malformed_refs
        with workspace_client(database, auth) as client:
            response = client.get(f"{base}/{draft_id}", headers=credentials(auth))
            assert response.status_code == 404
    finally:
        engine.dispose()
