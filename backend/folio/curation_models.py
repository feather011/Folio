"""Durable review plans; operation payloads contain metadata, never Page bodies."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index, Integer, String,
    UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

curation_json_type = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class CurationPlanRow(Base):
    __tablename__ = "curation_plans"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_curation_plan_owner_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_curation_plan_turn", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "run_id"], ["session_turns.session_id", "session_turns.run_id"],
            name="fk_curation_plan_run", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "id", name="uq_curation_plan_session_id"),
        UniqueConstraint("session_id", "run_id", name="uq_curation_plan_session_run"),
        CheckConstraint("status IN ('pending','partial','completed','rejected','expired')",
                        name="ck_curation_plan_status"),
        CheckConstraint("expires_at > created_at", name="ck_curation_plan_expiry"),
        CheckConstraint("length(basis_fingerprint) = 64 AND length(candidate_fingerprint) = 64",
                        name="ck_curation_plan_fingerprints"),
        Index("ix_curation_plans_session_created", "session_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    scope_basis: Mapped[list[dict[str, Any]]] = mapped_column(curation_json_type, nullable=False)
    basis_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                    default=lambda: datetime.now(UTC))


class CurationActionRow(Base):
    __tablename__ = "curation_actions"
    __table_args__ = (
        ForeignKeyConstraint(["plan_id"], ["curation_plans.id"],
                             name="fk_curation_action_plan", ondelete="CASCADE"),
        UniqueConstraint("plan_id", "id", name="uq_curation_action_plan_id"),
        CheckConstraint("action_type IN ('set_tag','move_node','rename_node','proposal_review')",
                        name="ck_curation_action_type"),
        CheckConstraint("status IN ('pending','applied','stale','unavailable','rejected','expired')",
                        name="ck_curation_action_status"),
        CheckConstraint(
            "(status = 'pending' AND operation IS NOT NULL AND target_basis IS NOT NULL) OR "
            "(status <> 'pending' AND operation IS NULL AND target_basis IS NULL)",
            name="ck_curation_action_operation_lifecycle",
        ),
        Index("ix_curation_actions_plan_status", "plan_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    target_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    action_type: Mapped[str] = mapped_column(String(24), nullable=False)
    operation: Mapped[dict[str, Any] | None] = mapped_column(curation_json_type)
    target_basis: Mapped[dict[str, Any] | None] = mapped_column(curation_json_type)
    source_basis: Mapped[list[dict[str, Any]]] = mapped_column(curation_json_type, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    result_code: Mapped[str | None] = mapped_column(String(40))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
