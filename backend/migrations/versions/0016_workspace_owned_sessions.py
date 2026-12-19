"""Mark sessions created by the workspace-owned API.

Revision ID: 0016_workspace_owned_sessions
Revises: 0015_workspace_run_input_snapshots
"""

from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing rows remain historical Context sessions. New API-created rows
    # are explicitly marked so admission never reads mutable Context settings.
    op.add_column(
        "sessions",
        sa.Column("workspace_owned", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    sessions = sa.table("sessions", sa.column("workspace_owned", sa.Boolean()))
    op.execute(sessions.update().values(workspace_owned=sa.true()))
    op.create_index("ix_sessions_workspace_owned", "sessions", ["workspace_id", "workspace_owned"])


def downgrade() -> None:
    op.drop_index("ix_sessions_workspace_owned", table_name="sessions")
    op.drop_column("sessions", "workspace_owned")
