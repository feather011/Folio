"""Persistence models for owner-scoped Sessions and their successful history."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKeyConstraint, Index,
    Integer, String, Text, UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

session_json_type = JSON().with_variant(JSONB(), "postgresql")


class SessionRow(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_sessions_workspace_id"),
        UniqueConstraint("owner_id", "workspace_id", "id", name="uq_sessions_owner_workspace_id"),
        ForeignKeyConstraint(
            ["owner_id", "workspace_id"], ["workspaces.owner_id", "workspaces.id"],
            name="fk_sessions_owner_workspace", ondelete="RESTRICT",
        ),
        CheckConstraint("config_version > 0 AND override_version > 0 AND history_version >= 0",
                        name="ck_sessions_versions"),
        CheckConstraint("title_source IN ('untitled','automatic','manual')", name="ck_sessions_title_source"),
        CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_sessions_mode"),
        Index("ix_sessions_workspace_activity", "workspace_id", "last_activity_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    # Sessions belong directly to a Workspace. Context was removed from the
    # active product; this nullable opaque legacy ID is retained only for migration
    # diagnostics and old direct service fixtures. New Sessions always store NULL.
    context_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    workspace_owned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    goal: Mapped[str] = mapped_column(String(4000), nullable=False, default="")
    instructions: Mapped[str] = mapped_column(String(12000), nullable=False, default="")
    title: Mapped[str | None] = mapped_column(String(120))
    title_source: Mapped[str] = mapped_column(String(16), nullable=False, default="untitled")
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Kept as a monotonic settings revision for compatibility with the current
    # Run basis contract; no selector rows are written by the V2 UI.
    override_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    history_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_turn_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    next_message_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mode_id: Mapped[str] = mapped_column(String(16), nullable=False, default="research")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


class RunInputSnapshotRow(Base):
    """Immutable, context-independent execution basis; never stores Page bodies."""

    __tablename__ = "run_input_snapshots"
    __table_args__ = (
        UniqueConstraint("session_id", "id", name="uq_run_input_snapshot_session_id"),
        UniqueConstraint("owner_id", "workspace_id", "session_id", "id",
                         name="uq_run_input_snapshot_owner_workspace_session_id"),
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_run_input_snapshot_owner_session", ondelete="CASCADE",
        ),
        CheckConstraint("schema_version > 0", name="ck_run_input_snapshot_schema_version"),
        Index("ix_run_input_snapshots_session_created", "session_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    basis: Mapped[dict[str, Any]] = mapped_column(session_json_type, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                    default=lambda: datetime.now(UTC))


class SessionSourceSelectorRow(Base):
    __tablename__ = "session_source_selectors"
    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["sessions.id"], name="fk_session_source_selectors_session",
                             ondelete="CASCADE"),
        CheckConstraint("purpose IN ('focus_include','focus_exclude')", name="ck_session_source_selector_purpose"),
        CheckConstraint("kind IN ('page','folder')", name="ck_session_source_selector_kind"),
        CheckConstraint(
            "(purpose = 'focus_include' AND injection_mode IN ('full','on_demand')) OR "
            "(purpose = 'focus_exclude' AND injection_mode IS NULL)",
                        name="ck_session_source_selector_injection"),
        UniqueConstraint("session_id", "id", name="uq_session_source_selector_session_id"),
        Index("ix_session_source_selectors_session", "session_id", "purpose"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    node_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque Knowledge selector.
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    injection_mode: Mapped[str | None] = mapped_column(String(16))
    selector_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SessionFrozenPageRow(Base):
    __tablename__ = "session_frozen_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "selector_id"],
            ["session_source_selectors.session_id", "session_source_selectors.id"],
            name="fk_session_frozen_page_selector", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "selector_id", "page_id", name="uq_session_frozen_page_selector_page"),
        CheckConstraint("revision_number > 0", name="ck_session_frozen_page_revision_number"),
        Index("ix_session_frozen_pages_page", "session_id", "page_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    selector_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)  # Opaque; no FK to Knowledge.
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque; no FK to revisions.
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                    default=lambda: datetime.now(UTC))


class SessionSearchOverrideRow(Base):
    __tablename__ = "session_search_overrides"
    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["sessions.id"], name="fk_session_search_override_session",
                             ondelete="CASCADE"),
        CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_session_search_override_mode"),
        CheckConstraint("scope_mode IS NULL OR scope_mode IN ('workspace','focus','custom','disabled')",
                        name="ck_session_search_override_scope"),
        Index("ix_session_search_overrides_session", "session_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mode_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    scope_mode: Mapped[str | None] = mapped_column(String(16))
    keyword_enabled: Mapped[bool | None] = mapped_column(Boolean)
    semantic_enabled: Mapped[bool | None] = mapped_column(Boolean)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SessionScopeSelectorRow(Base):
    __tablename__ = "session_scope_selectors"
    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["sessions.id"], name="fk_session_scope_selector_session",
                             ondelete="CASCADE"),
        CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_session_scope_selector_mode"),
        CheckConstraint("kind IN ('page','folder')", name="ck_session_scope_selector_kind"),
        UniqueConstraint("session_id", "selector_id", name="uq_session_scope_selector_id"),
        UniqueConstraint("session_id", "selector_id", "mode_id", name="uq_session_scope_selector_mode"),
        Index("ix_session_scope_selectors_mode", "session_id", "mode_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    selector_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    mode_id: Mapped[str] = mapped_column(String(16), nullable=False)
    node_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque Knowledge selector.
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    selector_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SessionScopePageRow(Base):
    __tablename__ = "session_scope_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "selector_id", "mode_id"],
            ["session_scope_selectors.session_id", "session_scope_selectors.selector_id",
             "session_scope_selectors.mode_id"],
            name="fk_session_scope_page_selector", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "selector_id", "page_id", name="uq_session_scope_page_selector_page"),
        CheckConstraint("revision_number > 0", name="ck_session_scope_page_revision_number"),
        Index("ix_session_scope_pages_page", "session_id", "mode_id", "page_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    selector_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque; no Knowledge FK.
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    mode_id: Mapped[str] = mapped_column(String(16), nullable=False)
    title_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                    default=lambda: datetime.now(UTC))


class SessionTurnRow(Base):
    __tablename__ = "session_turns"
    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["sessions.id"], name="fk_session_turn_session", ondelete="CASCADE"),
        UniqueConstraint("session_id", "id", name="uq_session_turn_session_id"),
        UniqueConstraint("session_id", "turn_sequence", name="uq_session_turn_sequence"),
        UniqueConstraint("session_id", "run_id", name="uq_session_turn_run"),
        ForeignKeyConstraint(
            ["session_id", "run_input_snapshot_id"],
            ["run_input_snapshots.session_id", "run_input_snapshots.id"],
            name="fk_session_turn_input_snapshot", ondelete="CASCADE",
        ),
        CheckConstraint("turn_sequence > 0 AND history_version >= 0 AND context_config_version > 0",
                        name="ck_session_turn_versions"),
        Index("ix_session_turns_session_created", "session_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    history_version: Mapped[int] = mapped_column(Integer, nullable=False)
    commit_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    context_snapshot_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque; CTX controls retention.
    run_input_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    context_snapshot_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    context_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    session_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    session_override_version: Mapped[int] = mapped_column(Integer, nullable=False)
    mode_id: Mapped[str] = mapped_column(String(16), nullable=False)
    capability_ids: Mapped[list[str]] = mapped_column(session_json_type, nullable=False)
    search_policy: Mapped[dict[str, Any]] = mapped_column(session_json_type, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


class SessionMessageRow(Base):
    __tablename__ = "session_messages"
    __table_args__ = (
        ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                             name="fk_session_message_turn", ondelete="CASCADE"),
        UniqueConstraint("session_id", "message_sequence", name="uq_session_message_sequence"),
        UniqueConstraint("session_id", "turn_id", "id", name="uq_session_message_turn_id"),
        CheckConstraint("role IN ('user','assistant')", name="ck_session_message_role"),
        CheckConstraint("retention_state IN ('retained','source_bound','omitted')",
                        name="ck_session_message_retention_state"),
        CheckConstraint("retention_class IN ('safe','source_bound','formal_source_body','transient','sensitive','unknown')",
                        name="ck_session_message_retention_class"),
        CheckConstraint(
            "(retention_state = 'omitted' AND content IS NULL) OR "
            "(retention_state = 'retained' AND retention_class = 'safe' AND content IS NOT NULL) OR "
            "(retention_state = 'source_bound' AND retention_class = 'source_bound' AND content IS NOT NULL)",
            name="ck_session_message_content_state",
        ),
        CheckConstraint("replay_eligible = false", name="ck_session_message_not_replayable"),
        Index("ix_session_messages_turn", "turn_id", "message_sequence"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    message_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    retention_state: Mapped[str] = mapped_column(String(16), nullable=False)
    retention_class: Mapped[str] = mapped_column(String(24), nullable=False)
    replay_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


class SessionMessageSourceRow(Base):
    __tablename__ = "session_message_sources"
    __table_args__ = (
        ForeignKeyConstraint(["message_id"], ["session_messages.id"], name="fk_session_message_source_message",
                             ondelete="CASCADE"),
        UniqueConstraint("message_id", "page_id", "revision_id", name="uq_session_message_source"),
        Index("ix_session_message_sources_page", "page_id", "revision_id"),
    )

    message_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)  # Opaque; no Knowledge FK.
    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)


class SessionTurnSourceRow(Base):
    __tablename__ = "session_turn_sources"
    __table_args__ = (
        ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                             name="fk_session_turn_source_turn", ondelete="CASCADE"),
        UniqueConstraint("session_id", "turn_id", "page_id", "revision_id", "origin", "selector_id",
                         name="uq_session_turn_source"),
        CheckConstraint("origin IN ('session_focus','session_scope')", name="ck_session_turn_source_origin"),
        Index("ix_session_turn_sources_page", "page_id", "revision_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    origin: Mapped[str] = mapped_column(String(16), primary_key=True)
    selector_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)


class SessionModelHistoryRow(Base):
    __tablename__ = "session_model_histories"
    __table_args__ = (
        ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                             name="fk_session_model_history_turn", ondelete="CASCADE"),
        UniqueConstraint("turn_id", name="uq_session_model_history_turn"),
        CheckConstraint("retention_state IN ('complete','omitted')", name="ck_session_model_history_state"),
        CheckConstraint("message_count >= 0", name="ck_session_model_history_count"),
        CheckConstraint(
            "(retention_state = 'complete' AND payload IS NOT NULL AND payload_digest IS NOT NULL AND message_count > 0) OR "
            "(retention_state = 'omitted' AND payload IS NULL AND payload_digest IS NULL AND message_count = 0)",
            name="ck_session_model_history_payload_state",
        ),
        CheckConstraint("replay_eligible = false", name="ck_session_model_history_not_replayable"),
        CheckConstraint("serializer_version > 0", name="ck_session_model_history_serializer_version"),
        Index("ix_session_model_history_session", "session_id", "turn_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    retention_state: Mapped[str] = mapped_column(String(16), nullable=False)
    serializer_version: Mapped[int] = mapped_column(Integer, nullable=False)
    framework_version: Mapped[str] = mapped_column(String(32), nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_digest: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[str | None] = mapped_column(Text)
    omission_reason: Mapped[str | None] = mapped_column(String(32))
    replay_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
