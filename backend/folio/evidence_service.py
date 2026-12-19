"""Evidence persistence and source resolution primitives; callers own the UoW."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import and_, inspect, select
from sqlalchemy.orm import Session

from .evidence_domain import (
    CitationCandidate, CitationResolution, EvidenceCandidate, EvidenceSpan, ExternalEvidenceCandidate,
    ExternalExcerptCandidate, PersistedCitationIdentity, ResolvedEvidenceView, ResolvedExternalSourceView,
    locator_fingerprint, validate_candidate,
)
from .evidence_models import (
    CitationEvidenceRow, CitationExternalEvidenceRow, CitationRow, EvidenceRecordRow,
    EvidenceSpanRow, ExternalEvidenceExcerptRow, ExternalEvidenceRow,
)
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .page_search import directory_path
from .session_models import SessionMessageRow


class EvidenceNotEligible(Exception):
    """Candidate lacks approved durable formal-source provenance."""


class EvidenceSourceUnavailable(Exception):
    """Exact formal source is missing, inactive, or outside the frozen source map."""


def _external_schema_available(db: Session) -> bool:
    """Allow pre-RSA-02 schemas to read old internal Citations during rolling upgrades."""
    return inspect(db.get_bind()).has_table("citation_external_evidence")


@dataclass(frozen=True)
class EvidencePersistResult:
    evidence_ids: tuple[UUID, ...]
    citations: tuple[PersistedCitationIdentity, ...]


class EvidencePersistenceService:
    """Validates and flushes durable Evidence without starting or committing a transaction."""

    def persist_successful_turn(
        self,
        db: Session,
        *,
        owner_id: UUID,
        workspace_id: UUID,
        session_id: UUID,
        turn_id: UUID,
        authorized_sources: tuple[tuple[UUID, UUID], ...],
        message_ids: tuple[UUID, UUID],
        candidates: tuple[EvidenceCandidate, ...],
        citations: tuple[CitationCandidate, ...],
        external_candidates: tuple[ExternalEvidenceCandidate, ...] = (),
        artifact_external_source_ids: tuple[UUID, ...] = (),
    ) -> EvidencePersistResult:
        cited_indexes = {index for citation in citations for index in citation.evidence_indexes}
        if any(index >= len(candidates) for index in cited_indexes):
            raise EvidenceNotEligible
        cited_external = {index for citation in citations for index in citation.external_indexes}
        if any(index >= len(external_candidates) for index in cited_external):
            raise EvidenceNotEligible
        if any(candidate.retention_basis == "cited" and index not in cited_indexes
               for index, candidate in enumerate(candidates)):
            raise EvidenceNotEligible
        turn_cited_external_ids = {external_candidates[index].source_id for index in cited_external}
        artifact_external_ids = set(artifact_external_source_ids)
        if ({item.source_id for item in external_candidates}
                != turn_cited_external_ids | artifact_external_ids):
            # Generated Page/Proposal anchors are a separate durable citation surface;
            # do not invent a chat Citation just to persist their verified excerpts.
            raise EvidenceNotEligible
        authorized = set(authorized_sources)
        rows_by_fingerprint: dict[tuple[UUID, UUID, str, str], EvidenceRecordRow] = {}
        candidate_rows: list[EvidenceRecordRow] = []

        next_order = 0
        for index, candidate in enumerate(candidates):
            if (candidate.page_id, candidate.revision_id) not in authorized:
                raise EvidenceNotEligible
            source = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
            ).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id == candidate.page_id,
                PageRevisionRow.revision_id == candidate.revision_id,
            )).one_or_none()
            if source is None:
                raise EvidenceSourceUnavailable
            _page, revision = source
            try:
                validate_candidate(candidate, revision.blocks)
            except (ValueError, TypeError):
                raise EvidenceNotEligible from None

            fingerprint = locator_fingerprint(candidate.granularity, candidate.spans)
            dedup_key = (candidate.page_id, candidate.revision_id, candidate.granularity, fingerprint)
            row = rows_by_fingerprint.get(dedup_key)
            if row is None:
                row = db.scalar(select(EvidenceRecordRow).where(
                    EvidenceRecordRow.session_id == session_id,
                    EvidenceRecordRow.turn_id == turn_id,
                    EvidenceRecordRow.page_id == candidate.page_id,
                    EvidenceRecordRow.revision_id == candidate.revision_id,
                    EvidenceRecordRow.granularity == candidate.granularity,
                    EvidenceRecordRow.locator_fingerprint == fingerprint,
                ))
            if row is None:
                row = EvidenceRecordRow(
                    id=uuid4(), owner_id=owner_id, workspace_id=workspace_id,
                    session_id=session_id, turn_id=turn_id, evidence_order=next_order,
                    page_id=candidate.page_id,
                    revision_id=candidate.revision_id, granularity=candidate.granularity,
                    retention_basis="cited" if index in cited_indexes else candidate.retention_basis,
                    locator_fingerprint=fingerprint,
                )
                db.add(row)
                db.flush()
                rows_by_fingerprint[dedup_key] = row
                next_order += 1
                for ordinal, span in enumerate(candidate.spans):
                    db.add(EvidenceSpanRow(
                        session_id=session_id, turn_id=turn_id, evidence_id=row.id, ordinal=ordinal,
                        block_id=span.block_id, block_path=list(span.block_path), text_path=list(span.text_path),
                        start_cp=span.start_cp, end_cp=span.end_cp, fragment_hash=span.fragment_hash,
                    ))
            elif index in cited_indexes and row.retention_basis != "cited":
                row.retention_basis = "cited"
            candidate_rows.append(row)

        db.flush()

        external_rows: list[ExternalEvidenceRow] = []
        for source_order, candidate in enumerate(external_candidates):
            if candidate.source_id in {row.id for row in external_rows}:
                raise EvidenceNotEligible
            source = ExternalEvidenceRow(
                id=candidate.source_id, owner_id=owner_id, workspace_id=workspace_id,
                session_id=session_id, turn_id=turn_id, source_order=source_order,
                provider=candidate.provider, requested_url=candidate.requested_url,
                final_url=candidate.final_url, title=candidate.title,
                content_fingerprint=candidate.content_fingerprint, fetched_at=candidate.fetched_at,
            )
            db.add(source)
            db.flush()
            external_rows.append(source)
            for excerpt_order, excerpt in enumerate(candidate.excerpts):
                db.add(ExternalEvidenceExcerptRow(
                    source_id=source.id, excerpt_order=excerpt_order,
                    session_id=session_id, turn_id=turn_id, quote=excerpt.quote,
                    start_cp=excerpt.start_cp, end_cp=excerpt.end_cp, excerpt_hash=excerpt.excerpt_hash,
                ))
        db.flush()
        per_message_order = [0, 0]
        persisted_citations: list[PersistedCitationIdentity] = []
        for item in citations:
            message_id = message_ids[item.message_index]
            message = db.get(SessionMessageRow, message_id)
            if (message is None or message.content is None
                    or item.message_offset > len(message.content)):
                raise EvidenceNotEligible
            citation_id = uuid4()
            order = per_message_order[item.message_index]
            per_message_order[item.message_index] += 1
            citation = CitationRow(
                id=citation_id, session_id=session_id, turn_id=turn_id,
                message_id=message_id, message_order=order, anchor_key=item.anchor_key,
                message_offset=item.message_offset,
            )
            db.add(citation)
            db.flush()
            evidence_ids: list[UUID] = []
            linked_rows = tuple(dict.fromkeys(candidate_rows[index].id for index in item.evidence_indexes))
            for evidence_order, evidence_id in enumerate(linked_rows):
                evidence_ids.append(evidence_id)
                db.add(CitationEvidenceRow(
                    session_id=session_id, turn_id=turn_id, citation_id=citation_id,
                    evidence_id=evidence_id, evidence_order=evidence_order,
                ))
            external_ids = tuple(dict.fromkeys(external_candidates[index].source_id
                                               for index in item.external_indexes))
            for source_order, external_source_id in enumerate(external_ids):
                db.add(CitationExternalEvidenceRow(
                    session_id=session_id, turn_id=turn_id, citation_id=citation_id,
                    external_source_id=external_source_id, source_order=source_order,
                ))
            persisted_citations.append(PersistedCitationIdentity(
                citation_id=citation_id, message_id=message_id, anchor_key=item.anchor_key,
                message_offset=item.message_offset,
                evidence_ids=tuple(evidence_ids),
                external_source_ids=external_ids,
            ))
        db.flush()
        return EvidencePersistResult(
            evidence_ids=tuple(dict.fromkeys(row.id for row in candidate_rows)),
            citations=tuple(persisted_citations),
        )


def citations_for_turn(db: Session, session_id: UUID, turn_id: UUID) -> tuple[PersistedCitationIdentity, ...]:
    external_schema = _external_schema_available(db)
    rows = db.scalars(select(CitationRow).where(
        CitationRow.session_id == session_id, CitationRow.turn_id == turn_id,
    ).order_by(CitationRow.message_id, CitationRow.message_order, CitationRow.id)).all()
    return tuple(PersistedCitationIdentity(
        citation_id=row.id, message_id=row.message_id, anchor_key=row.anchor_key,
        message_offset=row.message_offset,
        evidence_ids=tuple(db.scalars(select(CitationEvidenceRow.evidence_id).where(
            CitationEvidenceRow.session_id == session_id, CitationEvidenceRow.turn_id == turn_id,
            CitationEvidenceRow.citation_id == row.id,
        ).order_by(CitationEvidenceRow.evidence_order)).all()),
        external_source_ids=tuple(db.scalars(select(CitationExternalEvidenceRow.external_source_id).where(
            CitationExternalEvidenceRow.session_id == session_id,
            CitationExternalEvidenceRow.turn_id == turn_id,
            CitationExternalEvidenceRow.citation_id == row.id,
        ).order_by(CitationExternalEvidenceRow.source_order)).all()) if external_schema else (),
    ) for row in rows)


def citations_for_message(db: Session, message_id: UUID) -> tuple[PersistedCitationIdentity, ...]:
    external_schema = _external_schema_available(db)
    rows = db.scalars(select(CitationRow).where(
        CitationRow.message_id == message_id,
    ).order_by(CitationRow.message_order, CitationRow.id)).all()
    return tuple(PersistedCitationIdentity(
        citation_id=row.id, message_id=row.message_id, anchor_key=row.anchor_key,
        message_offset=row.message_offset,
        evidence_ids=tuple(db.scalars(select(CitationEvidenceRow.evidence_id).where(
            CitationEvidenceRow.citation_id == row.id,
        ).order_by(CitationEvidenceRow.evidence_order)).all()),
        external_source_ids=tuple(db.scalars(select(CitationExternalEvidenceRow.external_source_id).where(
            CitationExternalEvidenceRow.citation_id == row.id,
        ).order_by(CitationExternalEvidenceRow.source_order)).all()) if external_schema else (),
    ) for row in rows)


def evidence_ids_for_turn(db: Session, session_id: UUID, turn_id: UUID) -> tuple[UUID, ...]:
    return tuple(db.scalars(select(EvidenceRecordRow.id).where(
        EvidenceRecordRow.session_id == session_id, EvidenceRecordRow.turn_id == turn_id,
    ).order_by(EvidenceRecordRow.evidence_order)).all())


def resolve_citation_in_uow(
    db: Session, *, workspace_id: UUID, session_id: UUID, citation_id: UUID,
) -> CitationResolution:
    """Resolve every source from the caller's already-authorized consistent read UoW."""
    citation = db.scalar(select(CitationRow).where(
        CitationRow.session_id == session_id, CitationRow.id == citation_id,
    ))
    if citation is None:
        return CitationResolution(status="unavailable")
    evidence_ids = tuple(db.scalars(select(CitationEvidenceRow.evidence_id).where(
        CitationEvidenceRow.session_id == session_id,
        CitationEvidenceRow.turn_id == citation.turn_id,
        CitationEvidenceRow.citation_id == citation_id,
    ).order_by(CitationEvidenceRow.evidence_order)).all())
    external_ids = tuple(db.scalars(select(CitationExternalEvidenceRow.external_source_id).where(
        CitationExternalEvidenceRow.session_id == session_id,
        CitationExternalEvidenceRow.turn_id == citation.turn_id,
        CitationExternalEvidenceRow.citation_id == citation_id,
    ).order_by(CitationExternalEvidenceRow.source_order)).all()) if _external_schema_available(db) else ()
    if not evidence_ids and not external_ids:
        return CitationResolution(status="unavailable")
    evidence_rows = db.scalars(select(EvidenceRecordRow).where(
        EvidenceRecordRow.session_id == session_id,
        EvidenceRecordRow.turn_id == citation.turn_id,
        EvidenceRecordRow.id.in_(evidence_ids),
    )).all() if evidence_ids else []
    if len(evidence_rows) != len(evidence_ids) or any(row.workspace_id != workspace_id for row in evidence_rows):
        return CitationResolution(status="unavailable")

    external_rows = db.scalars(select(ExternalEvidenceRow).where(
        ExternalEvidenceRow.session_id == session_id,
        ExternalEvidenceRow.turn_id == citation.turn_id,
        ExternalEvidenceRow.id.in_(external_ids),
    )).all() if external_ids else []
    if (len(external_rows) != len(external_ids)
            or any(row.workspace_id != workspace_id or row.deleted_at is not None for row in external_rows)):
        return CitationResolution(status="unavailable")

    available: list[ResolvedEvidenceView] = []
    for row in evidence_rows:
        source = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
            PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
        ).where(
            active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.id == row.page_id,
            PageRevisionRow.revision_id == row.revision_id,
        )).one_or_none()
        if source is None:
            return CitationResolution(status="unavailable")
        page, revision = source
        spans = db.scalars(select(EvidenceSpanRow).where(
            EvidenceSpanRow.session_id == session_id,
            EvidenceSpanRow.turn_id == row.turn_id,
            EvidenceSpanRow.evidence_id == row.id,
        ).order_by(EvidenceSpanRow.ordinal)).all()
        candidate_spans = tuple(EvidenceSpan(
            block_id=item.block_id, block_path=tuple(item.block_path), text_path=tuple(item.text_path),
            start_cp=item.start_cp, end_cp=item.end_cp, fragment_hash=item.fragment_hash,
        ) for item in spans)
        try:
            checked = validate_candidate(EvidenceCandidate(
                page_id=row.page_id, revision_id=row.revision_id, granularity=row.granularity,
                retention_basis=row.retention_basis, spans=candidate_spans,
            ), revision.blocks)
        except (ValueError, TypeError):
            return CitationResolution(status="unavailable")
        active_nodes_rows = db.scalars(select(WorkspaceNodeRow).where(
            active_nodes(workspace_id),
        )).all()
        node_info = {item.id: (item.parent_id, item.title) for item in active_nodes_rows}
        available.append(ResolvedEvidenceView(
            id=row.id, page_id=row.page_id, revision_id=row.revision_id,
            revision_number=revision.revision, granularity=row.granularity,
            title=page.title, path=tuple(directory_path(page.id, node_info)),
            blocks=tuple(revision.blocks) if row.granularity == "page" else (), spans=checked,
        ))
    external_views: list[ResolvedExternalSourceView] = []
    for row in external_rows:
        # Treat incomplete or tampered durable metadata as unavailable. A Citation
        # must never turn corrupt rows into a trusted external source.
        if any(value is None for value in (
            row.provider, row.final_url, row.title, row.fetched_at, row.content_fingerprint,
        )):
            return CitationResolution(status="unavailable")
        excerpts = db.scalars(select(ExternalEvidenceExcerptRow).where(
            ExternalEvidenceExcerptRow.session_id == session_id,
            ExternalEvidenceExcerptRow.turn_id == citation.turn_id,
            ExternalEvidenceExcerptRow.source_id == row.id,
        ).order_by(ExternalEvidenceExcerptRow.excerpt_order)).all()
        if not excerpts:
            return CitationResolution(status="unavailable")
        try:
            checked_excerpts = tuple(ExternalExcerptCandidate(
                quote=item.quote, start_cp=item.start_cp, end_cp=item.end_cp,
                excerpt_hash=item.excerpt_hash,
            ) for item in excerpts)
        except (ValueError, TypeError):
            return CitationResolution(status="unavailable")
        external_views.append(ResolvedExternalSourceView(
            id=row.id, provider=row.provider, url=row.final_url, title=row.title,
            fetched_at=row.fetched_at,
            excerpts=checked_excerpts,
        ))
    return CitationResolution(
        status="available",
        citation=PersistedCitationIdentity(
            citation_id=citation.id, message_id=citation.message_id, anchor_key=citation.anchor_key,
            message_offset=citation.message_offset,
            evidence_ids=evidence_ids,
            external_source_ids=external_ids,
        ),
        evidence=tuple(available),
        external_sources=tuple(external_views),
    )


