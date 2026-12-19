"""Add stable immutable UUID identities to existing Page revisions."""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("page_revisions", sa.Column("revision_id", sa.Uuid(), nullable=True))
    revisions = sa.table(
        "page_revisions",
        sa.column("page_id", sa.Uuid()),
        sa.column("revision", sa.Integer()),
        sa.column("revision_id", sa.Uuid()),
    )
    connection = op.get_bind()
    for page_id, version in connection.execute(sa.select(revisions.c.page_id, revisions.c.revision)):
        connection.execute(
            revisions.update()
            .where(sa.and_(revisions.c.page_id == page_id, revisions.c.revision == version))
            .values(revision_id=uuid4())
        )

    with op.batch_alter_table("page_revisions") as batch:
        batch.alter_column(
            "revision_id", existing_type=sa.Uuid(), nullable=False,
        )
        batch.create_unique_constraint("uq_page_revisions_revision_id", ["revision_id"])


def downgrade() -> None:
    with op.batch_alter_table("page_revisions") as batch:
        batch.drop_constraint("uq_page_revisions_revision_id", type_="unique")
        batch.drop_column("revision_id")
