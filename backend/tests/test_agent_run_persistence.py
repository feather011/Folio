from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from folio.context_models import ContextRow
from folio.knowledge import build_engine
from folio.run_models import AgentRunRow
from folio.workspaces import WorkspaceRow
from folio.session_models import SessionRow
from tests.db import migrate


def make_run(owner_id, workspace_id, context_id, session_id, *, submission_id=None, status="created"):
    now = datetime.now(UTC)
    return AgentRunRow(
        owner_id=owner_id,
        workspace_id=workspace_id,
        context_id=context_id,
        session_id=session_id,
        submission_id=submission_id or uuid4(),
        status=status,
        terminal_code=None,
        created_at=now,
        deadline_at=now + timedelta(minutes=5),
        context_snapshot_id=uuid4(),
        context_snapshot_fingerprint="a" * 64,
        expected_history_version=0,
        context_config_version=1,
        session_config_version=1,
        session_override_version=1,
        selected_mode_id="research",
        capability_ids=["knowledge.read"],
        search_policy={"keyword": True, "semantic": True},
        frozen_sources=[],
        process_instance_id=uuid4(),
        fence=1,
        lease_expires_at=now + timedelta(seconds=30),
        usage_counters={},
    )


@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_agent_run_schema_constraints_and_downgrade_upgrade(database):
    config = migrate(database, "0016")
    engine = build_engine(database)
    owner, workspace, context, session_id = uuid4(), uuid4(), uuid4(), uuid4()
    submission = uuid4()
    try:
        assert "agent_runs" in inspect(engine).get_table_names()
        columns = {item["name"] for item in inspect(engine).get_columns("agent_runs")}
        assert not columns.intersection({"prompt", "transient_text", "tool_arguments", "tool_result"})
        with Session(engine) as db, db.begin():
            db.add(WorkspaceRow(id=workspace, owner_id=owner, name="isolated", is_default=True))
            db.flush()
            db.add(ContextRow(id=context, workspace_id=workspace, name="ctx", goal="", instructions="",
                              config_version=1))
            db.flush()
            db.add(SessionRow(id=session_id, owner_id=owner, workspace_id=workspace, context_id=context,
                              workspace_owned=False,
                              title=None, title_source="untitled", mode_id="research", config_version=1,
                              override_version=1, history_version=0, next_turn_sequence=1,
                              next_message_sequence=1))
            db.flush()
            db.add(make_run(owner, workspace, context, session_id, submission_id=submission))
        with pytest.raises(IntegrityError):
            with Session(engine) as db, db.begin():
                db.add(make_run(owner, workspace, context, session_id, submission_id=uuid4()))
                db.flush()
        with pytest.raises(IntegrityError):
            with Session(engine) as db, db.begin():
                db.add(make_run(owner, workspace, context, session_id, submission_id=submission))
                db.flush()
        with pytest.raises(IntegrityError):
            with Session(engine) as db, db.begin():
                db.add(make_run(uuid4(), workspace, context, uuid4()))
                db.flush()
        with Session(engine) as db:
            assert len(db.scalars(select(AgentRunRow)).all()) == 1

        config.attributes["database_url"] = database
        from alembic import command
        command.downgrade(config, "0012")
        assert "agent_runs" not in inspect(engine).get_table_names()
        command.upgrade(config, "head")
        assert "agent_runs" in inspect(engine).get_table_names()
    finally:
        engine.dispose()
