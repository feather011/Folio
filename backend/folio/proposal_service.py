"""Proposal persistence and user-authorized review operations."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .agent_runtime.contracts import ActorIdentity
from .document_citation_domain import DocumentCitation
from .document_citation_service import (
    DocumentCitationUnavailable, citation_ids_in_blocks, persist_page_revision_citations,
    validate_document_citation_sources,
)
from .document_citation_models import DocumentRevisionCitationRow
from .evidence_models import EvidenceRecordRow
from .knowledge import Base
from .knowledge_tree import (
    KnowledgeTreeService, PageEdit, PageRevisionRow, WorkspaceNodeRow, active_nodes,
)
from .page_links import MalformedPageLink, page_link_counts
from .proposal_domain import ProposalCandidate, ProposalConflict, ProposalReview, ProposalSummary, ProposalUnavailable
from .proposal_models import ProposalEvidenceRow, ProposalRow, ProposalSourceRow
from .session_models import SessionRow, SessionTurnRow
from .workspaces import select_owned_workspace


class ProposalPersistenceService:
    """Flushes proposals in the caller's successful-Turn UoW; never commits."""

    def persist_successful_turn(
        self, db: Session, *, owner_id: UUID, workspace_id: UUID,
        session_id: UUID, turn_id: UUID, authorized_sources: tuple[tuple[UUID, UUID], ...],
        candidates: tuple[ProposalCandidate, ...], evidence_ids: tuple[UUID, ...],
    ) -> tuple[UUID, ...]:
        authorized = set(authorized_sources)
        evidence_set = set(evidence_ids)
        result: list[UUID] = []
        for proposal_order, candidate in enumerate(candidates):
            descriptor = candidate.durable_descriptor()
            dependencies = {(candidate.target_page_id, candidate.base_revision_id)}
            dependencies.update((item.page_id, item.revision_id) for item in candidate.required_sources)
            dependencies.update(
                (source.page_id, source.revision_id)
                for citation in candidate.document_citations for source in citation.sources
                if source.source_kind == "internal" and source.page_id is not None and source.revision_id is not None
            )
            if not dependencies <= authorized:
                raise ProposalUnavailable
            if not set(candidate.evidence_ids) <= evidence_set:
                raise ProposalUnavailable
            for page_id, revision_id in dependencies:
                source = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                    PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
                ).where(
                    active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id == page_id, PageRevisionRow.revision_id == revision_id,
                )).one_or_none()
                if source is None:
                    raise ProposalUnavailable
            base = db.scalar(select(PageRevisionRow).where(
                PageRevisionRow.page_id == candidate.target_page_id,
                PageRevisionRow.revision_id == candidate.base_revision_id,
            ))
            if base is None:
                raise ProposalUnavailable
            new_anchors = citation_ids_in_blocks(candidate.normalized_blocks()) - citation_ids_in_blocks(base.blocks)
            if new_anchors != {item.citation_id for item in candidate.document_citations}:
                raise ProposalUnavailable
            try:
                validate_document_citation_sources(
                    db, owner_id=owner_id, workspace_id=workspace_id,
                    session_id=session_id, turn_id=turn_id,
                    citations=candidate.document_citations,
                )
            except DocumentCitationUnavailable:
                raise ProposalUnavailable from None
            packed = candidate.normalized_blocks()
            row = ProposalRow(
                id=uuid4(), owner_id=owner_id, workspace_id=workspace_id,
                session_id=session_id, turn_id=turn_id, proposal_order=proposal_order,
                target_page_id=candidate.target_page_id, base_revision_id=candidate.base_revision_id,
                candidate_blocks=packed,
                candidate_document_citations=[item.model_dump(mode="json")
                                              for item in candidate.document_citations] or None,
                rationale=candidate.rationale,
                content_digest=candidate.content_digest, status="pending", status_version=1,
                accepted_revision_id=None, content_cleared_at=None,
            )
            db.add(row)
            db.flush()
            result.append(row.id)
            for page_id, revision_id in sorted(dependencies, key=lambda pair: (str(pair[0]), str(pair[1]))):
                db.add(ProposalSourceRow(
                    session_id=session_id, turn_id=turn_id, proposal_id=row.id,
                    workspace_id=workspace_id, page_id=page_id, revision_id=revision_id,
                    source_role="target" if page_id == candidate.target_page_id else "supporting",
                ))
            for evidence_id in sorted(set(candidate.evidence_ids), key=str):
                db.add(ProposalEvidenceRow(
                    session_id=session_id, turn_id=turn_id, proposal_id=row.id, evidence_id=evidence_id,
                ))
            db.flush()
        return tuple(result)


