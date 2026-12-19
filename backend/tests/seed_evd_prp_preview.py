"""Create isolated synthetic Evidence/Proposal browser fixtures in PostgreSQL.

Requires FOLIO_TEST_POSTGRES_URL and FOLIO_PREVIEW_SCHEMA. Never points to the
configured business database; the caller must provide the dedicated POC DB URL.
"""

from __future__ import annotations

import json
import os
import re
from uuid import UUID, uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from folio.agent_runtime.contracts import ActorIdentity
from folio.context_domain import ContextCreate
from folio.evidence_domain import CitationCandidate, EvidenceCandidate, EvidenceSpan
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow, WorkspaceNodeRow
from folio.proposal_domain import ProposalCandidate, ProposalSource
from folio.retrieval_store import text_hash
from folio.session_domain import FrozenSource, PersistedBusinessMessage, PersistedHistoryBundle, SessionRunBasis, SuccessfulTurnCommit
from folio.session_models import RunInputSnapshotRow
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate


def main() -> None:
    base_dsn = os.environ["FOLIO_TEST_POSTGRES_URL"]
    schema = os.environ["FOLIO_PREVIEW_SCHEMA"]
    if not re.fullmatch(r"folio_evd_prp_[a-f0-9]{12}", schema):
        raise ValueError("Preview schema name must be a generated folio_evd_prp_<12 hex> identifier.")
    owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
    base_url = make_url(base_dsn)
    admin_engine = create_engine(base_url)
    with admin_engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    scoped_url = base_url.update_query_dict({"options": f"-csearch_path={schema},public"})
    database_url = scoped_url.render_as_string(hide_password=False)
    migrate(database_url, "head")
    engine = build_engine(database_url)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=UUID(int=0))
    try:
        workspace = WorkspaceService(engine).ensure_default(owner_id)
        actor = actor.model_copy(update={"workspace_id": workspace.id})
        knowledge = KnowledgeTreeService(engine)
        source = knowledge.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="POC 引用来源"))
        source_blocks = [{"id": "source-block", "type": "paragraph", "props": {},
                          "content": [{"type": "text", "text": "PostgreSQL keeps Folio revisions and retrieval intent in one atomic write."}],
                          "children": []}]
        knowledge.save_page(owner_id, workspace.id, source.id, PageEdit(version=1, blocks=source_blocks))
        with Session(engine) as db:
            source_row = db.get(WorkspaceNodeRow, source.id)
            source_revision_id = db.query(PageRevisionRow).filter_by(
                page_id=source.id, revision=source_row.current_revision,
            ).one().revision_id

        targets: dict[str, tuple[UUID, UUID]] = {}
        for slug, title in (("accept", "POC 接受提案"), ("reject", "POC 拒绝提案"),
                            ("stale", "POC 过期版本提案"), ("unavailable", "POC 不可用提案")):
            page = knowledge.create_node(owner_id, workspace.id, NodeCreate(kind="page", title=title))
            initial_blocks = [{"id": f"{slug}-base", "type": "paragraph", "props": {},
                               "content": [{"type": "text", "text": f"{title} 的原始正文。"}], "children": []}]
            knowledge.save_page(owner_id, workspace.id, page.id, PageEdit(version=1, blocks=initial_blocks))
            with Session(engine) as db:
                row = db.query(PageRevisionRow).filter_by(page_id=page.id, revision=2).one()
                targets[slug] = (page.id, row.revision_id)

        session_service = SessionApplicationService(engine)
        # V2 Sessions are Workspace-owned; the previous Context-bound fixture
        # referred to tables removed by the Context product simplification.
        session = session_service.create_for_workspace(actor)
        sources = [
            FrozenSource(page_id=source.id, revision_id=source_revision_id, revision_number=2,
                         title_snapshot="POC 引用来源", origin="context"),
            *(FrozenSource(page_id=page_id, revision_id=revision_id, revision_number=2,
                           title_snapshot=title, origin="context")
              for slug, title in (("accept", "POC 接受提案"), ("reject", "POC 拒绝提案"),
                                  ("stale", "POC 过期版本提案"), ("unavailable", "POC 不可用提案"))
              for page_id, revision_id in (targets[slug],)),
        ]
        answer = "这是经过来源核验的回答，用来演示正式引用。"
        source_text = "PostgreSQL keeps Folio revisions and retrieval intent in one atomic write."
        evidence = EvidenceCandidate(
            page_id=source.id, revision_id=source_revision_id, granularity="fragment", retention_basis="cited",
            spans=(EvidenceSpan(block_id="source-block", block_path=(0,), text_path=("content", 0, "text"),
                                start_cp=0, end_cp=len(source_text), fragment_hash=text_hash(source_text)),),
        )
        proposal_candidates = []
        for slug, title in (("accept", "POC 接受提案"), ("reject", "POC 拒绝提案"),
                             ("stale", "POC 过期版本提案"), ("unavailable", "POC 不可用提案")):
            target_id, base_revision = targets[slug]
            proposal_candidates.append(ProposalCandidate(
                target_page_id=target_id,
                base_revision_id=base_revision,
                blocks=({"id": f"{slug}-candidate", "type": "paragraph", "props": {},
                         "content": [{"type": "text", "text": f"{title}的候选正文。"}], "children": []},),
                rationale="仅用于隔离环境的人工验收夹具。", retention_class="source_bound",
                required_sources=(ProposalSource(page_id=source.id, revision_id=source_revision_id),),
            ))
        start = answer.index("正式引用")
        commit = SuccessfulTurnCommit(
            run_id=uuid4(), expected_history_version=0,
            basis=SessionRunBasis(
                context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
                context_config_version=1, session_config_version=1, session_override_version=1,
                mode="research", capability_ids=("read_page",), search_policy={"keyword": True, "semantic": True},
                effective_sources=tuple(sources),
            ),
            user_message=PersistedBusinessMessage(role="user", content="演示引用与审核。",
                                                   retention_state="retained", retention_class="safe"),
            assistant_message=PersistedBusinessMessage(role="assistant", content=answer,
                                                        retention_state="retained", retention_class="safe"),
            model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                                  omission_reason="policy"),
            evidence=(evidence,),
            citations=(CitationCandidate(message_index=1, anchor_key="preview-citation", message_offset=start,
                                         evidence_indexes=(0,)),),
            proposals=tuple(proposal_candidates),
        )
        # Since V2 the durable Turn references a Workspace-owned immutable
        # RunInputSnapshot, not a Context Snapshot. Seed the exact prerequisite
        # row instead of resurrecting the removed Context tables.
        with Session(engine) as db:
            db.add(RunInputSnapshotRow(
                id=commit.basis.context_snapshot_id, owner_id=owner_id,
                workspace_id=workspace.id, session_id=session.id, schema_version=2,
                basis={
                    "session_config_version": 1, "session_goal": "", "session_instructions": "",
                    "mode_id": "research", "capability_ids": ["read_page"], "web_enabled": False,
                    "search_policy": commit.basis.search_policy, "selectors": [],
                    "sources": [item.model_dump(mode="json") for item in sources], "editable_target": None,
                },
                fingerprint=commit.basis.context_snapshot_fingerprint,
            ))
            db.commit()
        result = session_service.commit_successful_turn(actor, None, session.id, commit)
        knowledge.delete_node(owner_id, workspace.id, targets["unavailable"][0])
        print(json.dumps({
            "workspace_id": str(workspace.id),
            "session_id": str(session.id), "source_page_id": str(source.id),
            "citation_id": str(result.citations[0].citation_id),
            "proposal_ids": [str(item) for item in result.proposal_ids],
            "targets": {slug: str(value[0]) for slug, value in targets.items()},
        }, ensure_ascii=False))
    finally:
        engine.dispose()
        admin_engine.dispose()


if __name__ == "__main__":
    main()
