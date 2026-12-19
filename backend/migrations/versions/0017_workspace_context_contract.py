"""Contract the retired Context aggregate after Run input snapshot parity.

Revision ID: 0017
Revises: 0016
"""

from datetime import UTC, datetime
from hashlib import sha256
import json
from uuid import UUID, uuid5, NAMESPACE_URL

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot_basis(bind, run):
    snapshots = sa.table(
        "context_snapshots",
        sa.column("id", sa.Uuid()), sa.column("goal_snapshot", sa.String()),
        sa.column("instructions_snapshot", sa.String()), sa.column("schema_version", sa.Integer()),
        sa.column("policies", json_type),
    )
    snapshot = bind.execute(sa.select(snapshots).where(snapshots.c.id == run.context_snapshot_id)).mappings().first()
    if snapshot is None:
        raise RuntimeError(f"Run {run.id} has no historical published Snapshot")
    run_sources = _json_value(run.frozen_sources)
    run_policy = _json_value(run.search_policy)
    capabilities = _json_value(run.capability_ids)
    # Preserve only the immutable values captured on the Run. The current
    # Context configuration is deliberately never consulted as a fallback.
    basis = {
        "schema_version": 1,
        "historical_context": {
            "context_id": str(run.context_id) if run.context_id else None,
            "snapshot_id": str(run.context_snapshot_id),
            "snapshot_fingerprint": run.context_snapshot_fingerprint,
            "snapshot_schema_version": snapshot["schema_version"],
            "configuration_complete": bool(snapshot["goal_snapshot"] is not None
                                            and snapshot["instructions_snapshot"] is not None),
        },
        "session_goal": snapshot["goal_snapshot"] or "",
        "session_instructions": snapshot["instructions_snapshot"] or "",
        "session_config_version": run.session_config_version,
        "mode_id": run.selected_mode_id,
        "capability_ids": capabilities,
        "search_policy": run_policy,
        "sources": run_sources,
    }
    return basis