def delete_external_source_in_uow(
    db: Session, *, owner_id: UUID, workspace_id: UUID, session_id: UUID, source_id: UUID,
) -> bool:
    """Purge source contents while retaining only scoped, non-content identity."""
    if not _external_schema_available(db):
        return False
    row = db.scalar(select(ExternalEvidenceRow).where(
        ExternalEvidenceRow.owner_id == owner_id,
        ExternalEvidenceRow.workspace_id == workspace_id,
        ExternalEvidenceRow.session_id == session_id,
        ExternalEvidenceRow.id == source_id,
    ).with_for_update())
    if row is None:
        return False
    if row.deleted_at is not None:
        return True
    db.execute(ExternalEvidenceExcerptRow.__table__.delete().where(
        ExternalEvidenceExcerptRow.session_id == session_id,
        ExternalEvidenceExcerptRow.source_id == source_id,
    ))
    row.provider = None
    row.requested_url = None
    row.final_url = None
    row.title = None
    row.content_fingerprint = None
    row.fetched_at = None
    row.deleted_at = datetime.now(UTC)
    from .document_citation_service import purge_external_source_content
    purge_external_source_content(db, source_id)
    from .proposal_service import clear_proposal_copies_for_external_source
    clear_proposal_copies_for_external_source(db, workspace_id, source_id)
    db.flush()
    return True
