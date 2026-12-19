"""Explicit, idempotent Research report creation through the Knowledge write boundary."""

from hashlib import sha256
import json
import re
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .evidence_models import (
    CitationExternalEvidenceRow, CitationRow, ExternalEvidenceRow,
)
from .knowledge_tree import (
    KnowledgeItemNotFound, KnowledgeTreeService, PageRevisionRow, WorkspaceNodeRow, active_nodes,
)
from .research_report_models import ResearchReportSaveRow
from .session_models import SessionMessageRow, SessionMessageSourceRow, SessionTurnRow
from .session_service import SessionApplicationService


class ResearchReportUnavailable(Exception):
    """Report, destination, or saved Page is no longer available."""


class ResearchReportConflict(Exception):
    """A save request was replayed with different parameters or source state."""


class ResearchReportSourceUnavailable(Exception):
    """A formal or external source is no longer available for a new save."""


def _hash(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


def _block(kind: str, text: str, *, level: int | None = None, link: tuple[str, str] | None = None):
    content = ([{"type": "link", "href": link[1], "content": [{"type": "text", "text": text, "styles": {}}]}]
               if link else [{"type": "text", "text": text, "styles": {}}] if text else [])
    props = {"level": level} if level is not None else {}
    return {"id": str(uuid4()), "type": kind, "props": props, "content": content, "children": []}


def _report_blocks(text: str, sources: tuple[tuple[str, str], ...]) -> list[dict]:
    if len(text.encode("utf-8")) > 100_000:
        raise ResearchReportConflict("研究报告过大，请缩短后再保存。")
    lines = text.splitlines() or [""]
    if len(lines) + len(sources) + 1 > 500:
        raise ResearchReportConflict("研究报告结构超过页面支持范围，请缩短后再保存。")
    blocks = []
    for line in lines:
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
        numbered = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        quote = re.match(r"^>\s?(.*)$", line)
        if heading:
            blocks.append(_block("heading", heading.group(2), level=min(len(heading.group(1)) + 1, 3)))
        elif bullet:
            blocks.append(_block("bulletListItem", bullet.group(1)))
        elif numbered:
            blocks.append(_block("numberedListItem", numbered.group(1)))
        elif quote:
            blocks.append(_block("quote", quote.group(1)))
        else:
            blocks.append(_block("paragraph", line))
    if sources:
        blocks.append(_block("heading", "来源", level=2))
        blocks.extend(_block("paragraph", title, link=(title, url)) for title, url in sources)
    return blocks


class ResearchReportApplicationService:
    def __init__(self, engine):
        self.engine = engine
        self.sessions = SessionApplicationService(engine)
        self.knowledge = KnowledgeTreeService(engine)

    @staticmethod
    def _report_and_dependencies(db: Session, *, session_id: UUID, turn_id: UUID):
        report = db.scalar(select(SessionMessageRow).join(
            SessionTurnRow, SessionTurnRow.id == SessionMessageRow.turn_id,
        ).where(
            SessionMessageRow.session_id == session_id, SessionMessageRow.turn_id == turn_id,
            SessionMessageRow.role == "assistant", SessionTurnRow.mode_id == "research",
            SessionMessageRow.retention_state.in_(("source_bound", "retained")),
            SessionMessageRow.retention_class.in_(("source_bound", "safe")),
            SessionMessageRow.content.is_not(None),
        ))
        if report is None or not report.content:
            raise ResearchReportUnavailable

        formal_refs = tuple(sorted({(page_id, revision_id) for page_id, revision_id in db.execute(
            select(SessionMessageSourceRow.page_id, SessionMessageSourceRow.revision_id).where(
                SessionMessageSourceRow.message_id == report.id,
            )
        ).all()}, key=lambda item: (str(item[0]), str(item[1]))) )
        external_ids = tuple(sorted(set(db.scalars(select(
            CitationExternalEvidenceRow.external_source_id,
        ).join(CitationRow, CitationRow.id == CitationExternalEvidenceRow.citation_id).where(
            CitationExternalEvidenceRow.session_id == session_id,
            CitationExternalEvidenceRow.turn_id == turn_id,
            CitationRow.message_id == report.id,
        ))), key=str))
        if not formal_refs and not external_ids:
            raise ResearchReportUnavailable
        dependency_fingerprint = _hash({
            "formal": [(str(page), str(revision)) for page, revision in formal_refs],
            "external": [str(source) for source in external_ids],
        })
        return report, formal_refs, external_ids, dependency_fingerprint

    def save(self, actor, session_id: UUID, *, request_id: UUID, turn_id: UUID,
             title: str, destination_folder_id: UUID | None):
        clean_title = " ".join(title.split())
        if not clean_title or len(clean_title) > 120 or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean_title):
            raise ResearchReportConflict("请输入有效的页面标题。")
        with self.sessions._uow(actor.owner_id, actor.workspace_id, None,
                                session_id=session_id, write=True) as db:
            report, formal_refs, external_ids, dependency_fingerprint = self._report_and_dependencies(
                db, session_id=session_id, turn_id=turn_id,
            )
            report_fingerprint = sha256(report.content.encode("utf-8")).hexdigest()
            parameter_fingerprint = _hash({
                "owner": str(actor.owner_id), "workspace": str(actor.workspace_id),
                "session": str(session_id), "turn": str(turn_id), "title": clean_title,
                "destination": str(destination_folder_id) if destination_folder_id else None,
                "report": report_fingerprint, "sources": dependency_fingerprint,
            })
            prior = db.scalar(select(ResearchReportSaveRow).where(
                ResearchReportSaveRow.owner_id == actor.owner_id,
                ResearchReportSaveRow.workspace_id == actor.workspace_id,
                ResearchReportSaveRow.session_id == session_id,
                ResearchReportSaveRow.request_id == request_id,
            ))
            if prior is not None:
                if prior.request_fingerprint != parameter_fingerprint:
                    raise ResearchReportConflict("保存请求 ID 已用于不同的报告或目标位置。")
                saved = db.scalar(select(WorkspaceNodeRow).where(
                    WorkspaceNodeRow.id == prior.created_page_id,
                    WorkspaceNodeRow.workspace_id == actor.workspace_id,
                    WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.trash_entry_id.is_(None),
                ))
                if saved is None:
                    raise ResearchReportUnavailable
                return {"page_id": saved.id, "title": saved.title, "parent_id": saved.parent_id,
                        "idempotent_replay": True}

            source_titles: dict[UUID, str] = {}
            if formal_refs:
                matched = db.execute(select(
                    WorkspaceNodeRow.id, WorkspaceNodeRow.title, PageRevisionRow.revision_id,
                ).join(PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id).where(
                    active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id.in_({page_id for page_id, _ in formal_refs}),
                    PageRevisionRow.revision_id.in_({revision_id for _, revision_id in formal_refs}),
                )).all()
                available = {(page_id, revision_id): title for page_id, title, revision_id in matched}
                if any(ref not in available for ref in formal_refs):
                    raise ResearchReportSourceUnavailable
            external_rows = tuple(db.execute(select(
                ExternalEvidenceRow.id, ExternalEvidenceRow.title, ExternalEvidenceRow.final_url,
                ExternalEvidenceRow.deleted_at,
            ).where(
                ExternalEvidenceRow.owner_id == actor.owner_id,
                ExternalEvidenceRow.workspace_id == actor.workspace_id,
                ExternalEvidenceRow.session_id == session_id,
                ExternalEvidenceRow.turn_id == turn_id,
                ExternalEvidenceRow.id.in_(external_ids),
            )).all()) if external_ids else ()
            if len(external_rows) != len(external_ids) or any(
                row.deleted_at is not None or not row.title or not row.final_url for row in external_rows
            ):
                raise ResearchReportSourceUnavailable
            external_links: list[tuple[str, str]] = []
            for row in external_rows:
                try:
                    parsed = urlsplit(row.final_url)
                except ValueError:
                    raise ResearchReportSourceUnavailable from None
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                    raise ResearchReportSourceUnavailable
                external_links.append((row.title, row.final_url))

            if destination_folder_id is not None:
                folder = self.knowledge._require_node(db, actor.workspace_id, destination_folder_id)
                if folder.kind != "folder":
                    raise KnowledgeItemNotFound
            blocks = _report_blocks(report.content, tuple(external_links))
            page = self.knowledge.create_page_in_uow(
                db, actor.workspace_id, title=clean_title, blocks=blocks, parent_id=destination_folder_id,
            )
            db.add(ResearchReportSaveRow(
                owner_id=actor.owner_id, workspace_id=actor.workspace_id, session_id=session_id,
                request_id=request_id, source_turn_id=turn_id, title=clean_title,
                destination_folder_id=destination_folder_id,
                source_dependency_fingerprint=dependency_fingerprint,
                request_fingerprint=parameter_fingerprint, created_page_id=page.id,
            ))
            db.flush()
            return {"page_id": page.id, "title": page.title, "parent_id": page.parent_id,
                    "idempotent_replay": False}
