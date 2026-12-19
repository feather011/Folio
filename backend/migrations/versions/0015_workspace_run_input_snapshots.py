"""Add Workspace-owned Session settings and context-independent Run snapshots.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    # Expand only: legacy Context columns/tables remain until migration parity is proven.
    op.add_column("sessions", sa.Column("goal", sa.String(length=4000), nullable=False,
                                         server_default=""))
    op.add_column("sessions", sa.Column("instructions", sa.String(length=12000), nullable=False,
                                         server_default=""))
    op.create_table(
        "run_input_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("basis", json_type, nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("schema_version > 0", name="ck_run_input_snapshot_schema_version"),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_run_input_snapshot_owner_session", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "id", name="uq_run_input_snapshot_session_id"),
        sa.UniqueConstraint("owner_id", "workspace_id", "session_id", "id",
                            name="uq_run_input_snapshot_owner_workspace_session_id"),
    )
    op.create_index("ix_run_input_snapshots_session_created", "run_input_snapshots",
                    ["session_id", "created_at"])
    op.add_column("agent_runs", sa.Column("run_input_snapshot_id", sa.Uuid(), nullable=True))
    op.add_column("session_turns", sa.Column("run_input_snapshot_id", sa.Uuid(), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            "fk_agent_run_input_snapshot", "agent_runs", "run_input_snapshots",
            ["session_id", "run_input_snapshot_id"], ["session_id", "id"], ondelete="CASCADE",
        )
        op.create_foreign_key(
            "fk_session_turn_input_snapshot", "session_turns", "run_input_snapshots",
            ["session_id", "run_input_snapshot_id"], ["session_id", "id"], ondelete="CASCADE",
        )
    else:
        # SQLite cannot add a composite FK without rebuilding a parent table;
        # that rebuild cascaded into existing message rows. Triggers preserve
        # the same-session invariant without rewriting historical children.
        for table in ("agent_runs", "session_turns"):
            trigger = f"trg_{table}_run_input_snapshot_session"
            op.execute(sa.text(
                f"CREATE TRIGGER {trigger}_insert BEFORE INSERT ON {table} "
                "WHEN NEW.run_input_snapshot_id IS NOT NULL AND NOT EXISTS ("
                "SELECT 1 FROM run_input_snapshots s WHERE s.id=NEW.run_input_snapshot_id "
                "AND s.session_id=NEW.session_id) "
                "BEGIN SELECT RAISE(ABORT, 'run input snapshot session mismatch'); END"
            ))
            op.execute(sa.text(
                f"CREATE TRIGGER {trigger}_update BEFORE UPDATE OF session_id, run_input_snapshot_id ON {table} "
                "WHEN NEW.run_input_snapshot_id IS NOT NULL AND NOT EXISTS ("
                "SELECT 1 FROM run_input_snapshots s WHERE s.id=NEW.run_input_snapshot_id "
                "AND s.session_id=NEW.session_id) "
                "BEGIN SELECT RAISE(ABORT, 'run input snapshot session mismatch'); END"
            ))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("fk_session_turn_input_snapshot", "session_turns", type_="foreignkey")
        op.drop_constraint("fk_agent_run_input_snapshot", "agent_runs", type_="foreignkey")
    else:
        for table in ("agent_runs", "session_turns"):
            trigger = f"trg_{table}_run_input_snapshot_session"
            op.execute(sa.text(f"DROP TRIGGER {trigger}_update"))
            op.execute(sa.text(f"DROP TRIGGER {trigger}_insert"))
    op.drop_column("session_turns", "run_input_snapshot_id")
    op.drop_column("agent_runs", "run_input_snapshot_id")
    op.drop_index("ix_run_input_snapshots_session_created", table_name="run_input_snapshots")
    op.drop_table("run_input_snapshots")
    op.drop_column("sessions", "instructions")
    op.drop_column("sessions", "goal")
