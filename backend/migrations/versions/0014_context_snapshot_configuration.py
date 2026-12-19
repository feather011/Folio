"""Freeze Context goal and instructions in published snapshots.

Revision ID: 0014
Revises: 0013
"""

from alembic import op
import sqlalchemy as sa


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable by design: legacy values cannot be reconstructed from mutable Context rows.
    op.add_column("context_snapshots", sa.Column("goal_snapshot", sa.String(length=4000), nullable=True))
    op.add_column("context_snapshots", sa.Column("instructions_snapshot", sa.String(length=12000), nullable=True))


def downgrade() -> None:
    op.drop_column("context_snapshots", "instructions_snapshot")
    op.drop_column("context_snapshots", "goal_snapshot")
