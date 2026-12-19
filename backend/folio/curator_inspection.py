"""Bounded, deterministic Curator health checks over a Run-frozen Page scope."""

from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
import json
from unicodedata import normalize
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm import aliased

from .curator_domain import CuratorCoverage, CuratorFinding, CuratorSourceRef, InspectionReport
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .page_links import PageLinkRow
from .workspace_tags import PageTagRow


PAGE_SCAN_LIMIT = 500
PAGE_BATCH_SIZE = 100
FINDING_LIMIT = 20
FINDING_SOURCE_LIMIT = 5
CANONICALIZATION_VERSION = "blocknote-content-v1"


def _canonical_blocks(blocks: list[dict]) -> str:
    """Hash semantic BlockNote content while ignoring only generated block IDs."""
    def clean(value, *, block=False):
        if isinstance(value, str):
            return normalize("NFC", value)
        if isinstance(value, list):
            return [clean(item, block=True) for item in value]
        if isinstance(value, dict):
            result = {}
            for key in sorted(value):
                # Block IDs are random storage identities, not document content.
                if block and key == "id":
                    continue
                result[key] = clean(value[key], block=(key == "children"))
            return result
        return value

    canonical = clean(blocks, block=True)
    return json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class CuratorInspectionService:
    """Inspects only authorized, frozen sources; bodies never leave this service."""

    def inspect_in_uow(
        self, db: Session, *, workspace_id: UUID, frozen_sources: list[dict],
        permitted_page_ids: set[str],
    ) -> InspectionReport:
        frozen = {item["page_id"]: item for item in frozen_sources if item["page_id"] in permitted_page_ids}
        ordered_scope = tuple(sorted((UUID(page_id) for page_id in frozen), key=str))
        scope_count = len(ordered_scope)
        selected = ordered_scope[:PAGE_SCAN_LIMIT]
        findings: list[CuratorFinding] = []
        unavailable = 0
        inspected = 0

        # Each batch is deliberately bounded. The exact frozen Revision is read,
        # while current lifecycle and display metadata are resolved live.
        node_by_id: dict[UUID, WorkspaceNodeRow] = {}
        revision_by_id: dict[UUID, PageRevisionRow] = {}
        for offset in range(0, len(selected), PAGE_BATCH_SIZE):
            batch = selected[offset:offset + PAGE_BATCH_SIZE]
            nodes = db.scalars(select(WorkspaceNodeRow).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page", WorkspaceNodeRow.id.in_(batch),
            )).all()
            node_by_id.update({node.id: node for node in nodes})
            # 将 Page 与各自冻结的 Revision UUID 配对，避免只按 UUID 集合
            # 检查时误把另一个 Page 的有效 Revision 当作本页版本。
            exact_pairs = [and_(PageRevisionRow.page_id == page_id,
                                PageRevisionRow.revision_id == UUID(frozen[str(page_id)]["revision_id"]))
                           for page_id in batch]
            revisions = db.scalars(select(PageRevisionRow).where(or_(*exact_pairs))).all() if exact_pairs else []
            revision_by_id.update({row.page_id: row for row in revisions})

        available = {page_id for page_id in selected if page_id in node_by_id and page_id in revision_by_id}
        unavailable += len(selected) - len(available)
        inspected = len(available)
        parent_ids = {node.parent_id for node in node_by_id.values() if node.parent_id is not None}
        parents_by_id = {node.id: node for node in db.scalars(select(WorkspaceNodeRow).where(
            WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.id.in_(parent_ids),
        )).all()} if parent_ids else {}

        tags_by_page: dict[UUID, set[UUID]] = defaultdict(set)
        if available:
            for page_id, tag_id in db.execute(select(PageTagRow.page_id, PageTagRow.tag_id).where(
                PageTagRow.workspace_id == workspace_id, PageTagRow.page_id.in_(available),
            )):
                tags_by_page[page_id].add(tag_id)

        # Only edges whose both endpoints are in this authorized scan may support
        # an "orphan" finding; external edges are not used to infer hidden links.
        degree: dict[UUID, int] = defaultdict(int)
        if available:
            outbound = db.execute(select(PageLinkRow.source_page_id, func.count()).where(
                PageLinkRow.workspace_id == workspace_id,
                PageLinkRow.source_page_id.in_(available), PageLinkRow.target_page_id.in_(available),
                PageLinkRow.source_page_id != PageLinkRow.target_page_id,
            ).group_by(PageLinkRow.source_page_id)).all()
            inbound = db.execute(select(PageLinkRow.target_page_id, func.count()).where(
                PageLinkRow.workspace_id == workspace_id,
                PageLinkRow.source_page_id.in_(available), PageLinkRow.target_page_id.in_(available),
                PageLinkRow.source_page_id != PageLinkRow.target_page_id,
            ).group_by(PageLinkRow.target_page_id)).all()
            for page_id, count in (*outbound, *inbound):
                degree[page_id] += count

        title_groups: dict[str, list[UUID]] = defaultdict(list)
        hash_groups: dict[str, list[UUID]] = defaultdict(list)
        for page_id in selected:
            node = node_by_id.get(page_id)
            revision = revision_by_id.get(page_id)
            if node is None or revision is None:
                continue
            title_groups[normalize("NFC", node.title).casefold()].append(page_id)
            if node.parent_id is not None:
                parent = parents_by_id.get(node.parent_id)
                if parent is None or parent.trash_entry_id is not None:
                    findings.append(self._finding(
                        "tree_anomaly", "页面仍处于活动状态，但其父节点缺失或位于回收站。",
                        "active_page_parent_unavailable_v1", (page_id,), frozen,
                    ))
            if not tags_by_page[page_id]:
                findings.append(self._finding("untagged_page", "Page 没有关联标签。", "untagged_page_v1", (page_id,), frozen))
            if degree[page_id] == 0:
                findings.append(self._finding(
                    "orphan_page", "该 Page 在本次授权扫描范围内没有有效页面链接。", "orphan_page_v1", (page_id,), frozen,
                ))
            content = _canonical_blocks(revision.blocks or [])
            if _has_document_content(revision.blocks or []):
                digest = sha256((CANONICALIZATION_VERSION + "\0" + content).encode("utf-8")).hexdigest()
                hash_groups[digest].append(page_id)

        for ids in title_groups.values():
            if len(ids) > 1:
                findings.append(self._finding("repeated_title", f"{len(ids)} 个 Page 使用相同标题。", "repeated_title_v1", ids[:20], frozen, len(ids)))
        for ids in hash_groups.values():
            if len(ids) > 1:
                findings.append(self._finding(
                    "exact_duplicate", f"正文结构规范化后完全相同（{CANONICALIZATION_VERSION}）；仅为比较候选。",
                    "exact_duplicate_v1", ids[:20], frozen, len(ids),
                ))

        if available:
            target = aliased(WorkspaceNodeRow)
            broken_sources = db.execute(select(PageLinkRow.source_page_id, func.count()).outerjoin(
                target, and_(target.workspace_id == PageLinkRow.workspace_id,
                             target.id == PageLinkRow.target_page_id,
                             target.kind == "page", target.trash_entry_id.is_(None)),
            ).where(PageLinkRow.workspace_id == workspace_id,
                    PageLinkRow.source_page_id.in_(available), target.id.is_(None))
                .group_by(PageLinkRow.source_page_id)).all()
            for source, count in broken_sources:
                findings.append(self._finding(
                    "broken_link", f"页面包含 {count} 个指向已删除或不可用目标的内部链接。",
                    "broken_link_v1", (source,), frozen, count,
                ))

        omitted_findings = max(0, len(findings) - FINDING_LIMIT)
        findings = findings[:FINDING_LIMIT]
        if scope_count > PAGE_SCAN_LIMIT:
            stop_reason = "page_limit"
        elif omitted_findings:
            stop_reason = "finding_limit"
        elif unavailable:
            stop_reason = "authorization_changed"
        else:
            stop_reason = "none"
        complete = stop_reason == "none"
        coverage = CuratorCoverage(
            scope_page_count=scope_count,
            inspected_page_count=inspected,
            unavailable_page_count=unavailable,
            status="complete" if complete else "partial",
            stop_reason=stop_reason,
        )
        inspected_sources = tuple((page_id, UUID(frozen[str(page_id)]['revision_id']))
                                  for page_id in selected if page_id in available)
        return InspectionReport(coverage=coverage, scoped_page_ids=ordered_scope, inspected_sources=inspected_sources,
                                findings=tuple(findings),
                                omitted_finding_count=omitted_findings)

    @staticmethod
    def _finding(kind, summary, rule_id, page_ids, frozen, affected_count=None):
        # Keep report payloads small even when one exact-duplicate group is large;
        # affected_count preserves the full group size for the user.
        sources = tuple(CuratorSourceRef(
            page_id=page_id,
            revision_id=UUID(frozen[str(page_id)]["revision_id"]),
            revision_number=frozen[str(page_id)]["revision_number"],
        ) for page_id in tuple(dict.fromkeys(page_ids))[:FINDING_SOURCE_LIMIT] if str(page_id) in frozen)
        return CuratorFinding(
            finding_id=uuid4(), kind=kind, basis="deterministic", rule_id=rule_id,
            summary=summary, affected_count=affected_count, sources=sources,
        )


def _has_document_content(value) -> bool:
    """An empty BlockNote starter paragraph is not a meaningful duplicate body."""
    meaningful_keys = {"text", "titleSnapshot", "displayLabel", "code", "latex", "mermaid", "label"}
    if isinstance(value, dict):
        return any((key in meaningful_keys and isinstance(item, str) and bool(item.strip()))
                   or _has_document_content(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_has_document_content(item) for item in value)
    return False
