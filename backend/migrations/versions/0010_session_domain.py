"""Add owner-scoped Session persistence and selective turn history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    # Required as a composite FK target so the database itself enforces the
    # authenticated owner/workspace pair recorded on every Session.
    op.create_index("uq_workspaces_owner_id", "workspaces", ["owner_id", "id"], unique=True)
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(120)),
        sa.Column("title_source", sa.String(16), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("override_version", sa.Integer(), nullable=False),
        sa.Column("history_version", sa.Integer(), nullable=False),
        sa.Column("next_turn_sequence", sa.Integer(), nullable=False),
        sa.Column("next_message_sequence", sa.Integer(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_sessions_workspace_id"),
        sa.UniqueConstraint("owner_id", "workspace_id", "id", name="uq_sessions_owner_workspace_id"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
            name="fk_sessions_context", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id"], ["workspaces.owner_id", "workspaces.id"],
            name="fk_sessions_owner_workspace", ondelete="RESTRICT",
        ),
        sa.CheckConstraint("config_version > 0 AND override_version > 0 AND history_version >= 0",
                           name="ck_sessions_versions"),
        sa.CheckConstraint("title_source IN ('untitled','automatic','manual')", name="ck_sessions_title_source"),
        sa.CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_sessions_mode"),
    )
    op.create_index("ix_sessions_context_activity", "sessions",
                    ["workspace_id", "context_id", "last_activity_at", "id"])

    op.create_table(
        "session_source_selectors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("injection_mode", sa.String(16)),
        sa.Column("selector_version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "id", name="uq_session_source_selector_session_id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"],
                                name="fk_session_source_selectors_session", ondelete="CASCADE"),
        sa.CheckConstraint("purpose IN ('focus_include','focus_exclude')",
                           name="ck_session_source_selector_purpose"),
        sa.CheckConstraint("kind IN ('page','folder')", name="ck_session_source_selector_kind"),
        sa.CheckConstraint(
            "(purpose = 'focus_include' AND injection_mode IN ('full','on_demand')) OR "
            "(purpose = 'focus_exclude' AND injection_mode IS NULL)",
            name="ck_session_source_selector_injection",
        ),
    )
    op.create_index("ix_session_source_selectors_session", "session_source_selectors", ["session_id", "purpose"])

    op.create_table(
        "session_frozen_pages",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("selector_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("title_snapshot", sa.String(120), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "selector_id", "page_id"),
        sa.ForeignKeyConstraint(
            ["session_id", "selector_id"],
            ["session_source_selectors.session_id", "session_source_selectors.id"],
            name="fk_session_frozen_page_selector", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("session_id", "selector_id", "page_id", name="uq_session_frozen_page_selector_page"),
        sa.CheckConstraint("revision_number > 0", name="ck_session_frozen_page_revision_number"),
    )
    op.create_index("ix_session_frozen_pages_page", "session_frozen_pages", ["session_id", "page_id"])

    op.create_table(
        "session_search_overrides",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("scope_mode", sa.String(16)),
        sa.Column("keyword_enabled", sa.Boolean()),
        sa.Column("semantic_enabled", sa.Boolean()),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "mode_id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"],
                                name="fk_session_search_override_session", ondelete="CASCADE"),
        sa.CheckConstraint("mode_id IN ('research','editing','curator')",
                           name="ck_session_search_override_mode"),
        sa.CheckConstraint("scope_mode IS NULL OR scope_mode IN ('workspace','focus','custom','disabled')",
                           name="ck_session_search_override_scope"),
    )
    op.create_index("ix_session_search_overrides_session", "session_search_overrides", ["session_id"])

    op.create_table(
        "session_scope_selectors",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("selector_id", sa.Uuid(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("selector_version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "selector_id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"],
                                name="fk_session_scope_selector_session", ondelete="CASCADE"),
        sa.UniqueConstraint("session_id", "selector_id", name="uq_session_scope_selector_id"),
        sa.CheckConstraint("mode_id IN ('research','editing','curator')",
                           name="ck_session_scope_selector_mode"),
        sa.CheckConstraint("kind IN ('page','folder')", name="ck_session_scope_selector_kind"),
        sa.UniqueConstraint("session_id", "selector_id", "mode_id", name="uq_session_scope_selector_mode"),
    )
    op.create_index("ix_session_scope_selectors_mode", "session_scope_selectors", ["session_id", "mode_id"])

    op.create_table(
        "session_scope_pages",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("selector_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("title_snapshot", sa.String(120), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "selector_id", "page_id"),
        sa.ForeignKeyConstraint(
            ["session_id", "selector_id", "mode_id"],
            ["session_scope_selectors.session_id", "session_scope_selectors.selector_id",
             "session_scope_selectors.mode_id"],
            name="fk_session_scope_page_selector", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("session_id", "selector_id", "page_id", name="uq_session_scope_page_selector_page"),
        sa.CheckConstraint("revision_number > 0", name="ck_session_scope_page_revision_number"),
    )
    op.create_index("ix_session_scope_pages_page", "session_scope_pages", ["session_id", "mode_id", "page_id"])

    op.create_table(
        "session_turns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("turn_sequence", sa.Integer(), nullable=False),
        sa.Column("history_version", sa.Integer(), nullable=False),
        sa.Column("commit_digest", sa.String(64), nullable=False),
        sa.Column("context_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("context_snapshot_fingerprint", sa.String(64), nullable=False),
        sa.Column("context_config_version", sa.Integer(), nullable=False),
        sa.Column("session_config_version", sa.Integer(), nullable=False),
        sa.Column("session_override_version", sa.Integer(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("capability_ids", JSON_TYPE, nullable=False),
        sa.Column("search_policy", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "id", name="uq_session_turn_session_id"),
        sa.UniqueConstraint("session_id", "turn_sequence", name="uq_session_turn_sequence"),
        sa.UniqueConstraint("session_id", "run_id", name="uq_session_turn_run"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], name="fk_session_turn_session",
                                ondelete="CASCADE"),
        sa.CheckConstraint("turn_sequence > 0 AND history_version >= 0 AND context_config_version > 0",
                           name="ck_session_turn_versions"),
    )
    op.create_index("ix_session_turns_session_created", "session_turns", ["session_id", "created_at"])

    op.create_table(
        "session_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("message_sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text()),
        sa.Column("retention_state", sa.String(16), nullable=False),
        sa.Column("retention_class", sa.String(24), nullable=False),
        sa.Column("replay_eligible", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                                name="fk_session_message_turn", ondelete="CASCADE"),
        sa.UniqueConstraint("session_id", "message_sequence", name="uq_session_message_sequence"),
        sa.CheckConstraint("role IN ('user','assistant')", name="ck_session_message_role"),
        sa.CheckConstraint("retention_state IN ('retained','source_bound','omitted')",
                           name="ck_session_message_retention_state"),
        sa.CheckConstraint("retention_class IN ('safe','source_bound','formal_source_body','transient','sensitive','unknown')",
                           name="ck_session_message_retention_class"),
        sa.CheckConstraint(
            "(retention_state = 'omitted' AND content IS NULL) OR "
            "(retention_state = 'retained' AND retention_class = 'safe' AND content IS NOT NULL) OR "
            "(retention_state = 'source_bound' AND retention_class = 'source_bound' AND content IS NOT NULL)",
            name="ck_session_message_content_state",
        ),
        sa.CheckConstraint("replay_eligible = false", name="ck_session_message_not_replayable"),
    )
    op.create_index("ix_session_messages_turn", "session_messages", ["turn_id", "message_sequence"])

    op.create_table(
        "session_message_sources",
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("message_id", "page_id", "revision_id"),
        sa.ForeignKeyConstraint(["message_id"], ["session_messages.id"],
                                name="fk_session_message_source_message", ondelete="CASCADE"),
        sa.UniqueConstraint("message_id", "page_id", "revision_id", name="uq_session_message_source"),
    )
    op.create_index("ix_session_message_sources_page", "session_message_sources", ["page_id", "revision_id"])

    op.create_table(
        "session_turn_sources",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("selector_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "page_id", "revision_id", "origin", "selector_id"),
        sa.ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                                name="fk_session_turn_source_turn", ondelete="CASCADE"),
        sa.UniqueConstraint("session_id", "turn_id", "page_id", "revision_id", "origin", "selector_id",
                            name="uq_session_turn_source"),
        sa.CheckConstraint("origin IN ('session_focus','session_scope')", name="ck_session_turn_source_origin"),
    )
    op.create_index("ix_session_turn_sources_page", "session_turn_sources", ["page_id", "revision_id"])

    op.create_table(
        "session_model_histories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("retention_state", sa.String(16), nullable=False),
        sa.Column("serializer_version", sa.Integer(), nullable=False),
        sa.Column("framework_version", sa.String(32), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.Column("payload_digest", sa.String(64)),
        sa.Column("payload", sa.Text()),
        sa.Column("omission_reason", sa.String(32)),
        sa.Column("replay_eligible", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                                name="fk_session_model_history_turn", ondelete="CASCADE"),
        sa.UniqueConstraint("turn_id", name="uq_session_model_history_turn"),
        sa.CheckConstraint("retention_state IN ('complete','omitted')", name="ck_session_model_history_state"),
        sa.CheckConstraint("message_count >= 0", name="ck_session_model_history_count"),
        sa.CheckConstraint(
            "(retention_state = 'complete' AND payload IS NOT NULL AND payload_digest IS NOT NULL AND message_count > 0) OR "
            "(retention_state = 'omitted' AND payload IS NULL AND payload_digest IS NULL AND message_count = 0)",
            name="ck_session_model_history_payload_state",
        ),
        sa.CheckConstraint("replay_eligible = false", name="ck_session_model_history_not_replayable"),
        sa.CheckConstraint("serializer_version > 0", name="ck_session_model_history_serializer_version"),
    )
    op.create_index("ix_session_model_history_session", "session_model_histories", ["session_id", "turn_id"])


def downgrade() -> None:
    op.drop_index("ix_session_model_history_session", table_name="session_model_histories")
    op.drop_table("session_model_histories")
    op.drop_index("ix_session_turn_sources_page", table_name="session_turn_sources")
    op.drop_table("session_turn_sources")
    op.drop_index("ix_session_message_sources_page", table_name="session_message_sources")
    op.drop_table("session_message_sources")
    op.drop_index("ix_session_messages_turn", table_name="session_messages")
    op.drop_table("session_messages")
    op.drop_index("ix_session_turns_session_created", table_name="session_turns")
    op.drop_table("session_turns")
    op.drop_index("ix_session_scope_pages_page", table_name="session_scope_pages")
    op.drop_table("session_scope_pages")
    op.drop_index("ix_session_scope_selectors_mode", table_name="session_scope_selectors")
    op.drop_table("session_scope_selectors")
    op.drop_index("ix_session_search_overrides_session", table_name="session_search_overrides")
    op.drop_table("session_search_overrides")
    op.drop_index("ix_session_frozen_pages_page", table_name="session_frozen_pages")
    op.drop_table("session_frozen_pages")
    op.drop_index("ix_session_source_selectors_session", table_name="session_source_selectors")
    op.drop_table("session_source_selectors")
    op.drop_index("ix_sessions_context_activity", table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("uq_workspaces_owner_id", table_name="workspaces")