def _materialize_run_inputs(bind):
    sessions = sa.table(
        "sessions", sa.column("id", sa.Uuid()), sa.column("workspace_id", sa.Uuid()),
        sa.column("owner_id", sa.Uuid()), sa.column("context_id", sa.Uuid()),
        sa.column("goal", sa.String()), sa.column("instructions", sa.String()),
        sa.column("workspace_owned", sa.Boolean()),
    )
    contexts = sa.table(
        "contexts", sa.column("id", sa.Uuid()), sa.column("workspace_id", sa.Uuid()),
    )
    current = sa.table(
        "context_current_snapshots", sa.column("context_id", sa.Uuid()),
        sa.column("snapshot_id", sa.Uuid()),
    )
    snapshots = sa.table(
        "context_snapshots", sa.column("id", sa.Uuid()), sa.column("context_id", sa.Uuid()),
        sa.column("goal_snapshot", sa.String()), sa.column("instructions_snapshot", sa.String()),
    )
    # Goal/Instructions are copied only from a published immutable Snapshot.
    # Incomplete legacy snapshots remain incomplete; current mutable config is not substituted.
    for session in bind.execute(sa.select(sessions)).mappings():
        context = bind.execute(sa.select(contexts).where(
            contexts.c.id == session.context_id,
            contexts.c.workspace_id == session.workspace_id,
        )).mappings().first() if session.context_id else None
        published = bind.execute(sa.select(snapshots).join(
            current, current.c.snapshot_id == snapshots.c.id,
        ).where(current.c.context_id == session.context_id)).mappings().first() if context else None
        if published and published["goal_snapshot"] is not None and published["instructions_snapshot"] is not None:
            bind.execute(sessions.update().where(sessions.c.id == session.id).values(
                goal=published["goal_snapshot"], instructions=published["instructions_snapshot"],
            ))

    runs = sa.table(
        "agent_runs", sa.column("id", sa.Uuid()), sa.column("owner_id", sa.Uuid()),
        sa.column("workspace_id", sa.Uuid()), sa.column("session_id", sa.Uuid()),
        sa.column("context_id", sa.Uuid()), sa.column("context_snapshot_id", sa.Uuid()),
        sa.column("context_snapshot_fingerprint", sa.String()),
        sa.column("session_config_version", sa.Integer()), sa.column("selected_mode_id", sa.String()),
        sa.column("capability_ids", json_type), sa.column("search_policy", json_type),
        sa.column("frozen_sources", json_type), sa.column("run_input_snapshot_id", sa.Uuid()),
        sa.column("status", sa.String()),
    )
    turns = sa.table(
        "session_turns", sa.column("id", sa.Uuid()), sa.column("session_id", sa.Uuid()),
        sa.column("run_id", sa.Uuid()), sa.column("run_input_snapshot_id", sa.Uuid()),
    )
    inputs = sa.table(
        "run_input_snapshots", sa.column("id", sa.Uuid()), sa.column("owner_id", sa.Uuid()),
        sa.column("workspace_id", sa.Uuid()), sa.column("session_id", sa.Uuid()),
        sa.column("schema_version", sa.Integer()), sa.column("basis", json_type),
        sa.column("fingerprint", sa.String()), sa.column("created_at", sa.DateTime(timezone=True)),
    )

    active = bind.execute(sa.select(runs.c.id).where(
        runs.c.status.in_(("created", "preparing", "running", "committing")),
    ).limit(1)).first()
    if active:
        raise RuntimeError("Context contract migration requires all Agent Runs to be terminal")

    for run in bind.execute(sa.select(runs).order_by(runs.c.created_at if hasattr(runs.c, "created_at") else runs.c.id)).mappings():
        snapshot_id = run.run_input_snapshot_id
        existing = bind.execute(sa.select(inputs.c.id, inputs.c.session_id).where(inputs.c.id == snapshot_id)).first() \
            if snapshot_id else None
        if existing:
            if existing.session_id != run.session_id:
                raise RuntimeError(f"Run {run.id} references another Session's RunInputSnapshot")
        else:
            identity = uuid5(NAMESPACE_URL, f"folio-v2-run-input:{run.id}")
            basis = _snapshot_basis(bind, run)
            canonical = _stable_json(basis)
            session = bind.execute(sa.select(sessions).where(sessions.c.id == run.session_id)).mappings().first()
            if session is None or session.owner_id != run.owner_id or session.workspace_id != run.workspace_id:
                raise RuntimeError(f"Run {run.id} has invalid Session ownership")
            bind.execute(inputs.insert().values(
                id=identity, owner_id=run.owner_id, workspace_id=run.workspace_id,
                session_id=run.session_id, schema_version=1, basis=basis,
                fingerprint=sha256(canonical.encode("utf-8")).hexdigest(),
                created_at=datetime.now(UTC),
            ))
            bind.execute(runs.update().where(runs.c.id == run.id).values(run_input_snapshot_id=identity))
            snapshot_id = identity
        for turn in bind.execute(sa.select(turns).where(turns.c.run_id == run.id)).mappings():
            if turn.session_id != run.session_id:
                raise RuntimeError(f"Turn {turn.id} belongs to another Session than Run {run.id}")
            if turn.run_input_snapshot_id not in (None, snapshot_id):
                raise RuntimeError(f"Turn {turn.id} references a conflicting RunInputSnapshot")
            bind.execute(turns.update().where(turns.c.id == turn.id).values(run_input_snapshot_id=snapshot_id))

    missing_turn = bind.execute(sa.select(turns.c.id).where(turns.c.run_input_snapshot_id.is_(None)).limit(1)).first()
    missing_run = bind.execute(sa.select(runs.c.id).where(runs.c.run_input_snapshot_id.is_(None)).limit(1)).first()
    if missing_turn or missing_run:
        raise RuntimeError("Historical Run/Turn input parity is incomplete")

    # Historical Sessions no longer read the selector tables below. Their
    # effective source basis has already been captured per Run above, so every
    # surviving Session now follows the Workspace-owned read/write path.
    bind.execute(sessions.update().values(workspace_owned=True))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite cannot drop/recreate a referenced parent table with FK
        # enforcement enabled: rebuilding `sessions` would cascade-delete its
        # Run, Turn, and transcript children. Alembic's SQLite engine is
        # disposed after the migration command, so turn FK enforcement off on
        # this migration connection only, then explicitly verify all FKs before
        # returning. A fresh application connection enables them again.
        bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
        if bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 0:
            raise RuntimeError("SQLite Context contract migration requires FK checks disabled during table rebuild")
    _materialize_run_inputs(bind)

    # Remove the legacy foreign-key edge while retaining opaque IDs on old
    # records for audit/migration diagnostics. New Workspace records store NULL.
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sessions", recreate="always") as batch:
            batch.drop_constraint("fk_sessions_context", type_="foreignkey")
            batch.drop_index("ix_sessions_context_activity")
            batch.alter_column("context_id", existing_type=sa.Uuid(), nullable=True)
        with op.batch_alter_table("agent_runs", recreate="always") as batch:
            batch.drop_constraint("fk_agent_run_context", type_="foreignkey")
            batch.alter_column("context_id", existing_type=sa.Uuid(), nullable=True)
        # SQLite table rebuilds remove triggers. Restore the 0015 composite
        # RunInputSnapshot/session invariant after rebuilding agent_runs.
        op.execute(sa.text(
            "CREATE TRIGGER trg_agent_runs_run_input_snapshot_session_insert BEFORE INSERT ON agent_runs "
            "WHEN NEW.run_input_snapshot_id IS NOT NULL AND NOT EXISTS ("
            "SELECT 1 FROM run_input_snapshots s WHERE s.id=NEW.run_input_snapshot_id "
            "AND s.session_id=NEW.session_id) "
            "BEGIN SELECT RAISE(ABORT, 'run input snapshot session mismatch'); END"
        ))
        op.execute(sa.text(
            "CREATE TRIGGER trg_agent_runs_run_input_snapshot_session_update BEFORE UPDATE OF "
            "session_id, run_input_snapshot_id ON agent_runs "
            "WHEN NEW.run_input_snapshot_id IS NOT NULL AND NOT EXISTS ("
            "SELECT 1 FROM run_input_snapshots s WHERE s.id=NEW.run_input_snapshot_id "
            "AND s.session_id=NEW.session_id) "
            "BEGIN SELECT RAISE(ABORT, 'run input snapshot session mismatch'); END"
        ))
    else:
        op.drop_constraint("fk_sessions_context", "sessions", type_="foreignkey")
        op.drop_index("ix_sessions_context_activity", table_name="sessions")
        op.alter_column("sessions", "context_id", existing_type=sa.Uuid(), nullable=True)
        op.drop_constraint("fk_agent_run_context", "agent_runs", type_="foreignkey")
        op.alter_column("agent_runs", "context_id", existing_type=sa.Uuid(), nullable=True)

    # Old Session selectors and Context snapshots have already been copied into
    # immutable per-Run inputs by the offline migration/parity checks.
    for table in (
        "session_scope_pages", "session_scope_selectors", "session_search_overrides",
        "session_frozen_pages", "session_source_selectors",
        "context_current_snapshots", "context_snapshot_scope_pages", "context_snapshot_focus",
        "context_snapshot_pages", "context_snapshots", "context_scope_sources",
        "context_search_policies", "context_focus_sources", "contexts",
    ):
        op.drop_table(table)

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sessions") as batch:
            batch.create_index("ix_sessions_workspace_activity", ["workspace_id", "last_activity_at", "id"])
    else:
        op.create_index("ix_sessions_workspace_activity", "sessions", ["workspace_id", "last_activity_at", "id"])

    if bind.dialect.name == "sqlite":
        violations = bind.exec_driver_sql("PRAGMA foreign_key_check").all()
        if violations:
            raise RuntimeError(f"SQLite Context contract migration created foreign-key violations: {violations[:5]}")


def downgrade() -> None:
    raise RuntimeError("Context contract cleanup is destructive; restore from the pre-cutover backup")
