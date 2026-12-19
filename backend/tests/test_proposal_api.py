from secrets import token_hex
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.auth import LocalWorkspaceAuth
from folio.evidence_domain import CitationCandidate, EvidenceCandidate, EvidenceSpan
from folio.editing_draft_domain import DraftDocumentCitation, DraftDocumentCitationSource
from folio.knowledge import build_engine
from folio.knowledge_tree import PageRevisionRow, WorkspaceNodeRow
from folio.proposal_domain import ProposalCandidate, ProposalSource
from folio.session_domain import FrozenSource, PersistedBusinessMessage, SuccessfulTurnCommit
from folio.session_models import RunInputSnapshotRow
from folio.session_service import SessionApplicationService
from folio.retrieval_store import text_hash
from folio.retrieval_models import PageIndexState
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_session_persistence import _commit_candidate
from tests.test_workspaces import credentials, workspace_client


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_real_api_citation_and_proposal_review_respects_source_lifecycle(database, monkeypatch):
    # This API flow reads citation excerpts added in 0023, so migrate to head.
    migrate(database)
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "a" * 64)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    other_auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    actor = ActorIdentity(owner_id=auth.owner_id, workspace_id=workspace.id)
    page_id, revision_id = uuid4(), uuid4()
    try:
        with Session(engine) as db, db.begin():
            blocks = [{"id": "source", "type": "paragraph", "props": {},
                       "content": [{"type": "text", "text": "stable source phrase"}], "children": []}]
            db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace.id, parent_id=None,
                                    kind="page", title="Source", current_revision=1))
            db.flush()
            db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=blocks))
        service = SessionApplicationService(engine)
        session = service.create_for_workspace(actor)
        initial = _commit_candidate(session.id)
        with Session(engine) as db, db.begin():
            db.add(RunInputSnapshotRow(
                id=initial.basis.context_snapshot_id, owner_id=auth.owner_id, workspace_id=workspace.id,
                session_id=session.id, schema_version=1, basis={"test": True}, fingerprint="a" * 64,
            ))
        basis = initial.basis.model_copy(update={"effective_sources": (FrozenSource(
            page_id=page_id, revision_id=revision_id, revision_number=1,
            title_snapshot="Source", origin="context",
        ),)})
        evidence = EvidenceCandidate(
            page_id=page_id, revision_id=revision_id, granularity="fragment", retention_basis="cited",
            spans=(EvidenceSpan(block_id="source", block_path=(0,), text_path=("content", 0, "text"),
                                start_cp=0, end_cp=20, fragment_hash=text_hash("stable source phrase")),),
        )
        proposal = ProposalCandidate(
            target_page_id=page_id, base_revision_id=revision_id,
            blocks=({"id": "proposal", "type": "paragraph", "props": {},
                     "content": [{"type": "text", "text": "proposed update"}], "children": []},
                    {"id": "citation-anchor", "type": "paragraph", "props": {},
                     "content": [{"type": "folioCitation", "props": {
                         "documentCitationId": str(citation_id := uuid4()), "displayLabel": "[1]",
                     }}], "children": []}),
            rationale="Based on the cited source.", retention_class="source_bound",
            required_sources=(ProposalSource(page_id=page_id, revision_id=revision_id),),
            document_citations=(DraftDocumentCitation(citation_id=citation_id, sources=(
                DraftDocumentCitationSource(
                    source_id=uuid4(), source_kind="internal", page_id=page_id,
                    revision_id=revision_id, granularity="fragment",
                    spans=(EvidenceSpan(
                        block_id="source", block_path=(0,), text_path=("content", 0, "text"),
                        start_cp=0, end_cp=20, fragment_hash=text_hash("stable source phrase"),
                    ),),
                ),
            )),),
        )
        commit = SuccessfulTurnCommit(**{
            **initial.model_dump(), "basis": basis, "assistant_message": PersistedBusinessMessage(
                role="assistant", content="This is the sourced conclusion.", retention_state="retained",
                retention_class="safe",
            ), "evidence": (evidence,),
            "citations": (CitationCandidate(message_index=1, anchor_key="citation-anchor", evidence_indexes=(0,)),),
            "proposals": (proposal,),
        })
        result = service.commit_successful_turn(actor, None, session.id, commit)
        base = f"/api/workspaces/{workspace.id}/sessions/{session.id}"
        with workspace_client(database, auth) as client:
            citation = client.get(f"{base}/citations/{result.citations[0].citation_id}", headers=credentials(auth))
            assert citation.status_code == 200 and citation.json()["status"] == "available"
            proposal_response = client.get(f"{base}/proposals/{result.proposal_ids[0]}", headers=credentials(auth))
            assert proposal_response.status_code == 200
            assert proposal_response.json()["candidate_blocks"][0]["content"][0]["text"] == "proposed update"
            assert proposal_response.json()["candidate_document_citations"][0]["citation_id"] == str(citation_id)
            assert client.get(f"{base}/proposals/{result.proposal_ids[0]}",
                              headers=credentials(other_auth)).status_code in {401, 404}
            accepted = client.post(f"{base}/proposals/{result.proposal_ids[0]}/accept",
                                   headers=credentials(auth), json={"expected_status_version": 1})
            assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
            document_citation = client.get(
                f"/api/workspaces/{workspace.id}/pages/{page_id}/revisions/2/citations/{citation_id}",
                headers=credentials(auth),
            )
            assert document_citation.status_code == 200
            assert document_citation.json()["status"] == "available"
            assert document_citation.json()["sources"][0]["revision_id"] == str(revision_id)
            replay = client.post(f"{base}/proposals/{result.proposal_ids[0]}/accept",
                                 headers=credentials(auth), json={"expected_status_version": 1})
            assert replay.status_code == 200 and replay.json()["accepted_revision_id"] == accepted.json()["accepted_revision_id"]
            rejected = client.post(f"{base}/proposals/{result.proposal_ids[0]}/reject",
                                   headers=credentials(auth), json={"expected_status_version": 1})
            assert rejected.status_code == 409
            forged_citation = client.get(f"{base}/citations/{uuid4()}", headers=credentials(auth))
            assert forged_citation.status_code == 200 and forged_citation.json()["status"] == "unavailable"
            transcript = client.get(f"{base}/history", headers=credentials(auth)).json()
            assistant = next(item for item in transcript["messages"] if item["role"] == "assistant")
            assert assistant["citations"][0]["citation_id"] == str(result.citations[0].citation_id)
        SessionApplicationService(engine).delete(actor, None, session.id)
        from folio.knowledge_tree import KnowledgeTreeService
        accepted_page = KnowledgeTreeService(engine).read_page(auth.owner_id, workspace.id, page_id)
        assert accepted_page.version == 2
        assert accepted_page.blocks[0]["content"][0]["text"] == "proposed update"
        # 文档 Citation 归 Page Revision 所有，不归 Session 所有；删除会话
        # 必须清理会话历史，但不能切断已接受文档的来源溯源。
        with workspace_client(database, auth) as client:
            persisted_document_citation = client.get(
                f"/api/workspaces/{workspace.id}/pages/{page_id}/revisions/2/citations/{citation_id}",
                headers=credentials(auth),
            )
            assert persisted_document_citation.status_code == 200
            assert persisted_document_citation.json()["status"] == "available"
            assert persisted_document_citation.json()["sources"][0]["revision_id"] == str(revision_id)
        if database.startswith("postgresql"):
            with Session(engine) as db:
                state = db.scalar(select(PageIndexState).where(
                    PageIndexState.workspace_id == workspace.id, PageIndexState.page_id == page_id,
                ))
                assert state is not None and state.desired_revision == accepted_page.version
    finally:
        engine.dispose()
