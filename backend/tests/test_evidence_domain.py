from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from time import monotonic, sleep

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from folio.evidence_domain import (
    CitationCandidate, EvidenceCandidate, EvidenceSpan, ExternalEvidenceCandidate,
    ExternalExcerptCandidate, locator_fingerprint, validate_candidate,
)
from folio.evidence_models import (
    CitationEvidenceRow, CitationExternalEvidenceRow, CitationRow, EvidenceRecordRow,
    ExternalEvidenceExcerptRow, ExternalEvidenceRow,
)
from folio.evidence_service import EvidencePersistenceService
from folio.knowledge import build_engine
from folio.context_models import ContextRow
from folio.knowledge_tree import KnowledgeTreeService, PageRevisionRow, WorkspaceNodeRow
from folio.session_models import SessionMessageRow, SessionRow, SessionTurnRow
from folio.session_domain import FrozenSource
from folio.session_service import SessionApplicationService, SessionSourceUnavailable
from folio.agent_runtime.contracts import ActorIdentity
from folio.workspaces import WorkspaceRow
from tests.db import migrate


def seed_session_turn(engine):
    owner_id, workspace_id, context_id, session_id, turn_id = (uuid4() for _ in range(5))
    user_message_id, assistant_message_id = uuid4(), uuid4()
    with Session(engine) as db, db.begin():
        db.add(WorkspaceRow(id=workspace_id, owner_id=owner_id, name="test", is_default=True))
        db.flush()
        db.add(SessionRow(
            id=session_id, owner_id=owner_id, workspace_id=workspace_id, context_id=None, workspace_owned=True,
            title=None, title_source="untitled", mode_id="research", config_version=1, override_version=1,
            history_version=1, next_turn_sequence=2, next_message_sequence=3,
        ))
        db.flush()
        db.add(SessionTurnRow(
            id=turn_id, session_id=session_id, run_id=uuid4(), turn_sequence=1, history_version=1,
            commit_digest="a" * 64, context_snapshot_id=uuid4(), context_snapshot_fingerprint="b" * 64,
            context_config_version=1, session_config_version=1, session_override_version=1,
            mode_id="research", capability_ids=[], search_policy={},
        ))
        db.flush()
        for message_id, sequence, role in ((user_message_id, 1, "user"), (assistant_message_id, 2, "assistant")):
            db.add(SessionMessageRow(
                id=message_id, session_id=session_id, turn_id=turn_id, message_sequence=sequence,
                role=role, content=None, retention_state="omitted", retention_class="transient",
                replay_eligible=False,
            ))
    return owner_id, workspace_id, context_id, session_id, turn_id, user_message_id, assistant_message_id


def span(block_id: str, path: list[int], start: int, end: int, digest: str) -> EvidenceSpan:
    return EvidenceSpan(
        block_id=block_id, block_path=path, text_path=[0, "text"], start_cp=start, end_cp=end,
        fragment_hash=digest,
    )


def test_locator_fingerprint_uses_exact_ordered_structural_identity():
    first = span("same", [0], 0, 4, "a" * 64)
    repeated_id_elsewhere = span("same", [1], 0, 4, "a" * 64)
    assert locator_fingerprint("fragment", (first,)) == locator_fingerprint("fragment", (first,))
    assert locator_fingerprint("fragment", (first,)) != locator_fingerprint("fragment", (repeated_id_elsewhere,))
    assert locator_fingerprint("fragment", (first, repeated_id_elsewhere)) != locator_fingerprint(
        "fragment", (repeated_id_elsewhere, first),
    )


def test_candidate_validates_unicode_half_open_span_and_utf16_projection():
    from folio.retrieval_chunker import text_hash

    text = "A😀e\u0301终"
    blocks = [{"id": "b", "type": "paragraph", "content": [{"type": "text", "text": text}]}]
    candidate = EvidenceCandidate(
        page_id=uuid4(), revision_id=uuid4(), granularity="fragment", retention_basis="cited",
        spans=(EvidenceSpan(
            block_id="b", block_path=[0], text_path=["content", 0, "text"], start_cp=1, end_cp=4,
            fragment_hash=text_hash(text[1:4]),
        ),),
    )
    resolved = validate_candidate(candidate, blocks)
    assert resolved[0].text == "😀e\u0301终"[:3]
    assert (resolved[0].start_utf16, resolved[0].end_utf16) == (1, 5)


