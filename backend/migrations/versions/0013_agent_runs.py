"""Persist fenced Agent Runs.

Revision ID: 0013
Revises: 0012
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
active = sa.text("status IN ('created','preparing','running','committing')")


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("terminal_code", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("context_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("context_snapshot_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("expected_history_version", sa.Integer(), nullable=False),
        sa.Column("context_config_version", sa.Integer(), nullable=False),
        sa.Column("session_config_version", sa.Integer(), nullable=False),
        sa.Column("session_override_version", sa.Integer(), nullable=False),
        sa.Column("selected_mode_id", sa.String(length=80), nullable=False),
        sa.Column("capability_ids", json_type, nullable=False),
        sa.Column("search_policy", json_type, nullable=False),
        sa.Column("frozen_sources", json_type, nullable=False),
        sa.Column("process_instance_id", sa.Uuid(), nullable=False),
        sa.Column("fence", sa.Integer(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("committed_turn_id", sa.Uuid(), nullable=True),
        sa.Column("durable_result_digest", sa.String(length=64), nullable=True),
        sa.Column("usage_counters", json_type, nullable=False),
        sa.CheckConstraint(
            "status IN ('created','preparing','running','committing','succeeded','failed','cancelled')",
            name="ck_agent_run_status",
        ),
        sa.CheckConstraint(
            "terminal_code IS NULL OR terminal_code IN "
            "('user_cancelled','disconnected','timed_out','orphaned','execution_failed',"
            "'source_unavailable','authorization_revoked','budget_exceeded','commit_failed')",
            name="ck_agent_run_terminal_code",
        ),
        sa.CheckConstraint(
            "(status IN ('failed','cancelled') AND terminal_code IS NOT NULL) OR "
            "(status IN ('created','preparing','running','committing','succeeded') AND terminal_code IS NULL)",
            name="ck_agent_run_terminal_state",
        ),
        sa.CheckConstraint(
            "(status IN ('succeeded','failed','cancelled') AND finished_at IS NOT NULL) OR "
            "(status IN ('created','preparing','running','committing') AND finished_at IS NULL)",
            name="ck_agent_run_finished_state",
        ),
        sa.CheckConstraint(
            "(status = 'succeeded' AND committed_turn_id IS NOT NULL) OR "
            "(status <> 'succeeded' AND committed_turn_id IS NULL)",
            name="ck_agent_run_success_turn",
        ),
        sa.CheckConstraint(
            "expected_history_version >= 0 AND context_config_version > 0 AND "
            "session_config_version > 0 AND session_override_version > 0 AND fence > 0",
            name="ck_agent_run_versions",
        ),
        sa.CheckConstraint("deadline_at > created_at", name="ck_agent_run_deadline"),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_agent_run_owner_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_agent_run_context", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "committed_turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_agent_run_committed_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "session_id", "submission_id", name="uq_agent_run_submission"),
        sa.UniqueConstraint("session_id", "id", name="uq_agent_run_session_id"),
    )
    op.create_index(
        "uq_agent_run_one_active_per_session", "agent_runs", ["session_id"], unique=True,
        postgresql_where=active, sqlite_where=active,
    )
    op.create_index("ix_agent_runs_owner_session_created", "agent_runs", ["owner_id", "session_id", "created_at"])
    op.create_index("ix_agent_runs_lease", "agent_runs", ["status", "lease_expires_at"])


def downgrade() -> None:
    op.drop_index("ix_agent_runs_lease", table_name="agent_runs")
    op.drop_index("ix_agent_runs_owner_session_created", table_name="agent_runs")
    op.drop_index("uq_agent_run_one_active_per_session", table_name="agent_runs")
    op.drop_table("agent_runs")
