"""Revision-owned Citation source lifecycle; callers provide the existing UoW."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .document_citation_models import DocumentCitationSourceRow, DocumentRevisionCitationRow
from .document_citation_domain import (
    DocumentCitation, DocumentCitationResolution, DocumentCitationSource, DocumentCitationSourceView,
)
from .evidence_domain import EvidenceCandidate, EvidenceSpan, validate_candidate
from .evidence_models import ExternalEvidenceExcerptRow, ExternalEvidenceRow
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .page_search import directory_path


class DocumentCitationUnavailable(ValueError):
    """The source is not authorized, no longer available, or no longer exact."""


def citation_ids_in_blocks(blocks: list[dict[str, Any]]) -> set[UUID]:
    found: set[UUID] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("type") == "folioCitation":
                props = value.get("props")
                try:
                    found.add(UUID(props["documentCitationId"]))
                except (KeyError, TypeError, ValueError, AttributeError):
                    raise DocumentCitationUnavailable from None
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(blocks)
    return found


def _source_from_candidate(
    db: Session, *, owner_id: UUID, workspace_id: UUID, session_id: UUID, turn_id: UUID,
    source: DocumentCitationSource,
) -> DocumentCitationSourceRow:
    existing = db.get(DocumentCitationSourceRow, source.source_id)
    if source.source_kind == "internal":
        active = db.scalar(select(WorkspaceNodeRow.id).where(
            active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.id == source.page_id,
        ))
        exact = db.scalar(select(PageRevisionRow).where(
            PageRevisionRow.page_id == source.page_id,
            PageRevisionRow.revision_id == source.revision_id,
        ))
        if active is None or exact is None:
            raise DocumentCitationUnavailable
        try:
            checked = validate_candidate(EvidenceCandidate(
                page_id=source.page_id, revision_id=source.revision_id,
                granularity=source.granularity, retention_basis="cited", spans=source.spans,
            ), exact.blocks)
        except (TypeError, ValueError):
            raise DocumentCitationUnavailable from None
        values = {
            "source_kind": "internal", "page_id": source.page_id,
            "revision_id": source.revision_id, "granularity": source.granularity,
            "locator": {"spans": [item.model_dump(mode="json") for item in source.spans]},
            "external_source_id": None, "provider": None, "source_url": None,
            "title": None, "excerpt": None, "deleted_at": None,
        }
    else:
        external = db.scalar(select(ExternalEvidenceRow).where(
            ExternalEvidenceRow.id == source.source_id,
            ExternalEvidenceRow.owner_id == owner_id,
            ExternalEvidenceRow.workspace_id == workspace_id,
            ExternalEvidenceRow.session_id == session_id,
            ExternalEvidenceRow.turn_id == turn_id,
            ExternalEvidenceRow.deleted_at.is_(None),
        ).with_for_update())
        if (external is None or external.final_url != source.source_url or external.title != source.title
                or external.provider != source.provider):
            raise DocumentCitationUnavailable
        quote_exists = db.scalar(select(ExternalEvidenceExcerptRow.source_id).where(
            ExternalEvidenceExcerptRow.session_id == session_id,
            ExternalEvidenceExcerptRow.turn_id == turn_id,
            ExternalEvidenceExcerptRow.source_id == source.source_id,
            ExternalEvidenceExcerptRow.quote == source.excerpt,
        ))
        if quote_exists is None:
            raise DocumentCitationUnavailable
        values = {
            "source_kind": "external", "page_id": None, "revision_id": None,
            "granularity": None, "locator": None,
            "external_source_id": source.source_id, "provider": source.provider,
            "source_url": source.source_url, "title": source.title,
            "excerpt": source.excerpt, "deleted_at": None,
        }
    if existing is None:
        existing = DocumentCitationSourceRow(
            source_id=source.source_id, owner_id=owner_id, workspace_id=workspace_id,
            created_at=datetime.now(UTC), **values,
        )
        db.add(existing)
        db.flush()
    else:
        # 同一个外部页面可以支持多个不同结论和引文。页面身份仍按 URL 等
        # 稳定元数据复用；逐条精确引文保存在 revision-citation 关联上。
        compared_values = values
        if source.source_kind == "external":
            compared_values = {key: value for key, value in values.items() if key != "excerpt"}
        if (existing.owner_id != owner_id or existing.workspace_id != workspace_id
                or existing.deleted_at is not None
                or any(getattr(existing, key) != value for key, value in compared_values.items())):
            raise DocumentCitationUnavailable
    return existing


def persist_page_revision_citations(
    db: Session, *, owner_id: UUID, workspace_id: UUID, session_id: UUID, turn_id: UUID,
    page_id: UUID, revision: int, blocks: list[dict[str, Any]],
    citations: tuple[DocumentCitation, ...], inherited_citation_ids: set[UUID] | None = None,
) -> None:
    anchors = citation_ids_in_blocks(blocks)
    citations_by_id = {item.citation_id: item for item in citations}
    if anchors != set(citations_by_id) | (inherited_citation_ids or set()):
        raise DocumentCitationUnavailable
    for citation in citations:
        for order, source in enumerate(citation.sources):
            _source_from_candidate(
                db, owner_id=owner_id, workspace_id=workspace_id,
                session_id=session_id, turn_id=turn_id, source=source,
            )
            db.add(DocumentRevisionCitationRow(
                page_id=page_id, revision=revision, citation_id=citation.citation_id,
                source_id=source.source_id, source_order=order,
                excerpt=source.excerpt if source.source_kind == "external" else None,
            ))
    db.flush()


def validate_document_citation_sources(
    db: Session, *, owner_id: UUID, workspace_id: UUID, session_id: UUID,
    turn_id: UUID, citations: tuple[DocumentCitation, ...],
) -> None:
    """Recheck candidate citation sources in the caller's authorization UoW."""
    for citation in citations:
        for source in citation.sources:
            if source.source_kind == "internal":
                found = db.execute(select(WorkspaceNodeRow.id, PageRevisionRow).join(
                    PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
                ).where(
                    active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id == source.page_id,
                    PageRevisionRow.revision_id == source.revision_id,
                )).one_or_none()
                if found is None:
                    raise DocumentCitationUnavailable
                try:
                    validate_candidate(EvidenceCandidate(
                        page_id=source.page_id, revision_id=source.revision_id,
                        granularity=source.granularity, retention_basis="cited", spans=source.spans,
                    ), found[1].blocks)
                except (TypeError, ValueError):
                    raise DocumentCitationUnavailable from None
                continue
            external = db.scalar(select(ExternalEvidenceRow).where(
                ExternalEvidenceRow.id == source.source_id,
                ExternalEvidenceRow.owner_id == owner_id,
                ExternalEvidenceRow.workspace_id == workspace_id,
                ExternalEvidenceRow.session_id == session_id,
                ExternalEvidenceRow.turn_id == turn_id,
                ExternalEvidenceRow.deleted_at.is_(None),
                ExternalEvidenceRow.provider == source.provider,
                ExternalEvidenceRow.final_url == source.source_url,
                ExternalEvidenceRow.title == source.title,
            ).with_for_update())
            quote = db.scalar(select(ExternalEvidenceExcerptRow.source_id).where(
                ExternalEvidenceExcerptRow.session_id == session_id,
                ExternalEvidenceExcerptRow.turn_id == turn_id,
                ExternalEvidenceExcerptRow.source_id == source.source_id,
                ExternalEvidenceExcerptRow.quote == source.excerpt,
            ))
            if external is None or quote is None:
                raise DocumentCitationUnavailable