def test_candidate_rejects_fragment_hash_and_non_half_open_ranges():
    blocks = [{"id": "b", "type": "paragraph", "content": [{"type": "text", "text": "abc"}]}]
    candidate = EvidenceCandidate(
        page_id=uuid4(), revision_id=uuid4(), granularity="fragment", retention_basis="retained",
        spans=(EvidenceSpan(
            block_id="b", block_path=[0], text_path=["content", 0, "text"], start_cp=1, end_cp=3,
            fragment_hash="0" * 64,
        ),),
    )
    with pytest.raises(ValueError, match="fragment"):
        validate_candidate(candidate, blocks)


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_table_cell_citation_resolves_each_exact_header_and_data_cell(database):
    """Citation locators survive persistence for repeated table headers and row cells."""
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, _context_id, session_id, turn_id, user_id, assistant_id = seed_session_turn(engine)
    page_id, revision_id = uuid4(), uuid4()
    header = ("Component", "Limit")
    selected_row = ("Atlas", "37 N·m beta-row-anchor")
    blocks = [{
        "id": "release-table", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [
            {"cells": [[{"type": "text", "text": cell}] for cell in header]},
            {"cells": [[{"type": "text", "text": cell}] for cell in selected_row]},
        ]},
    }]
    with Session(engine) as db, db.begin():
        db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace_id, parent_id=None,
                                kind="page", title="Release matrix", current_revision=1))
        db.flush()
        db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=blocks))
        assistant = db.get_one(SessionMessageRow, assistant_id)
        assistant.content = "The Atlas operating limit is [1]."
        assistant.retention_state = "retained"
        assistant.retention_class = "safe"

    from folio.retrieval_store import text_hash
    spans = []
    for row_index, row in ((0, header), (1, selected_row)):
        for cell_index, value in enumerate(row):
            spans.append(EvidenceSpan(
                block_id="release-table", block_path=[0],
                text_path=["content", "rows", row_index, "cells", cell_index, 0, "text"],
                start_cp=0, end_cp=len(value), fragment_hash=text_hash(value),
            ))
    candidate = EvidenceCandidate(
        page_id=page_id, revision_id=revision_id, granularity="fragment", retention_basis="cited",
        spans=tuple(spans),
    )
    try:
        with Session(engine) as db, db.begin():
            persisted = EvidencePersistenceService().persist_successful_turn(
                db, owner_id=owner_id, workspace_id=workspace_id, session_id=session_id, turn_id=turn_id,
                authorized_sources=((page_id, revision_id),), message_ids=(user_id, assistant_id),
                candidates=(candidate,), citations=(CitationCandidate(
                    message_index=1, anchor_key="table-limit", evidence_indexes=(0,),
                ),),
            )
            citation_id = persisted.citations[0].citation_id

        resolved = SessionApplicationService(engine).resolve_citation(
            ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), None, session_id, citation_id,
        )
        assert resolved.status == "available"
        assert resolved.evidence[0].revision_id == revision_id
        assert [span.text for span in resolved.evidence[0].spans] == [*header, *selected_row]
        assert [span.text_path for span in resolved.evidence[0].spans] == [
            ("content", "rows", row_index, "cells", cell_index, 0, "text")
            for row_index, row in ((0, header), (1, selected_row))
            for cell_index, _ in enumerate(row)
        ]
    finally:
        engine.dispose()


def test_page_and_block_evidence_shape_is_unambiguous():
    with pytest.raises(ValueError):
        EvidenceCandidate(page_id=uuid4(), revision_id=uuid4(), granularity="page",
                          retention_basis="retained", spans=(span("b", [0], 0, 1, "a" * 64),))
    with pytest.raises(ValueError):
        EvidenceCandidate(page_id=uuid4(), revision_id=uuid4(), granularity="fragment",
                          retention_basis="retained", spans=())