class ProposalApplicationService:
    """Owner-scoped review, rejection, and atomic whole-document acceptance."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def _open(self, actor: ActorIdentity, context_id: UUID, session_id: UUID):
        from .session_service import SessionApplicationService
        return SessionApplicationService(self.engine)._uow(
            actor.owner_id, actor.workspace_id, context_id, session_id=session_id,
            write=True,
        )

    @staticmethod
    def _summary(row: ProposalRow) -> ProposalSummary:
        return ProposalSummary(
            id=row.id, session_id=row.session_id, turn_id=row.turn_id,
            target_page_id=row.target_page_id, base_revision_id=row.base_revision_id,
            status=row.status, status_version=row.status_version,
            content_cleared_at=row.content_cleared_at.isoformat() if row.content_cleared_at else None,
            accepted_revision_id=row.accepted_revision_id,
        )

    def list_for_session(self, actor: ActorIdentity, context_id: UUID, session_id: UUID) -> tuple[ProposalSummary, ...]:
        with self._open(actor, context_id, session_id) as db:
            rows = db.scalars(select(ProposalRow).where(
                ProposalRow.session_id == session_id, ProposalRow.owner_id == actor.owner_id,
                ProposalRow.workspace_id == actor.workspace_id,
            ).order_by(ProposalRow.created_at.desc(), ProposalRow.proposal_order.desc()))
            return tuple(self._summary(row) for row in rows)

    @staticmethod
    def _require_sources(db: Session, row: ProposalRow):
        sources = db.scalars(select(ProposalSourceRow).where(
            ProposalSourceRow.session_id == row.session_id,
            ProposalSourceRow.turn_id == row.turn_id,
            ProposalSourceRow.proposal_id == row.id,
        )).all()
        if not sources:
            raise ProposalUnavailable
        pages: dict[UUID, tuple[UUID, str]] = {}
        for source in sources:
            found = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
            ).where(
                active_nodes(row.workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id == source.page_id,
                PageRevisionRow.revision_id == source.revision_id,
            )).one_or_none()
            if found is None:
                raise ProposalUnavailable
            page, revision = found
            if source.source_role == "target":
                pages[source.page_id] = (revision.revision_id, page.title)
        if pages.get(row.target_page_id, (None,))[0] is None:
            raise ProposalUnavailable
        return pages

    @staticmethod
    def _candidate_citations(row: ProposalRow) -> tuple[DocumentCitation, ...]:
        return tuple(DocumentCitation.model_validate(item)
                     for item in (row.candidate_document_citations or ()))

    @staticmethod
    def _validate_candidate_citations(db: Session, row: ProposalRow,
                                      citations: tuple[DocumentCitation, ...]) -> set[UUID]:
        if row.candidate_blocks is None:
            raise ProposalUnavailable
        base = db.scalar(select(PageRevisionRow).where(
            PageRevisionRow.page_id == row.target_page_id,
            PageRevisionRow.revision_id == row.base_revision_id,
        ))
        if base is None:
            raise ProposalUnavailable
        new_anchors = citation_ids_in_blocks(row.candidate_blocks) - citation_ids_in_blocks(base.blocks)
        citation_ids = {item.citation_id for item in citations}
        if new_anchors != citation_ids:
            raise ProposalUnavailable
        dependencies = {
            (source.page_id, source.revision_id)
            for citation in citations for source in citation.sources
            if source.source_kind == "internal"
        }
        stored_sources = db.execute(select(ProposalSourceRow.page_id, ProposalSourceRow.revision_id).where(
            ProposalSourceRow.session_id == row.session_id,
            ProposalSourceRow.turn_id == row.turn_id,
            ProposalSourceRow.proposal_id == row.id,
        )).all()
        if not dependencies <= set(stored_sources):
            raise ProposalUnavailable
        try:
            validate_document_citation_sources(
                db, owner_id=row.owner_id, workspace_id=row.workspace_id,
                session_id=row.session_id, turn_id=row.turn_id, citations=citations,
            )
        except (DocumentCitationUnavailable, ValueError, TypeError):
            raise ProposalUnavailable from None
        return citation_ids

    def read(self, actor: ActorIdentity, context_id: UUID, session_id: UUID, proposal_id: UUID) -> ProposalReview:
        with self._open(actor, context_id, session_id) as db:
            row = db.scalar(select(ProposalRow).where(
                ProposalRow.id == proposal_id,
                ProposalRow.session_id == session_id,
                ProposalRow.owner_id == actor.owner_id,
                ProposalRow.workspace_id == actor.workspace_id,
            ))
            if row is None:
                raise ProposalUnavailable
            self._require_sources(db, row)
            if row.content_cleared_at is not None or row.candidate_blocks is None:
                raise ProposalUnavailable
            citations = self._candidate_citations(row)
            self._validate_candidate_citations(db, row, citations)
            base = db.scalar(select(PageRevisionRow).where(
                PageRevisionRow.page_id == row.target_page_id,
                PageRevisionRow.revision_id == row.base_revision_id,
            ))
            if base is None:
                raise ProposalUnavailable
            current_revision_id = db.scalar(select(PageRevisionRow.revision_id).join(
                WorkspaceNodeRow, WorkspaceNodeRow.id == PageRevisionRow.page_id,
            ).where(
                active_nodes(row.workspace_id), WorkspaceNodeRow.id == row.target_page_id,
                PageRevisionRow.revision == WorkspaceNodeRow.current_revision,
            ))
            return ProposalReview(
                proposal=self._summary(row), base_is_current=current_revision_id == row.base_revision_id,
                base_blocks=tuple(base.blocks),
                base_revision_number=base.revision,
                candidate_blocks=tuple(row.candidate_blocks), rationale=row.rationale,
                candidate_document_citations=citations,
            )

    def reject(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
               proposal_id: UUID, *, expected_status_version: int) -> ProposalSummary:
        with self._open(actor, context_id, session_id) as db:
            row = db.scalar(select(ProposalRow).where(
                ProposalRow.id == proposal_id, ProposalRow.session_id == session_id,
                ProposalRow.owner_id == actor.owner_id, ProposalRow.workspace_id == actor.workspace_id,
            ).with_for_update())
            if row is None:
                raise ProposalUnavailable
            if row.status == "rejected":
                return self._summary(row)
            if row.status != "pending" or row.status_version != expected_status_version:
                raise ProposalConflict
            row.status, row.status_version, row.reviewed_at = "rejected", row.status_version + 1, datetime.now(UTC)
            row.candidate_blocks, row.candidate_document_citations, row.rationale = None, None, None
            row.content_digest = None
            row.content_cleared_at = row.reviewed_at
            db.flush()
            return self._summary(row)

    def accept(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
               proposal_id: UUID, *, expected_status_version: int) -> ProposalSummary:
        with self._open(actor, context_id, session_id) as db:
            row = db.scalar(select(ProposalRow).where(
                ProposalRow.id == proposal_id, ProposalRow.session_id == session_id,
                ProposalRow.owner_id == actor.owner_id, ProposalRow.workspace_id == actor.workspace_id,
            ).with_for_update())
            if row is None:
                raise ProposalUnavailable
            if row.status == "accepted":
                return self._summary(row)
            if row.status != "pending" or row.status_version != expected_status_version:
                raise ProposalConflict
            self._require_sources(db, row)
            if row.content_cleared_at is not None or row.candidate_blocks is None:
                raise ProposalUnavailable
            citations = self._candidate_citations(row)
            new_citation_ids = self._validate_candidate_citations(db, row, citations)
            page = db.scalar(select(WorkspaceNodeRow).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.id == row.target_page_id,
                WorkspaceNodeRow.kind == "page",
            ).with_for_update())
            base = db.scalar(select(PageRevisionRow).where(
                PageRevisionRow.page_id == row.target_page_id,
                PageRevisionRow.revision_id == row.base_revision_id,
            ))
            if page is None or base is None:
                raise ProposalUnavailable
            if page.current_revision <= 0 or db.scalar(select(PageRevisionRow.revision_id).where(
                PageRevisionRow.page_id == page.id, PageRevisionRow.revision == page.current_revision,
            )) != row.base_revision_id:
                raise ProposalConflict
            blocks = row.candidate_blocks
            try:
                candidate_edit = PageEdit.model_validate({"version": page.current_revision, "blocks": blocks})
                links = set(page_link_counts(candidate_edit.model_dump(mode="json", exclude_unset=True)["blocks"]))
            except (ValueError, TypeError, MalformedPageLink):
                raise ProposalUnavailable from None
            active = set(db.scalars(select(WorkspaceNodeRow.id).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(links),
            )))
            current_links = set(page_link_counts(base.blocks))
            if links - current_links != active - current_links:
                raise ProposalUnavailable
            appended = KnowledgeTreeService(self.engine)._append_page_revision(
                db, actor.workspace_id, page.id, page.current_revision, candidate_edit.model_dump(
                    mode="json", exclude_unset=True)["blocks"], links,
                new_citation_ids=new_citation_ids,
            )
            if citations:
                try:
                    persist_page_revision_citations(
                        db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                        session_id=row.session_id, turn_id=row.turn_id, page_id=page.id,
                        revision=appended.version, blocks=blocks, citations=citations,
                        inherited_citation_ids=(citation_ids_in_blocks(blocks)
                                                & citation_ids_in_blocks(base.blocks)),
                    )
                except DocumentCitationUnavailable:
                    raise ProposalUnavailable from None
            accepted_revision = db.scalar(select(PageRevisionRow.revision_id).where(
                PageRevisionRow.page_id == page.id, PageRevisionRow.revision == appended.version,
            ))
            row.status, row.status_version = "accepted", row.status_version + 1
            row.accepted_revision_id, row.reviewed_at = accepted_revision, datetime.now(UTC)
            row.candidate_blocks, row.candidate_document_citations, row.rationale = None, None, None
            row.content_digest = None
            row.content_cleared_at = row.reviewed_at
            db.flush()
            return self._summary(row)


def clear_proposal_copies_for_pages(db: Session, workspace_id: UUID, page_ids: set[UUID]) -> int:
    """Clear sensitive copies for target or formal dependency within Knowledge delete UoW."""
    if not page_ids:
        return 0
    affected = select(ProposalSourceRow.proposal_id).where(
        ProposalSourceRow.workspace_id == workspace_id, ProposalSourceRow.page_id.in_(page_ids),
    )
    rows = db.scalars(select(ProposalRow).where(
        ProposalRow.workspace_id == workspace_id,
        ProposalRow.id.in_(affected),
        ProposalRow.candidate_blocks.is_not(None),
    ).with_for_update()).all()
    now = datetime.now(UTC)
    for row in rows:
        row.candidate_blocks = None
        row.candidate_document_citations = None
        row.rationale = None
        row.content_digest = None
        row.content_cleared_at = now
    db.flush()
    return len(rows)


def clear_proposal_copies_for_external_source(db: Session, workspace_id: UUID, source_id: UUID) -> int:
    """Purge pending candidate bodies that copied a source being deleted."""
    rows = db.scalars(select(ProposalRow).where(
        ProposalRow.workspace_id == workspace_id,
        ProposalRow.candidate_blocks.is_not(None),
    ).with_for_update()).all()
    affected = 0
    now = datetime.now(UTC)
    for row in rows:
        references = row.candidate_document_citations or ()
        if not any(str(source.get("source_id")) == str(source_id)
                   for citation in references for source in citation.get("sources", ())):
            continue
        row.candidate_blocks = None
        row.candidate_document_citations = None
        row.rationale = None
        row.content_digest = None
        row.content_cleared_at = now
        affected += 1
    db.flush()
    return affected
