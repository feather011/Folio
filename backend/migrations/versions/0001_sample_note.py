"""Create the demo note and seed its document."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def block(id: str, kind: str, text: str, **props):
    return {
        "id": id,
        "type": kind,
        "props": props,
        "content": [{"type": "text", "text": text, "styles": {}}],
        "children": [],
    }


def upgrade() -> None:
    notes = op.create_table(
        "demo_notes",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("blocks", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.bulk_insert(
        notes,
        [{
            "id": "sample",
            "title": "Folio 项目启动笔记",
            "version": 1,
            "blocks": [
                block("intro", "paragraph", "Folio 把个人知识库与有明确资料范围的 Agent 工作放在同一个界面。"),
                block("goal", "heading", "第一阶段目标", level=2),
                block("edit", "bulletListItem", "编辑示例笔记并保存，再刷新页面确认内容。"),
                block("ask", "bulletListItem", "请 Agent 读取笔记，查看工具结果与流式回复。"),
                block("tip", "folioCallout", "Agent 读取的是上次保存的版本。", tone="sage"),
            ],
        }],
    )


def downgrade() -> None:
    op.drop_table("demo_notes")
