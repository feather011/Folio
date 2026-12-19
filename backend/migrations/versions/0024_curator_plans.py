"""Persist reviewable Curator plans and per-action outcomes.

Revision ID: 0024
Revises: 0023
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def _json_type():
    return sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")


def upgrade() -> None:
    op.create_table(
        "curation_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("scope_basis", _json_type(), nullable=False),
        sa.Column("basis_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("candidate_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending','partial','completed','rejected','expired')",
                           name="ck_curation_plan_status"),
        sa.CheckConstraint("expires_at > created_at", name="ck_curation_plan_expiry"),
        sa.CheckConstraint("length(basis_fingerprint) = 64 AND length(candidate_fingerprint) = 64",
                           name="ck_curation_plan_fingerprints"),
        sa.ForeignKeyConstraint(["owner_id", "workspace_id", "session_id"],
                                ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
                                name="fk_curation_plan_owner_session", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id", "turn_id"],
                                ["session_turns.session_id", "session_turns.id"],
                                name="fk_curation_plan_turn", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id", "run_id"],
                                ["session_turns.session_id", "session_turns.run_id"],
                                name="fk_curation_plan_run", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "id", name="uq_curation_plan_session_id"),
        sa.UniqueConstraint("session_id", "run_id", name="uq_curation_plan_session_run"),
    )
    op.create_index("ix_curation_plans_session_created", "curation_plans", ["session_id", "created_at"])
    op.create_table(
        "curation_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=24), nullable=False),
        sa.Column("operation", _json_type(), nullable=True),
        sa.Column("target_basis", _json_type(), nullable=True),
        sa.Column("source_basis", _json_type(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result_code", sa.String(length=40), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("action_type IN ('set_tag','move_node','rename_node','proposal_review')",
                           name="ck_curation_action_type"),
        sa.CheckConstraint("status IN ('pending','applied','stale','unavailable','rejected','expired')",
                           name="ck_curation_action_status"),
        sa.CheckConstraint(
            "(status = 'pending' AND operation IS NOT NULL AND target_basis IS NOT NULL) OR "
            "(status <> 'pending' AND operation IS NULL AND target_basis IS NULL)",
            name="ck_curation_action_operation_lifecycle",
        ),
        sa.ForeignKeyConstraint(["plan_id"], ["curation_plans.id"],
                                name="fk_curation_action_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "id", name="uq_curation_action_plan_id"),
    )
    op.create_index("ix_curation_actions_plan_status", "curation_actions", ["plan_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_curation_actions_plan_status", table_name="curation_actions")
    op.drop_table("curation_actions")
    op.drop_index("ix_curation_plans_session_created", table_name="curation_plans")
    op.drop_table("curation_plans")