def copy_revision_citations(
    db: Session, *, page_id: UUID, from_revision: int, to_revision: int,
    blocks: list[dict[str, Any]], allowed_new_citation_ids: set[UUID] | None = None,
) -> None:
    anchors = citation_ids_in_blocks(blocks)
    if not anchors:
        return
    rows = db.scalars(select(DocumentRevisionCitationRow).where(
        DocumentRevisionCitationRow.page_id == page_id,
        DocumentRevisionCitationRow.revision == from_revision,
        DocumentRevisionCitationRow.citation_id.in_(anchors),
    ).order_by(DocumentRevisionCitationRow.citation_id, DocumentRevisionCitationRow.source_order)).all()
    copied_ids = {row.citation_id for row in rows}
    allowed_new = allowed_new_citation_ids or set()
    if copied_ids | allowed_new != anchors or copied_ids & allowed_new:
        # Never let an unknown or forged anchor become durable through an
        # ordinary editor save or a historical restore. Proposal accepts can
        # explicitly identify the anchors that they will attach atomically.
        raise DocumentCitationUnavailable
    for row in rows:
        db.add(DocumentRevisionCitationRow(
            page_id=page_id, revision=to_revision, citation_id=row.citation_id,
            source_id=row.source_id, source_order=row.source_order, excerpt=row.excerpt,
        ))
    db.flush()


