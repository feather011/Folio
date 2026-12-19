from alembic import command
from alembic.script import ScriptDirectory
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.context_models import ContextCurrentSnapshotRow, ContextRow, ContextSnapshotRow
from folio.run_models import AgentRunRow
from folio.session_models import RunInputSnapshotRow, SessionMessageRow, SessionRow, SessionTurnRow
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate


def assert_database_is_at_single_migration_head(engine, config):
    # The migration under test is 0017; later schema-only revisions must still
    # leave the upgraded database at the repository's one current head.
    expected_head = ScriptDirectory.from_config(config).get_current_head()
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == expected_head


def test_workspace_run_input_expansion_migrates_sqlite_and_postgres(database):
    config = migrate(database)
    engine = create_engine(database)
    try:
        inspector = inspect(engine)
        assert {"sessions", "agent_runs", "session_turns", "run_input_snapshots"} <= set(inspector.get_table_names())
        assert {column["name"] for column in inspector.get_columns("sessions")} >= {"goal", "instructions"}
        assert {column["name"] for column in inspector.get_columns("agent_runs")} >= {"run_input_snapshot_id"}
        assert {column["name"] for column in inspector.get_columns("session_turns")} >= {"run_input_snapshot_id"}
        assert any(fk["name"] == "fk_run_input_snapshot_owner_session"
                   for fk in inspector.get_foreign_keys("run_input_snapshots"))
        if engine.dialect.name == "postgresql":
            assert any(fk["name"] == "fk_agent_run_input_snapshot"
                       for fk in inspector.get_foreign_keys("agent_runs"))
            assert any(fk["name"] == "fk_session_turn_input_snapshot"
                       for fk in inspector.get_foreign_keys("session_turns"))
        else:
            with engine.connect() as connection:
                trigger_names = set(connection.execute(text(
                    "SELECT name FROM sqlite_master WHERE type='trigger'")).scalars())
            assert "trg_agent_runs_run_input_snapshot_session_insert" in trigger_names
            assert "trg_session_turns_run_input_snapshot_session_insert" in trigger_names
        assert_database_is_at_single_migration_head(engine, config)
        assert not ({
            "contexts", "context_snapshots", "context_current_snapshots", "context_focus_sources",
            "context_scope_sources", "context_search_policies", "session_source_selectors",
            "session_frozen_pages", "session_search_overrides", "session_scope_selectors",
            "session_scope_pages",
        } & set(inspector.get_table_names()))
    finally:
        engine.dispose()


def test_context_contract_migration_preserves_legacy_session_history(database):
    """Seed genuine pre-contract Context/Session/Run/Turn rows before 0017."""
    migrate(database, "0016")
    engine = create_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    context_id, published_snapshot_id = uuid4(), uuid4()
    session_id, run_id, turn_id = uuid4(), uuid4(), uuid4()
    created_at = datetime.now(UTC)
    fingerprint = sha256(b"legacy-run-basis").hexdigest()
    policy = {"modes": {"research": {"keyword_enabled": True, "semantic_enabled": True}}}
    frozen_sources = [{"page_id": str(uuid4()), "revision_id": str(uuid4()), "origin": "context"}]
    try:
        with Session(engine) as db, db.begin():
            db.add(ContextRow(
                id=context_id, workspace_id=workspace.id, name="Legacy Context",
                goal="mutable current goal", instructions="mutable current instructions", config_version=3,
            ))
            db.flush()
            db.add(ContextSnapshotRow(
                id=published_snapshot_id, workspace_id=workspace.id, context_id=context_id,
                config_version=2, fingerprint=sha256(b"published").hexdigest(), schema_version=2,
                status="current", policies=policy, goal_snapshot="published goal",
                instructions_snapshot="published instructions", created_at=created_at,
            ))
            db.flush()
            db.add(ContextCurrentSnapshotRow(
                workspace_id=workspace.id, context_id=context_id, snapshot_id=published_snapshot_id,
            ))
            db.add(SessionRow(
                id=session_id, owner_id=owner_id, workspace_id=workspace.id, context_id=context_id,
                workspace_owned=False, goal="stale session goal", instructions="stale session instructions",
                title="Migrated Session", title_source="manual", config_version=3, override_version=2,
                history_version=1, next_turn_sequence=2, next_message_sequence=3, mode_id="research",
                created_at=created_at, updated_at=created_at, last_activity_at=created_at,
            ))
            db.flush()
            db.add(SessionTurnRow(
                id=turn_id, session_id=session_id, run_id=run_id, turn_sequence=1, history_version=1,
                commit_digest=sha256(b"turn").hexdigest(), context_snapshot_id=published_snapshot_id,
                run_input_snapshot_id=None, context_snapshot_fingerprint=fingerprint,
                context_config_version=2, session_config_version=3, session_override_version=2,
                mode_id="research", capability_ids=["browse_knowledge_tree"],
                search_policy=policy, created_at=created_at,
            ))
            db.flush()
            db.add(AgentRunRow(
                id=run_id, owner_id=owner_id, workspace_id=workspace.id, context_id=context_id,
                session_id=session_id, submission_id=uuid4(), status="succeeded", terminal_code=None,
                created_at=created_at, started_at=created_at, finished_at=created_at,
                deadline_at=created_at + timedelta(minutes=5), context_snapshot_id=published_snapshot_id,
                context_snapshot_fingerprint=fingerprint, expected_history_version=0,
                context_config_version=2, session_config_version=3, session_override_version=2,
                selected_mode_id="research", capability_ids=["browse_knowledge_tree"],
                search_policy=policy, frozen_sources=frozen_sources, run_input_snapshot_id=None,
                process_instance_id=uuid4(), fence=1, lease_expires_at=created_at,
                heartbeat_at=created_at, committed_turn_id=turn_id,
                durable_result_digest=sha256(b"result").hexdigest(), usage_counters={},
            ))
            db.add_all((
                SessionMessageRow(
                    session_id=session_id, turn_id=turn_id, message_sequence=1, role="user",
                    content="迁移前的问题", retention_state="retained", retention_class="safe",
                    replay_eligible=False, created_at=created_at,
                ),
                SessionMessageRow(
                    session_id=session_id, turn_id=turn_id, message_sequence=2, role="assistant",
                    content="迁移前的回答", retention_state="retained", retention_class="safe",
                    replay_eligible=False, created_at=created_at,
                ),
            ))

        config = migrate(database, "head")
        with Session(engine) as db:
            migrated_session = db.get(SessionRow, session_id)
            assert migrated_session is not None
            assert migrated_session.workspace_owned is True
            assert migrated_session.goal == "published goal"
            assert migrated_session.instructions == "published instructions"
            run = db.get(AgentRunRow, run_id)
            assert run is not None and run.context_id == context_id
            run_input = db.get(RunInputSnapshotRow, run.run_input_snapshot_id)
            assert run_input is not None and run_input.session_id == session_id
            assert run_input.basis["sources"] == frozen_sources
            turn = db.get(SessionTurnRow, turn_id)
            assert turn is not None and turn.run_input_snapshot_id == run.run_input_snapshot_id
            assert [row.content for row in db.scalars(select(SessionMessageRow).where(
                SessionMessageRow.session_id == session_id,
            ).order_by(SessionMessageRow.message_sequence))] == ["迁移前的问题", "迁移前的回答"]
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == \
                ScriptDirectory.from_config(config).get_current_head()
        history = SessionApplicationService(engine).history(
            ActorIdentity(owner_id=owner_id, workspace_id=workspace.id), None, session_id,
        )
        assert [message.content for message in history.messages] == ["迁移前的问题", "迁移前的回答"]
    finally:
        engine.dispose()
