"""Persistence for explicitly confirmed new-Page drafts produced by Editing Runs."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index, String,
    UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

draft_json_type = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class EditingPageDraftRow(Base):
    """Run-bound content that is not Knowledge until a user confirms creation.

    Page and source identities intentionally have no Knowledge foreign keys so that
    a draft or tombstone never blocks Page deletion. Their availability is checked
    again in the owning Workspace transaction before preview or creation.
    """

    __tablename__ = "editing_page_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_editing_page_draft_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "run_id"], ["agent_runs.session_id", "agent_runs.id"],
            name="fk_editing_page_draft_run", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_editing_page_draft_turn", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "run_id", name="uq_editing_page_draft_run"),
        UniqueConstraint("owner_id", "workspace_id", "session_id", "request_id",
                         name="uq_editing_page_draft_request"),
        CheckConstraint("status IN ('pending','cancelled','created','expired')",
                        name="ck_editing_page_draft_status"),
        CheckConstraint(
            "(status = 'pending' AND title IS NOT NULL AND blocks IS NOT NULL AND source_refs IS NOT NULL "
            "AND content_cleared_at IS NULL) OR "
            "(status <> 'pending' AND title IS NULL AND blocks IS NULL AND source_refs IS NULL "
            "AND content_cleared_at IS NOT NULL)",
            name="ck_editing_page_draft_content_lifecycle",
        ),
        CheckConstraint(
            "(request_id IS NULL AND request_fingerprint IS NULL) OR "
            "(request_id IS NOT NULL AND request_fingerprint IS NOT NULL)",
            name="ck_editing_page_draft_request_binding",
        ),
        CheckConstraint("status <> 'created' OR created_page_id IS NOT NULL",
                        name="ck_editing_page_draft_created_page"),
        Index("ix_editing_page_drafts_session_status_expiry", "session_id", "status", "expires_at"),
        Index("ix_editing_page_drafts_created_page", "workspace_id", "created_page_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    title: Mapped[str | None] = mapped_column(String(120))
    blocks: Mapped[list[dict] | None] = mapped_column(draft_json_type)
    source_refs: Mapped[dict[str, Any] | None] = mapped_column(draft_json_type)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    request_id: Mapped[UUID | None] = mapped_column(Uuid)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    destination_folder_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_page_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                   default=lambda: datetime.now(UTC))
    content_cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
