"""Idempotency bindings for explicit user-created Research report Pages."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base


class ResearchReportSaveRow(Base):
    __tablename__ = "research_report_saves"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_research_report_save_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "source_turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_research_report_save_turn", ondelete="CASCADE",
        ),
        UniqueConstraint("owner_id", "workspace_id", "session_id", "request_id",
                         name="uq_research_report_save_request"),
        Index("ix_research_report_save_page", "workspace_id", "created_page_id"),
        # created_page_id is intentionally opaque and has no Knowledge FK: deleting a
        # saved Page must leave the idempotency tombstone so retries cannot recreate it.
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    destination_folder_id: Mapped[UUID | None] = mapped_column(Uuid)
    source_dependency_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_page_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC),
    )
