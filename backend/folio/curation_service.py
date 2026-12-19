"""Persistence and owner-confirmation boundary for Curator plans."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException

from .agent_runtime.contracts import ActorIdentity
from .curation_domain import CurationPlanCandidate
from .curation_models import CurationActionRow, CurationPlanRow
from .curation_domain import CurationActionView, CurationPlanView
from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge_tree import (
    CyclicParent, InvalidParentKind, KnowledgeItemNotFound, KnowledgeTreeService, NodePatch,
    PageRevisionRow, WorkspaceNodeRow, active_nodes,
)
from .workspace_tags import TagName, TagNameConflict, WorkspaceTagRow, PageTagRow
from .session_service import SessionApplicationService, SessionNotFound


class CurationPlanNotFound(Exception):
    pass


class CurationActionConflict(Exception):
    pass


class CurationPlanPersistenceService:
    @staticmethod
    def persist_successful_turn(db: Session, *, actor: ActorIdentity, session_id: UUID,
                                run_id: UUID, turn_id: UUID,
                                candidate: CurationPlanCandidate) -> UUID:
        existing = db.scalar(select(CurationPlanRow).where(
            CurationPlanRow.session_id == session_id, CurationPlanRow.run_id == run_id,
        ))
        if existing is not None:
            if (existing.id != candidate.plan_id
                    or existing.basis_fingerprint != candidate.basis_fingerprint
                    or existing.candidate_fingerprint != candidate.candidate_fingerprint):
                raise ValueError("Successful Run replay conflicts with its stored Curation plan.")
            return existing.id
        now = db.scalar(select(func.current_timestamp()))
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        plan = CurationPlanRow(
            id=candidate.plan_id, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
            session_id=session_id, run_id=run_id, turn_id=turn_id, summary=candidate.summary,
            status="pending", scope_basis=[item.model_dump(mode="json") for item in candidate.scope_basis],
            basis_fingerprint=candidate.basis_fingerprint,
            candidate_fingerprint=candidate.candidate_fingerprint,
            created_at=now, expires_at=now + timedelta(days=14),
        )
        db.add(plan)
        db.flush()
        db.add_all(CurationActionRow(
            id=action.action_id, plan_id=plan.id, target_id=action.target_id,
            action_type=action.action_type,
            operation=action.operation, target_basis=action.target_basis,
            source_basis=[source.model_dump(mode="json") for source in action.sources], status="pending",
        ) for action in candidate.actions)
        db.flush()
        return plan.id


class CurationPlanApplicationService:
    """All plan reads and confirmed actions share the existing Workspace/Session UoW."""

    def __init__(self, engine: Engine):
        self.sessions = SessionApplicationService(engine)
        self.knowledge = KnowledgeTreeService(engine)

    @staticmethod
    def _now(db: Session) -> datetime:
        value = db.scalar(select(func.current_timestamp()))
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value

    @staticmethod
    def _is_expired(plan: CurationPlanRow, now: datetime) -> bool:
        expiry = plan.expires_at.replace(tzinfo=UTC) if plan.expires_at.tzinfo is None else plan.expires_at
        return now >= expiry

    @staticmethod
    def _derive_status(db: Session, plan: CurationPlanRow) -> str:
        statuses = list(db.scalars(select(CurationActionRow.status).where(CurationActionRow.plan_id == plan.id)))
        if statuses and all(value == "applied" for value in statuses):
            return "completed"
        if statuses and all(value == "rejected" for value in statuses):
            return "rejected"
        if statuses and all(value == "expired" for value in statuses):
            return "expired"
        if any(value != "pending" for value in statuses):
            return "partial"
        return "pending"

    @staticmethod
    def _finish(action: CurationActionRow, status: str, code: str, now: datetime) -> None:
        action.status, action.result_code, action.completed_at = status, code, now
        # Keep no executable operation after a terminal outcome. Action ID/status
        # remain as the idempotent receipt for a lost client response.
        action.operation = None
        action.target_basis = None

    def _expire(self, db: Session, plan: CurationPlanRow, now: datetime) -> None:
        if plan.status not in {"pending", "partial"} or not self._is_expired(plan, now):
            return
        for action in db.scalars(select(CurationActionRow).where(
            CurationActionRow.plan_id == plan.id, CurationActionRow.status == "pending",
        )):
            self._finish(action, "expired", "expired", now)
        plan.status = self._derive_status(db, plan)

    def _mark_unreviewable(self, db: Session, actor: ActorIdentity,
                           action: CurationActionRow, now: datetime) -> None:
        if action.status != "pending":
            return
        source_status = self._source_status(db, actor.workspace_id, action.source_basis)
        if source_status != "current":
            self._finish(action, source_status, f"source_{source_status}", now)
            return
        node = self._active_node(db, actor.workspace_id, action.target_id)
        if node is None:
            self._finish(action, "unavailable", "target_unavailable", now)
        elif not self._basis_matches(self._target_basis(db, actor.workspace_id, action, node),
                                     action.target_basis, action):
            self._finish(action, "stale", "target_changed", now)

    @staticmethod
    def _active_node(db: Session, workspace_id: UUID, node_id: UUID):
        return db.scalar(select(WorkspaceNodeRow).where(
            active_nodes(workspace_id), WorkspaceNodeRow.id == node_id,
        ))

    def _view(self, db: Session, actor: ActorIdentity, plan: CurationPlanRow) -> CurationPlanView:
        views = []
        for action in db.scalars(select(CurationActionRow).where(
            CurationActionRow.plan_id == plan.id,
        ).order_by(CurationActionRow.id)):
            node = self._active_node(db, actor.workspace_id, action.target_id)
            views.append(CurationActionView(
                id=action.id, action_type=action.action_type,
                target_id=action.target_id if node else None,
                operation=action.operation if action.status == "pending" and node else None,
                status=action.status, result_code=action.result_code,
                current_target_title=node.title if node else None,
                destination_title=(
                    self._active_node(db, actor.workspace_id, UUID(action.operation["parent_id"])).title
                    if node and action.operation and action.operation.get("parent_id")
                    and self._active_node(db, actor.workspace_id, UUID(action.operation["parent_id"])) else None
                ),
            ))
        return CurationPlanView(id=plan.id, summary=plan.summary, status=plan.status,
                                expires_at=plan.expires_at.isoformat(), actions=tuple(views))

    @staticmethod
    def _source_status(db: Session, workspace_id: UUID, refs: list[dict]) -> str:
        """Return unavailable for lifecycle loss and stale for a newer active Revision."""
        for ref in refs:
            page_id, revision_id = UUID(ref["page_id"]), UUID(ref["revision_id"])
            row = db.execute(select(WorkspaceNodeRow.current_revision, PageRevisionRow.revision).join(
                PageRevisionRow, and_(
                    PageRevisionRow.page_id == WorkspaceNodeRow.id,
                    PageRevisionRow.revision_id == revision_id,
                ),
            ).where(active_nodes(workspace_id), WorkspaceNodeRow.id == page_id,
                    WorkspaceNodeRow.kind == "page")).first()
            if row is None:
                return "unavailable"
            if row.current_revision != row.revision or row.revision != ref["revision_number"]:
                return "stale"
        return "current"

    @staticmethod
    def _target_basis(db: Session, workspace_id: UUID, action: CurationActionRow,
                      node: WorkspaceNodeRow) -> dict:
        basis = {"kind": node.kind, "title": node.title,
                 "parent_id": str(node.parent_id) if node.parent_id else None,
                 "current_revision": node.current_revision}
        if action.action_type == "set_tag":
            name = TagName(name=action.operation["tag_name"])
            tag = db.scalar(select(WorkspaceTagRow).where(
                WorkspaceTagRow.workspace_id == workspace_id, WorkspaceTagRow.name_key == name.key,
            ))
            basis.update({"tag_id": str(tag.id) if tag else None,
                          "assigned": bool(tag and db.get(PageTagRow, (workspace_id, node.id, tag.id)))})
        elif action.action_type == "move_node":
            parent_id = UUID(action.operation["parent_id"]) if action.operation.get("parent_id") else None
            parent = CurationPlanApplicationService._active_node(db, workspace_id, parent_id) if parent_id else None
            basis["destination_basis"] = (
                {"kind": parent.kind, "title": parent.title,
                 "parent_id": str(parent.parent_id) if parent.parent_id else None}
                if parent is not None else None
            )
        return basis

    @staticmethod
    def _basis_matches(current: dict, expected: dict, action: CurationActionRow) -> bool:
        if action.action_type != "set_tag":
            return current == expected

        # 同一方案把一个新标签加到多页时，首项确认会创建 Workspace Tag。
        # 该共享元数据变化不应让后续已审核动作过期；页面自身状态和其他目标基准仍须一致。
        current_tag_id = current.get("tag_id")
        expected_tag_id = expected.get("tag_id")
        current_assigned = current.get("assigned")
        expected_assigned = expected.get("assigned")
        current_without_tag = {key: value for key, value in current.items()
                               if key not in {"tag_id", "assigned"}}
        expected_without_tag = {key: value for key, value in expected.items()
                                if key not in {"tag_id", "assigned"}}
        if current_without_tag != expected_without_tag:
            return False

        desired = bool(action.operation["present"])
        if current_assigned != expected_assigned:
            # 若用户或同一批次已使目标状态成立，重复执行仍是安全的幂等操作。
            return current_assigned is desired
        if expected_tag_id is None and current_tag_id is not None:
            # 允许同名标签在该方案的前一项确认中被创建；移除操作不适用此例外。
            return desired and not current_assigned
        return current_tag_id == expected_tag_id

    def list_for_session(self, actor: ActorIdentity, session_id: UUID) -> tuple[CurationPlanView, ...]:
        # Listing also materializes expiry so a plan cannot stay executable forever
        # merely because its owner never opened it again.
        with self.sessions._uow(actor.owner_id, actor.workspace_id, None, session_id=session_id,
                                write=True, require_context=False) as db:
            now = self._now(db)
            plans = db.scalars(select(CurationPlanRow).where(
                CurationPlanRow.owner_id == actor.owner_id,
                CurationPlanRow.workspace_id == actor.workspace_id,
                CurationPlanRow.session_id == session_id,
            ).order_by(CurationPlanRow.created_at.desc(), CurationPlanRow.id.desc()).with_for_update()).all()
            for plan in plans:
                self._expire(db, plan, now)
                if plan.status in {"pending", "partial"}:
                    for action in db.scalars(select(CurationActionRow).where(
                        CurationActionRow.plan_id == plan.id, CurationActionRow.status == "pending",
                    ).with_for_update()):
                        self._mark_unreviewable(db, actor, action, now)
                    plan.status = self._derive_status(db, plan)
            return tuple(self._view(db, actor, plan) for plan in plans)

    def _load_plan(self, db: Session, actor: ActorIdentity, session_id: UUID, plan_id: UUID) -> CurationPlanRow:
        plan = db.scalar(select(CurationPlanRow).where(
            CurationPlanRow.id == plan_id, CurationPlanRow.owner_id == actor.owner_id,
            CurationPlanRow.workspace_id == actor.workspace_id,
            CurationPlanRow.session_id == session_id,
        ).with_for_update())
        if plan is None:
            raise CurationPlanNotFound
        return plan

    def confirm_action(self, actor: ActorIdentity, session_id: UUID, plan_id: UUID,
                       action_id: UUID) -> CurationPlanView:
        """Revalidate source and target under the same Workspace write lock as the mutation."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, None, session_id=session_id,
                                write=True, require_context=False) as db:
            now = self._now(db)
            plan = self._load_plan(db, actor, session_id, plan_id)
            self._expire(db, plan, now)
            action = db.scalar(select(CurationActionRow).where(
                CurationActionRow.plan_id == plan.id, CurationActionRow.id == action_id,
            ).with_for_update())
            if action is None:
                raise CurationPlanNotFound
            if action.status != "pending":
                return self._view(db, actor, plan)
            if plan.status not in {"pending", "partial"} or self._is_expired(plan, now):
                self._finish(action, "expired", "expired", now)
                plan.status = self._derive_status(db, plan)
                return self._view(db, actor, plan)

            source_status = self._source_status(db, actor.workspace_id, action.source_basis)
            if source_status != "current":
                self._finish(action, source_status, f"source_{source_status}", now)
                plan.status = self._derive_status(db, plan)
                return self._view(db, actor, plan)

            node = self._active_node(db, actor.workspace_id, action.target_id)
            if node is None:
                self._finish(action, "unavailable", "target_unavailable", now)
                plan.status = self._derive_status(db, plan)
                return self._view(db, actor, plan)
            if not self._basis_matches(self._target_basis(db, actor.workspace_id, action, node),
                                       action.target_basis, action):
                self._finish(action, "stale", "target_changed", now)
                plan.status = self._derive_status(db, plan)
                return self._view(db, actor, plan)

            # 同方案的其他待确认项只有在写入前仍匹配其原基准时才可衔接；
            # 这样用户先前的修改不会被这次确认当作方案内变更覆盖。
            eligible = []
            for pending in db.scalars(select(CurationActionRow).where(
                CurationActionRow.plan_id == plan.id, CurationActionRow.status == "pending",
                CurationActionRow.id != action.id,
            ).with_for_update()):
                other = self._active_node(db, actor.workspace_id, pending.target_id)
                if (other is not None and self._source_status(db, actor.workspace_id, pending.source_basis) == "current"
                        and self._basis_matches(self._target_basis(db, actor.workspace_id, pending, other),
                                                pending.target_basis, pending)):
                    eligible.append((pending, other))

            try:
                if action.action_type == "set_tag":
                    data = TagName(name=action.operation["tag_name"])
                    tag = db.scalar(select(WorkspaceTagRow).where(
                        WorkspaceTagRow.workspace_id == actor.workspace_id,
                        WorkspaceTagRow.name_key == data.key,
                    ))
                    if tag is None and not action.operation["present"]:
                        # Removing an already absent tag satisfies the requested state;
                        # do not create an unattached Workspace Tag as a side effect.
                        pass
                    else:
                        if tag is None:
                            created = self.knowledge.write_tag_in_uow(
                                db, actor.owner_id, actor.workspace_id, data, workspace_locked=True,
                            )
                            tag_id = created.id
                        else:
                            tag_id = tag.id
                        self.knowledge.set_page_tag_in_uow(
                            db, actor.owner_id, actor.workspace_id, node.id, tag_id,
                            bool(action.operation["present"]), workspace_locked=True,
                        )
                elif action.action_type in {"move_node", "rename_node"}:
                    patch = (NodePatch(parent_id=UUID(action.operation["parent_id"])
                                       if action.operation["parent_id"] else None)
                             if action.action_type == "move_node" else NodePatch(title=action.operation["title"]))
                    self.knowledge.patch_node_in_uow(
                        db, actor.owner_id, actor.workspace_id, node.id, patch, workspace_locked=True,
                    )
                else:
                    raise ValueError("Unsupported persisted Curator action type.")
            except (KnowledgeItemNotFound, CyclicParent, InvalidParentKind, TagNameConflict):
                # Only known domain conflicts become review outcomes. Database and
                # unexpected errors still abort the entire transaction.
                self._finish(action, "stale", "operation_no_longer_valid", now)
            else:
                db.flush()
                # 工作区写锁贯穿前后两次读取，差异只能来自刚刚确认的操作。
                for pending, other in eligible:
                    current_basis = self._target_basis(db, actor.workspace_id, pending, other)
                    if current_basis != pending.target_basis:
                        pending.target_basis = current_basis
                self._finish(action, "applied", "applied", now)
            plan.status = self._derive_status(db, plan)
            return self._view(db, actor, plan)

    def reject_action(self, actor: ActorIdentity, session_id: UUID, plan_id: UUID,
                      action_id: UUID) -> CurationPlanView:
        with self.sessions._uow(actor.owner_id, actor.workspace_id, None, session_id=session_id,
                                write=True, require_context=False) as db:
            now = self._now(db)
            plan = self._load_plan(db, actor, session_id, plan_id)
            action = db.scalar(select(CurationActionRow).where(
                CurationActionRow.plan_id == plan.id, CurationActionRow.id == action_id,
            ).with_for_update())
            if action is None:
                raise CurationPlanNotFound
            if action.status == "pending":
                self._finish(action, "rejected", "rejected", now)
                plan.status = self._derive_status(db, plan)
            return self._view(db, actor, plan)

    def reject_plan(self, actor: ActorIdentity, session_id: UUID, plan_id: UUID) -> CurationPlanView:
        with self.sessions._uow(actor.owner_id, actor.workspace_id, None, session_id=session_id,
                                write=True, require_context=False) as db:
            now = self._now(db)
            plan = self._load_plan(db, actor, session_id, plan_id)
            for action in db.scalars(select(CurationActionRow).where(
                CurationActionRow.plan_id == plan.id, CurationActionRow.status == "pending",
            ).with_for_update()):
                self._finish(action, "rejected", "rejected", now)
            if plan.status in {"pending", "partial"}:
                plan.status = self._derive_status(db, plan)
            return self._view(db, actor, plan)