def purge_external_source_content(db: Session, source_id: UUID) -> None:
    rows = db.scalars(select(DocumentCitationSourceRow).where(
        DocumentCitationSourceRow.external_source_id == source_id,
    ).with_for_update()).all()
    if not rows or all(row.deleted_at is not None for row in rows):
        return
    now = datetime.now(UTC)
    for row in rows:
        row.provider = None
        row.source_url = None
        row.title = None
        row.excerpt = None
        row.deleted_at = now
    # 来源删除要连同每个历史版本关联的逐条引文一起清除，避免旧 Citation
    # 借助 Revision 关联继续泄漏已撤销的网页片段。
    for citation in db.scalars(select(DocumentRevisionCitationRow).where(
        DocumentRevisionCitationRow.source_id.in_([row.source_id for row in rows]),
    ).with_for_update()).all():
        citation.excerpt = None
    db.flush()


def delete_external_document_citation_source(
    db: Session, *, owner_id: UUID, workspace_id: UUID, page_id: UUID,
    revision: int, citation_id: UUID, source_id: UUID,
) -> bool:
    """User initiated deletion through a saved document, even after its Session is gone."""
    destination = db.scalar(select(WorkspaceNodeRow.id).where(
        active_nodes(workspace_id), WorkspaceNodeRow.kind == "page", WorkspaceNodeRow.id == page_id,
    ))
    relation = db.scalar(select(DocumentRevisionCitationRow.source_id).where(
        DocumentRevisionCitationRow.page_id == page_id,
        DocumentRevisionCitationRow.revision == revision,
        DocumentRevisionCitationRow.citation_id == citation_id,
        DocumentRevisionCitationRow.source_id == source_id,
    ))
    source = db.scalar(select(DocumentCitationSourceRow).where(
        DocumentCitationSourceRow.source_id == source_id,
        DocumentCitationSourceRow.owner_id == owner_id,
        DocumentCitationSourceRow.workspace_id == workspace_id,
        DocumentCitationSourceRow.source_kind == "external",
    ).with_for_update())
    if destination is None or relation is None or source is None:
        return False
    external_rows = db.scalars(select(ExternalEvidenceRow).where(
        ExternalEvidenceRow.id == source_id,
        ExternalEvidenceRow.owner_id == owner_id,
        ExternalEvidenceRow.workspace_id == workspace_id,
    ).with_for_update()).all()
    for external in external_rows:
        db.execute(ExternalEvidenceExcerptRow.__table__.delete().where(
            ExternalEvidenceExcerptRow.session_id == external.session_id,
            ExternalEvidenceExcerptRow.source_id == source_id,
        ))
        external.provider = None
        external.requested_url = None
        external.final_url = None
        external.title = None
        external.content_fingerprint = None
        external.fetched_at = None
        external.deleted_at = external.deleted_at or datetime.now(UTC)
    purge_external_source_content(db, source_id)
    from .proposal_service import clear_proposal_copies_for_external_source
    clear_proposal_copies_for_external_source(db, workspace_id, source_id)
    db.flush()
    return True