def test_citation_anchor_and_evidence_refs_are_validated():
    with pytest.raises(ValueError):
        CitationCandidate(message_index=3, anchor_key="ref-1", evidence_indexes=(0,))
    with pytest.raises(ValueError):
        CitationCandidate(message_index=1, anchor_key="", evidence_indexes=())


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_persistence_reuses_same_turn_locator_but_keeps_distinct_paths(database):
    migrate(database, "head")
    engine_database = build_engine(database)
    owner_id, workspace_id, _context_id, session_id, turn_id, user_id, assistant_id = seed_session_turn(engine_database)
    with Session(engine_database) as db, db.begin():
        assistant = db.get_one(SessionMessageRow, assistant_id)
        assistant.content = "Answer with a citation."
        assistant.retention_state = "retained"
        assistant.retention_class = "safe"
    page_id, revision_id = uuid4(), uuid4()
    blocks = [
        {"id": "dup", "type": "paragraph", "content": [{"type": "text", "text": "known fact"}]},
        {"id": "dup", "type": "paragraph", "content": [{"type": "text", "text": "known fact"}]},
    ]
    with Session(engine_database) as db, db.begin():
        db.add(WorkspaceNodeRow(id=page_id, workspace_id=workspace_id, parent_id=None, kind="page",
                                title="Source", current_revision=1))
        db.flush()
        db.add(PageRevisionRow(page_id=page_id, revision=1, revision_id=revision_id, blocks=blocks))
    from folio.retrieval_store import text_hash
    first = EvidenceCandidate(page_id=page_id, revision_id=revision_id, granularity="fragment",
        retention_basis="cited", spans=(EvidenceSpan(block_id="dup", block_path=[0],
        text_path=["content", 0, "text"], start_cp=0, end_cp=10, fragment_hash=text_hash("known fact")),))
    same = first.model_copy(deep=True)
    other_path = first.model_copy(update={"spans": (first.spans[0].model_copy(update={"block_path": (1,)}),)})
    # Use the same UoW as the owning Turn; no service commit is allowed.
    with Session(engine_database) as db, db.begin():
        result = EvidencePersistenceService().persist_successful_turn(
            db, owner_id=owner_id, workspace_id=workspace_id, session_id=session_id, turn_id=turn_id,
            authorized_sources=((page_id, revision_id),), message_ids=(user_id, assistant_id),
            candidates=(first, same, other_path),
            citations=(CitationCandidate(message_index=1, anchor_key="answer-0", evidence_indexes=(0, 1, 2)),),
        )
        assert len(result.evidence_ids) == 2
        assert len(result.citations) == 1
        assert len(result.citations[0].evidence_ids) == 2
        citation_id = result.citations[0].citation_id
    second_turn = uuid4()
    with Session(engine_database) as db, db.begin():
        db.add(SessionTurnRow(
            id=second_turn, session_id=session_id, run_id=uuid4(), turn_sequence=2, history_version=2,
            commit_digest="c" * 64, context_snapshot_id=uuid4(), context_snapshot_fingerprint="d" * 64,
            context_config_version=1, session_config_version=1, session_override_version=1,
            mode_id="research", capability_ids=[], search_policy={},
        ))
    with Session(engine_database) as db, db.begin():
        next_turn = EvidencePersistenceService().persist_successful_turn(
            db, owner_id=owner_id, workspace_id=workspace_id, session_id=session_id, turn_id=second_turn,
            authorized_sources=((page_id, revision_id),), message_ids=(user_id, assistant_id),
            candidates=(first.model_copy(update={"retention_basis": "retained"}),), citations=(),
        )
        assert next_turn.evidence_ids[0] not in result.evidence_ids
    try:
        with Session(engine_database) as db:
            assert db.query(EvidenceRecordRow).filter_by(session_id=session_id, turn_id=turn_id).count() == 2
            assert db.query(CitationEvidenceRow).filter_by(session_id=session_id, turn_id=turn_id).count() == 2
        resolver = SessionApplicationService(engine_database)
        view = resolver.resolve_citation(
            ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), None, session_id, citation_id,
        )
        assert view.status == "available"
        assert len(view.evidence) == 2
        assert view.evidence[0].spans[0].text == "known fact"
        tree = KnowledgeTreeService(engine_database)
        tree.delete_node(owner_id, workspace_id, page_id)
        unavailable = resolver.resolve_citation(
            ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), None, session_id, citation_id,
        )
        assert unavailable.status == "unavailable" and unavailable.evidence == () and unavailable.citation is None
        trash = tree.list_trash(owner_id, workspace_id)[0]
        tree.restore_trash(owner_id, workspace_id, trash.id)
        assert resolver.resolve_citation(
            ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), None, session_id, citation_id,
        ).status == "available"
        if database.startswith("postgresql"):
            # Queue a Knowledge write ahead of a Citation read while both are
            # blocked on the Workspace lock. The reader must see the committed
            # trash state or fail closed, never return a stale source snapshot.
            with engine_database.connect() as blocker:
                blocker.begin()
                blocker.execute(text("SELECT id FROM workspaces WHERE id = :id FOR UPDATE"), {"id": workspace_id})
                with ThreadPoolExecutor(max_workers=3) as pool:
                    deletion = pool.submit(tree.delete_node, owner_id, workspace_id, page_id)

                    def wait_for_lock_waiters(expected: int) -> None:
                        deadline = monotonic() + 10
                        while monotonic() < deadline:
                            with engine_database.connect() as observer:
                                count = observer.scalar(text(
                                    "SELECT count(*) FROM pg_stat_activity "
                                    "WHERE datname = current_database() AND wait_event_type = 'Lock' "
                                    "AND pid <> pg_backend_pid()"
                                ))
                            if count >= expected:
                                return
                            sleep(0.02)
                        raise AssertionError(f"Expected {expected} PostgreSQL lock waiters.")

                    wait_for_lock_waiters(1)
                    reading = pool.submit(
                        resolver.resolve_citation,
                        ActorIdentity(owner_id=owner_id, workspace_id=workspace_id),
                            None, session_id, citation_id,
                    )
                    wait_for_lock_waiters(2)
                    from tests.test_session_persistence import _commit_candidate
                    turn_commit = _commit_candidate(session_id, expected=1)
                    turn_commit = turn_commit.model_copy(update={
                        "basis": turn_commit.basis.model_copy(update={"effective_sources": (FrozenSource(
                            page_id=page_id, revision_id=revision_id, revision_number=1,
                            title_snapshot="Source", origin="context",
                        ),)}),
                    })
                    committing = pool.submit(
                        resolver.commit_successful_turn,
                        ActorIdentity(owner_id=owner_id, workspace_id=workspace_id),
                            None, session_id, turn_commit,
                    )
                    wait_for_lock_waiters(3)
                    blocker.commit()
                    deletion.result(timeout=10)
                    raced = reading.result(timeout=10)
                    with pytest.raises(SessionSourceUnavailable):
                        committing.result(timeout=10)
            assert raced.status == "unavailable" and raced.evidence == () and raced.citation is None
    finally:
        engine_database.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_external_citation_persists_only_exact_excerpt_and_deletion_keeps_tombstone(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, _context_id, session_id, turn_id, user_id, assistant_id = seed_session_turn(engine)
    source_id = uuid4()
    body = "文章说明了可验证的设计边界😀，完整页面正文不应存入数据库。"
    quote = "可验证的设计边界😀"
    start = body.index(quote)
    candidate = ExternalEvidenceCandidate(
        source_id=source_id, provider="tavily", requested_url="https://example.org/report",
        final_url="https://example.org/report", title="公开研究页面",
        content_fingerprint=sha256(body.encode("utf-8")).hexdigest(), fetched_at=datetime.now(UTC),
        excerpts=(ExternalExcerptCandidate(
            quote=quote, start_cp=start, end_cp=start + len(quote),
            excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
        ),),
    )
    with Session(engine) as db, db.begin():
        assistant = db.get_one(SessionMessageRow, assistant_id)
        assistant.content = "研究结论。"
        assistant.retention_state = "retained"
        assistant.retention_class = "safe"
    try:
        with Session(engine) as db, db.begin():
            persisted = EvidencePersistenceService().persist_successful_turn(
                db, owner_id=owner_id, workspace_id=workspace_id, session_id=session_id,
                turn_id=turn_id, authorized_sources=(), message_ids=(user_id, assistant_id),
                candidates=(), external_candidates=(candidate,),
                citations=(CitationCandidate(
                    message_index=1, anchor_key="external-anchor", external_indexes=(0,),
                ),),
            )
            citation_id = persisted.citations[0].citation_id
            assert persisted.citations[0].external_source_ids == (source_id,)

        with Session(engine) as db:
            source_row = db.get_one(ExternalEvidenceRow, source_id)
            assert body not in source_row.title and body not in (source_row.final_url or "")
            saved = db.query(ExternalEvidenceExcerptRow).filter_by(source_id=source_id).one()
            assert saved.quote == quote and body not in saved.quote
            assert db.query(CitationExternalEvidenceRow).filter_by(external_source_id=source_id).count() == 1

        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        service = SessionApplicationService(engine)
        resolved = service.resolve_citation(actor, None, session_id, citation_id)
        assert resolved.status == "available"
        assert resolved.external_sources[0].url == "https://example.org/report"
        assert resolved.external_sources[0].excerpts[0].quote == quote

        # Durable coordinates and hashes are revalidated at read time. A corrupt
        # excerpt is treated as unavailable instead of being shown as verified.
        with Session(engine) as db, db.begin():
            excerpt_row = db.query(ExternalEvidenceExcerptRow).filter_by(source_id=source_id).one()
            excerpt_row.excerpt_hash = "0" * 64
        corrupted = service.resolve_citation(actor, None, session_id, citation_id)
        assert corrupted.status == "unavailable"
        with Session(engine) as db, db.begin():
            excerpt_row = db.query(ExternalEvidenceExcerptRow).filter_by(source_id=source_id).one()
            excerpt_row.excerpt_hash = sha256(quote.encode("utf-8")).hexdigest()

        assert service.delete_external_source(actor, session_id, source_id)
        assert service.delete_external_source(actor, session_id, source_id)  # Idempotent source removal.
        unavailable = service.resolve_citation(actor, None, session_id, citation_id)
        assert unavailable.status == "unavailable"
        assert unavailable.external_sources == () and unavailable.citation is None
        with Session(engine) as db:
            tombstone = db.get_one(ExternalEvidenceRow, source_id)
            assert tombstone.deleted_at is not None
            assert all(getattr(tombstone, field) is None for field in (
                "provider", "requested_url", "final_url", "title", "content_fingerprint", "fetched_at",
            ))
            assert db.query(ExternalEvidenceExcerptRow).filter_by(source_id=source_id).count() == 0
            assert db.query(CitationExternalEvidenceRow).filter_by(external_source_id=source_id).count() == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_document_only_external_citation_persists_excerpt_without_fabricating_chat_citation(database):
    migrate(database, "head")
    engine = build_engine(database)
    owner_id, workspace_id, _context_id, session_id, turn_id, user_id, assistant_id = seed_session_turn(engine)
    source_id = uuid4()
    quote = "用于生成文档的精确网页原文。"
    body = "前文。" + quote + "后文。"
    candidate = ExternalEvidenceCandidate(
        source_id=source_id, provider="tavily", requested_url="https://example.org/technical",
        final_url="https://example.org/technical", title="技术来源",
        content_fingerprint=sha256(body.encode("utf-8")).hexdigest(), fetched_at=datetime.now(UTC),
        excerpts=(ExternalExcerptCandidate(
            quote=quote, start_cp=body.index(quote), end_cp=body.index(quote) + len(quote),
            excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
        ),),
    )
    try:
        with Session(engine) as db, db.begin():
            persisted = EvidencePersistenceService().persist_successful_turn(
                db, owner_id=owner_id, workspace_id=workspace_id, session_id=session_id,
                turn_id=turn_id, authorized_sources=(), message_ids=(user_id, assistant_id),
                candidates=(), citations=(), external_candidates=(candidate,),
                artifact_external_source_ids=(source_id,),
            )
            assert persisted.citations == ()
        with Session(engine) as db:
            source = db.get_one(ExternalEvidenceRow, source_id)
            excerpt = db.query(ExternalEvidenceExcerptRow).filter_by(source_id=source_id).one()
            assert source.final_url == "https://example.org/technical"
            assert excerpt.quote == quote
            assert db.query(CitationExternalEvidenceRow).filter_by(external_source_id=source_id).count() == 0
    finally:
        engine.dispose()


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_evidence_schema_and_same_turn_constraints(database):
    migrate(database, "head")
    engine = build_engine(database)
    try:
        names = set(inspect(engine).get_table_names())
        assert {"evidence_records", "evidence_spans", "citations", "citation_evidence",
                "external_evidence", "external_evidence_excerpts", "citation_external_evidence"}.issubset(names)
        owner_id, workspace_id, context_id, session_id, turn_id, user_message_id, assistant_message_id = seed_session_turn(engine)
        evidence_id, page_id, revision_id = uuid4(), uuid4(), uuid4()
        with Session(engine) as db, db.begin():
            evidence = EvidenceRecordRow(
                id=evidence_id, owner_id=owner_id, workspace_id=workspace_id,
                session_id=session_id, turn_id=turn_id, evidence_order=0, page_id=page_id, revision_id=revision_id,
                granularity="page", retention_basis="retained", locator_fingerprint="b" * 64,
            )
            db.add(evidence)
            db.flush()
            citation = CitationRow(
                id=uuid4(), session_id=session_id, turn_id=turn_id, message_id=assistant_message_id,
                message_order=0, anchor_key="cite-0",
            )
            db.add(citation)
            db.flush()
            db.add(CitationEvidenceRow(
                session_id=session_id, turn_id=turn_id, citation_id=citation.id,
                evidence_id=evidence_id, evidence_order=0,
            ))
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            duplicate = EvidenceRecordRow(
                id=uuid4(), owner_id=owner_id, workspace_id=workspace_id,
                session_id=session_id, turn_id=turn_id, evidence_order=1, page_id=page_id, revision_id=revision_id,
                granularity="page", retention_basis="retained", locator_fingerprint="b" * 64,
            )
            db.add(duplicate)
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            # The composite FK prevents a citation from binding a message in another Turn.
            db.add(CitationRow(
                id=uuid4(), session_id=session_id, turn_id=uuid4(), message_id=user_message_id,
                message_order=0, anchor_key="bad-turn",
            ))
    finally:
        engine.dispose()
