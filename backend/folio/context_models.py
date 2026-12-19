"""SQLAlchemy persistence models for reusable Context configuration and manifests."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Integer, String, UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

json_type = JSON().with_variant(JSONB(), "postgresql")


class ContextRow(Base):
    __tablename__ = "contexts"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_context_workspace_id"),
        ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_context_workspace"),
        Index("ix_contexts_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    goal: Mapped[str] = mapped_column(String(4000), nullable=False, default="")
    instructions: Mapped[str] = mapped_column(String(12000), nullable=False, default="")
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


class ContextFocusSourceRow(Base):
    __tablename__ = "context_focus_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_context_focus_context", ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('page','folder')", name="ck_context_focus_kind"),
        CheckConstraint("injection_mode IN ('full','on_demand')", name="ck_context_focus_mode"),
        Index("ix_context_focus_context", "workspace_id", "context_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    context_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    node_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    injection_mode: Mapped[str] = mapped_column(String(16), nullable=False)


class ContextSearchPolicyRow(Base):
    __tablename__ = "context_search_policies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_context_policy_context", ondelete="CASCADE",
        ),
        CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_context_policy_mode"),
        CheckConstraint("scope_mode IN ('workspace','focus','custom','disabled')", name="ck_context_policy_scope"),
        Index("ix_context_policy_context", "workspace_id", "context_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    context_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mode_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    scope_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    keyword_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    semantic_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class ContextScopeSourceRow(Base):
    __tablename__ = "context_scope_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "context_id", "mode_id"],
            ["context_search_policies.workspace_id", "context_search_policies.context_id", "context_search_policies.mode_id"],
            name="fk_context_scope_policy", ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('page','folder')", name="ck_context_scope_kind"),
        Index("ix_context_scope_policy", "workspace_id", "context_id", "mode_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    context_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mode_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    node_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)


class ContextSnapshotRow(Base):
    __tablename__ = "context_snapshots"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_context_snapshot_workspace_id"),
        UniqueConstraint("workspace_id", "context_id", "id", name="uq_context_snapshot_context_id"),
        UniqueConstraint("workspace_id", "context_id", "fingerprint", name="uq_context_snapshot_fingerprint"),
        ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_context_snapshot_context", ondelete="CASCADE",
        ),
        CheckConstraint("status IN ('current','superseded')", name="ck_context_snapshot_status"),
        CheckConstraint("config_version > 0 AND schema_version > 0", name="ck_context_snapshot_versions"),
        Index("ix_context_snapshots_context_status", "workspace_id", "context_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    context_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="current")
    policies: Mapped[dict[str, Any]] = mapped_column(json_type, nullable=False, default=dict)
    # Nullable only for legacy immutable snapshots whose original values were never stored.
    goal_snapshot: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    instructions_snapshot: Mapped[str | None] = mapped_column(String(12000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


class ContextCurrentSnapshotRow(Base):
    __tablename__ = "context_current_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_context_current_context", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "context_id", "snapshot_id"],
            ["context_snapshots.workspace_id", "context_snapshots.context_id", "context_snapshots.id"],
            name="fk_context_current_snapshot", ondelete="RESTRICT",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    context_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class ContextSnapshotPageRow(Base):
    __tablename__ = "context_snapshot_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "snapshot_id"], ["context_snapshots.workspace_id", "context_snapshots.id"],
            name="fk_context_snapshot_page_snapshot", ondelete="CASCADE",
        ),
        Index("ix_context_snapshot_pages_page", "page_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque; intentionally no Knowledge FK.
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)


class ContextSnapshotFocusRow(Base):
    __tablename__ = "context_snapshot_focus"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "page_id"], ["context_snapshot_pages.snapshot_id", "context_snapshot_pages.page_id"],
            name="fk_context_snapshot_focus_page", ondelete="CASCADE",
        ),
        CheckConstraint("injection_mode IN ('full','on_demand')", name="ck_context_snapshot_focus_mode"),
    )

    snapshot_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    injection_mode: Mapped[str] = mapped_column(String(16), nullable=False)


class ContextSnapshotScopePageRow(Base):
    __tablename__ = "context_snapshot_scope_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "page_id"], ["context_snapshot_pages.snapshot_id", "context_snapshot_pages.page_id"],
            name="fk_context_snapshot_scope_page", ondelete="CASCADE",
        ),
        CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_context_snapshot_scope_mode"),
        Index("ix_context_snapshot_scope_mode", "snapshot_id", "mode_id"),
    )

    snapshot_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mode_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
