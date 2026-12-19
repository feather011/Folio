"""Synthetic pre-0017 Context-bound Session fixture for migration/E2E proof."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from sqlalchemy.orm import Session

from folio.context_models import ContextCurrentSnapshotRow, ContextRow, ContextSnapshotRow
from folio.run_models import AgentRunRow
from folio.session_models import SessionMessageRow, SessionRow, SessionTurnRow
from folio.workspaces import WorkspaceService


def seed_legacy_context_session(engine, owner_id):
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    context_id, published_snapshot_id = uuid4(), uuid4()
    session_id, run_id, turn_id = uuid4(), uuid4(), uuid4()
    created_at = datetime.now(UTC)
    fingerprint = sha256(b"legacy-run-basis").hexdigest()
    policy = {"modes": {"research": {"keyword_enabled": True, "semantic_enabled": True}}}
    sources = [{"page_id": str(uuid4()), "revision_id": str(uuid4()), "origin": "context"}]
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
            search_policy=policy, frozen_sources=sources, run_input_snapshot_id=None,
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
    return workspace, session_id
