"""Run persistence. Prompts and transient source text never belong in this table."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index, Integer,
    String, UniqueConstraint, Uuid, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

run_json_type = JSON().with_variant(JSONB(), "postgresql")
ACTIVE_STATES_SQL = "status IN ('created','preparing','running','committing')"


class AgentRunRow(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("owner_id", "session_id", "submission_id", name="uq_agent_run_submission"),
        UniqueConstraint("session_id", "id", name="uq_agent_run_session_id"),
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_agent_run_owner_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "run_input_snapshot_id"],
            ["run_input_snapshots.session_id", "run_input_snapshots.id"],
            name="fk_agent_run_input_snapshot", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "committed_turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_agent_run_committed_turn", ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('created','preparing','running','committing','succeeded','partial','failed','cancelled')",
            name="ck_agent_run_status",
        ),
        CheckConstraint(
            "terminal_code IS NULL OR terminal_code IN "
            "('user_cancelled','disconnected','timed_out','orphaned','execution_failed',"
            "'source_unavailable','authorization_revoked','budget_exceeded','commit_failed','partial_result')",
            name="ck_agent_run_terminal_code",
        ),
        CheckConstraint(
            "(status IN ('failed','cancelled') AND terminal_code IS NOT NULL) OR "
            "(status = 'partial' AND terminal_code = 'partial_result') OR "
            "(status IN ('created','preparing','running','committing','succeeded') AND terminal_code IS NULL)",
            name="ck_agent_run_terminal_state",
        ),
        CheckConstraint(
            "(status IN ('succeeded','partial','failed','cancelled') AND finished_at IS NOT NULL) OR "
            "(status IN ('created','preparing','running','committing') AND finished_at IS NULL)",
            name="ck_agent_run_finished_state",
        ),
        CheckConstraint(
            "(status = 'succeeded' AND committed_turn_id IS NOT NULL AND terminal_code IS NULL) OR "
            "(status = 'partial' AND committed_turn_id IS NOT NULL AND terminal_code = 'partial_result') OR "
            "(status NOT IN ('succeeded','partial') AND committed_turn_id IS NULL)",
            name="ck_agent_run_success_turn",
        ),
        CheckConstraint(
            "expected_history_version >= 0 AND context_config_version > 0 AND "
            "session_config_version > 0 AND session_override_version > 0 AND fence > 0",
            name="ck_agent_run_versions",
        ),
        CheckConstraint("deadline_at > created_at", name="ck_agent_run_deadline"),
        Index(
            "uq_agent_run_one_active_per_session", "session_id", unique=True,
            postgresql_where=text(ACTIVE_STATES_SQL),
            sqlite_where=text(ACTIVE_STATES_SQL),
        ),
        Index("ix_agent_runs_owner_session_created", "owner_id", "session_id", "created_at"),
        Index("ix_agent_runs_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    # Opaque historical provenance only; new Workspace Runs store NULL.
    context_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    submission_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="created")
    terminal_code: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                   default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    context_snapshot_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    context_snapshot_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_history_version: Mapped[int] = mapped_column(Integer, nullable=False)
    context_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    session_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    session_override_version: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_mode_id: Mapped[str] = mapped_column(String(80), nullable=False)
    capability_ids: Mapped[list[str]] = mapped_column(run_json_type, nullable=False)
    search_policy: Mapped[dict[str, bool]] = mapped_column(run_json_type, nullable=False)
    frozen_sources: Mapped[list[dict]] = mapped_column(run_json_type, nullable=False)
    run_input_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    process_instance_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    fence: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    committed_turn_id: Mapped[UUID | None] = mapped_column(Uuid)
    durable_result_digest: Mapped[str | None] = mapped_column(String(64))
    # Usage is a bounded structured ledger: counters plus per-request output reservations.
    usage_counters: Mapped[dict[str, Any]] = mapped_column(run_json_type, nullable=False, default=dict)