def resolve_document_citation(
    db: Session, *, owner_id: UUID, workspace_id: UUID, page_id: UUID,
    revision: int, citation_id: UUID,
) -> DocumentCitationResolution:
    """Resolve immutable source metadata while rechecking live Knowledge access."""
    destination = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
        PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
    ).where(
        active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
        WorkspaceNodeRow.id == page_id, PageRevisionRow.revision == revision,
    )).one_or_none()
    if destination is None:
        return DocumentCitationResolution(status="unavailable", citation_id=citation_id)
    links = db.scalars(select(DocumentRevisionCitationRow).where(
        DocumentRevisionCitationRow.page_id == page_id,
        DocumentRevisionCitationRow.revision == revision,
        DocumentRevisionCitationRow.citation_id == citation_id,
    ).order_by(DocumentRevisionCitationRow.source_order)).all()
    if not links:
        return DocumentCitationResolution(status="unavailable", citation_id=citation_id)

    node_rows = db.scalars(select(WorkspaceNodeRow).where(active_nodes(workspace_id))).all()
    node_info = {item.id: (item.parent_id, item.title) for item in node_rows}
    views: list[DocumentCitationSourceView] = []
    for link in links:
        source = db.get(DocumentCitationSourceRow, link.source_id)
        if (source is None or source.owner_id != owner_id or source.workspace_id != workspace_id
                or source.source_kind not in {"internal", "external"}):
            views.append(DocumentCitationSourceView(
                source_id=link.source_id, source_kind="internal", status="unavailable",
            ))
            continue
        if source.source_kind == "external":
            if (source.deleted_at is not None or not source.source_url or not source.title or not link.excerpt
                    or source.external_source_id != source.source_id):
                views.append(DocumentCitationSourceView(
                    source_id=source.source_id, source_kind="external", status="unavailable",
                ))
            else:
                views.append(DocumentCitationSourceView(
                    source_id=source.source_id, source_kind="external", status="available",
                    title=source.title, source_url=source.source_url, excerpt=link.excerpt,
                ))
            continue
        found = db.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
            PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
        ).where(
            active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.id == source.page_id,
            PageRevisionRow.revision_id == source.revision_id,
        )).one_or_none()
        if found is None:
            # Stable IDs remain for the historical anchor, but no stale title,
            # path, excerpt, or body is returned after source deletion/trash.
            views.append(DocumentCitationSourceView(
                source_id=source.source_id, source_kind="internal", status="unavailable",
            ))
            continue
        page, snapshot = found
        try:
            raw_spans = (source.locator or {}).get("spans", [])
            spans = tuple(EvidenceSpan.model_validate(item) for item in raw_spans)
            checked = validate_candidate(EvidenceCandidate(
                page_id=page.id, revision_id=snapshot.revision_id,
                granularity=source.granularity, retention_basis="cited", spans=spans,
            ), snapshot.blocks)
        except (AttributeError, KeyError, TypeError, ValueError):
            views.append(DocumentCitationSourceView(
                source_id=source.source_id, source_kind="internal", status="unavailable",
            ))
            continue
        views.append(DocumentCitationSourceView(
            source_id=source.source_id, source_kind="internal", status="available",
            page_id=page.id, revision_id=snapshot.revision_id, revision_number=snapshot.revision,
            title=page.title, path=tuple(directory_path(page.id, node_info)),
            blocks=tuple(snapshot.blocks) if source.granularity == "page" else (), spans=checked,
        ))
    return DocumentCitationResolution(
        status="available" if any(item.status == "available" for item in views) else "unavailable",
        citation_id=citation_id, sources=tuple(views),
    )
