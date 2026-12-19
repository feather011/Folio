"""Run-bound draft staging and explicit, idempotent Knowledge creation."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent_runtime.contracts import ActorIdentity
from .editing_draft_domain import (
    DraftDocumentCitation, EditingDraftSource, EditingPageDraftCandidate, EditingPageDraftCreateResult,
    EditingPageDraftSummary, EditingPageDraftView, source_fingerprint,
)
from .editing_draft_models import EditingPageDraftRow
from .evidence_models import ExternalEvidenceRow
from .knowledge_tree import KnowledgeItemNotFound, KnowledgeTreeService, PageRevisionRow, WorkspaceNodeRow, active_nodes
from .session_service import SessionApplicationService

_RETENTION = timedelta(days=7)


class EditingDraftUnavailable(Exception):
    """The draft, its Session, or a required source is unavailable."""


class EditingDraftConflict(Exception):
    """The draft changed, expired, or a create request was replayed differently."""


class EditingPageDraftApplicationService:
    def __init__(self, engine):
        self.engine = engine
        self.sessions = SessionApplicationService(engine)
        self.knowledge = KnowledgeTreeService(engine)

    def _open(self, actor: ActorIdentity, session_id: UUID):
        return self.sessions._uow(actor.owner_id, actor.workspace_id, None,
                                  session_id=session_id, write=True)

    @staticmethod
    def _summary(row: EditingPageDraftRow) -> EditingPageDraftSummary:
        return EditingPageDraftSummary(
            id=row.id, run_id=row.run_id, status=row.status, title=row.title,
            expires_at=row.expires_at.isoformat(), created_page_id=row.created_page_id,
        )

    @staticmethod
    def _clear(row: EditingPageDraftRow, status: str, now: datetime) -> None:
        row.status = status
        row.title = None
        row.blocks = None
        row.source_refs = None
        row.content_cleared_at = now

    @staticmethod
    def _now(db: Session) -> datetime:
        from sqlalchemy import func
        if db.get_bind().dialect.name == "postgresql":
            return db.scalar(select(func.clock_timestamp()))
        value = db.scalar(select(func.strftime("%Y-%m-%d %H:%M:%f", "now")))
        return datetime.fromisoformat(value).replace(tzinfo=UTC)

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        # SQLite stores DateTime without an offset; treat that database value as UTC
        # before comparing it with the UTC database clock used by this service.
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    @staticmethod
    def _sources_available(db: Session, actor: ActorIdentity, row: EditingPageDraftRow) -> bool:
        refs = row.source_refs
        # Treat persisted JSON as untrusted input too: malformed legacy or
        # manually-corrupted data must fail closed without leaking its shape.
        if not isinstance(refs, dict):
            return False
        formal = refs.get("formal", ())
        external = refs.get("external_source_ids", ())
        if not isinstance(formal, list) or not isinstance(external, list):
            return False
        try:
            citations = tuple(DraftDocumentCitation.model_validate(item)
                              for item in refs.get("document_citations", ()))
        except (TypeError, ValueError):
            return False
        formal_pairs: set[tuple[UUID, UUID]] = set()
        for item in formal:
            if not isinstance(item, dict):
                return False
            try:
                page_id, revision_id = UUID(item["page_id"]), UUID(item["revision_id"])
            except (KeyError, TypeError, ValueError, AttributeError):
                return False
            formal_pairs.add((page_id, revision_id))
            available = db.scalar(select(WorkspaceNodeRow.id).join(
                PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
            ).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id == page_id, PageRevisionRow.revision_id == revision_id,
            ))
            if available is None:
                return False
        if external:
            try:
                source_ids = {UUID(item) for item in external}
            except (TypeError, ValueError, AttributeError):
                return False
            if len(source_ids) != len(external):
                return False
            found = set(db.scalars(select(ExternalEvidenceRow.id).where(
                ExternalEvidenceRow.owner_id == actor.owner_id,
                ExternalEvidenceRow.workspace_id == actor.workspace_id,
                ExternalEvidenceRow.session_id == row.session_id,
                ExternalEvidenceRow.turn_id == row.turn_id,
                ExternalEvidenceRow.id.in_(source_ids),
                ExternalEvidenceRow.deleted_at.is_(None),
                ExternalEvidenceRow.final_url.is_not(None),
            )))
            if found != source_ids:
                return False
        for citation in citations:
            for source in citation.sources:
                if source.source_kind == "internal" and (source.page_id, source.revision_id) not in formal_pairs:
                    return False
                if source.source_kind == "external" and source.source_id not in source_ids:
                    return False
        return True

    @staticmethod
    def persist_successful_turn(db: Session, *, actor: ActorIdentity,
                                session_id: UUID, run_id: UUID, turn_id: UUID,
                                candidate: EditingPageDraftCandidate,
                                authorized_sources: tuple[tuple[UUID, UUID], ...],
                                persisted_external_ids: tuple[UUID, ...]) -> UUID:
        authorized = set(authorized_sources)
        formal = {(item.page_id, item.revision_id) for item in candidate.formal_sources}
        external = set(candidate.external_source_ids)
        if not formal <= authorized or not external <= set(persisted_external_ids):
            raise EditingDraftUnavailable
        source_refs = {
            "formal": [{"page_id": str(page_id), "revision_id": str(revision_id)}
                       for page_id, revision_id in sorted(formal, key=lambda item: (str(item[0]), str(item[1])))],
            "external_source_ids": sorted(map(str, external)),
            "document_citations": [item.model_dump(mode="json")
                                   for item in candidate.document_citations],
            "fingerprint": source_fingerprint(candidate.formal_sources, candidate.external_source_ids),
        }
        row = EditingPageDraftRow(
            id=candidate.draft_id, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
            session_id=session_id, run_id=run_id, turn_id=turn_id, status="pending",
            title=candidate.title,
            blocks=[item.model_dump(mode="json", exclude_unset=True) for item in candidate.blocks],
            source_refs=source_refs, expires_at=EditingPageDraftApplicationService._now(db) + _RETENTION,
            created_page_id=None, content_cleared_at=None,
        )
        db.add(row)
        db.flush()
        return row.id

    def list(self, actor: ActorIdentity, session_id: UUID) -> tuple[EditingPageDraftSummary, ...]:
        with self._open(actor, session_id) as db:
            now = self._now(db)
            rows = db.scalars(select(EditingPageDraftRow).where(
                EditingPageDraftRow.owner_id == actor.owner_id,
                EditingPageDraftRow.workspace_id == actor.workspace_id,
                EditingPageDraftRow.session_id == session_id,
                EditingPageDraftRow.status == "pending",
            ).order_by(EditingPageDraftRow.created_at.desc()).with_for_update()).all()
            for row in rows:
                if self._as_utc(row.expires_at) <= now:
                    self._clear(row, "expired", now)
            db.flush()
            return tuple(self._summary(row) for row in rows)

    def read(self, actor: ActorIdentity, session_id: UUID, draft_id: UUID) -> EditingPageDraftView:
        with self._open(actor, session_id) as db:
            row = db.scalar(select(EditingPageDraftRow).where(
                EditingPageDraftRow.id == draft_id,
                EditingPageDraftRow.owner_id == actor.owner_id,
                EditingPageDraftRow.workspace_id == actor.workspace_id,
                EditingPageDraftRow.session_id == session_id,
            ).with_for_update())
            if row is None:
                raise EditingDraftUnavailable
            now = self._now(db)
            if row.status == "pending" and self._as_utc(row.expires_at) <= now:
                self._clear(row, "expired", now)
                db.flush()
                return EditingPageDraftView(summary=self._summary(row), blocks=(), source_count=0)
            if row.status != "pending" or row.blocks is None:
                return EditingPageDraftView(summary=self._summary(row), blocks=(), source_count=0)
            if not self._sources_available(db, actor, row):
                raise EditingDraftUnavailable
            refs = row.source_refs or {}
            count = len(refs.get("formal", ())) + len(refs.get("external_source_ids", ()))
            return EditingPageDraftView(summary=self._summary(row), blocks=tuple(row.blocks), source_count=count)

    def cancel(self, actor: ActorIdentity, session_id: UUID, draft_id: UUID) -> EditingPageDraftSummary:
        with self._open(actor, session_id) as db:
            row = db.scalar(select(EditingPageDraftRow).where(
                EditingPageDraftRow.id == draft_id,
                EditingPageDraftRow.owner_id == actor.owner_id,
                EditingPageDraftRow.workspace_id == actor.workspace_id,
                EditingPageDraftRow.session_id == session_id,
            ).with_for_update())
            if row is None:
                raise EditingDraftUnavailable
            if row.status == "pending":
                self._clear(row, "cancelled", self._now(db))
                db.flush()
            elif row.status not in {"cancelled", "expired"}:
                raise EditingDraftConflict
            return self._summary(row)

    @staticmethod
    def _request_fingerprint(actor: ActorIdentity, session_id: UUID, draft_id: UUID,
                             title: str, parent_id: UUID | None) -> str:
        value = {"owner": str(actor.owner_id), "workspace": str(actor.workspace_id),
                 "session": str(session_id), "draft": str(draft_id), "title": title,
                 "parent": str(parent_id) if parent_id else None}
        packed = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(packed.encode("utf-8")).hexdigest()

    def create(self, actor: ActorIdentity, session_id: UUID, draft_id: UUID, *,
               request_id: UUID, title: str, destination_folder_id: UUID | None) -> EditingPageDraftCreateResult:
        clean_title = " ".join(title.split())
        if not clean_title or len(clean_title) > 120 or any(ord(char) < 32 or ord(char) == 127 for char in clean_title):
            raise EditingDraftConflict("请输入有效的页面标题。")
        fingerprint = self._request_fingerprint(actor, session_id, draft_id, clean_title, destination_folder_id)
        expired = False
        result: EditingPageDraftCreateResult | None = None
        with self._open(actor, session_id) as db:
            row = db.scalar(select(EditingPageDraftRow).where(
                EditingPageDraftRow.id == draft_id,
                EditingPageDraftRow.owner_id == actor.owner_id,
                EditingPageDraftRow.workspace_id == actor.workspace_id,
                EditingPageDraftRow.session_id == session_id,
            ).with_for_update())
            if row is None:
                raise EditingDraftUnavailable
            if row.status == "created":
                if row.request_id != request_id or row.request_fingerprint != fingerprint:
                    raise EditingDraftConflict
                page = db.scalar(select(WorkspaceNodeRow).where(
                    WorkspaceNodeRow.id == row.created_page_id,
                    WorkspaceNodeRow.workspace_id == actor.workspace_id,
                    WorkspaceNodeRow.kind == "page", WorkspaceNodeRow.trash_entry_id.is_(None),
                ))
                if page is None:
                    raise EditingDraftUnavailable
                result = EditingPageDraftCreateResult(
                    draft_id=row.id, page_id=page.id, title=page.title,
                    parent_id=page.parent_id, idempotent_replay=True,
                )
            elif row.status != "pending" or row.blocks is None or row.title is None:
                raise EditingDraftConflict
            else:
                now = self._now(db)
                if self._as_utc(row.expires_at) <= now:
                    self._clear(row, "expired", now)
                    expired = True
                elif not self._sources_available(db, actor, row):
                    raise EditingDraftUnavailable
                else:
                    if destination_folder_id is not None:
                        folder = self.knowledge._require_node(db, actor.workspace_id, destination_folder_id)
                        if folder.kind != "folder":
                            raise EditingDraftConflict("请选择有效的目标文件夹。")
                    page = self.knowledge.create_page_in_uow(
                        db, actor.workspace_id, title=clean_title, blocks=row.blocks,
                        parent_id=destination_folder_id,
                    )
                    citations = tuple(DraftDocumentCitation.model_validate(item)
                                      for item in row.source_refs.get("document_citations", ()))
                    if citations:
                        from .document_citation_service import DocumentCitationUnavailable
                        from .document_citation_service import persist_page_revision_citations
                        try:
                            persist_page_revision_citations(
                                db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                                session_id=session_id, turn_id=row.turn_id, page_id=page.id,
                                revision=1, blocks=row.blocks, citations=citations,
                            )
                        except DocumentCitationUnavailable:
                            raise EditingDraftUnavailable from None
                    row.request_id, row.request_fingerprint = request_id, fingerprint
                    row.destination_folder_id, row.created_page_id = destination_folder_id, page.id
                    self._clear(row, "created", now)
                    db.flush()
                    result = EditingPageDraftCreateResult(
                        draft_id=row.id, page_id=page.id, title=page.title, parent_id=page.parent_id,
                    )
        if expired:
            raise EditingDraftConflict("文档草稿已过期，请重新生成。")
        if result is None:
            raise EditingDraftUnavailable
        return result
