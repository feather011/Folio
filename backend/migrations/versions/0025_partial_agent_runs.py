"""Allow atomically persisted, explicitly partial Agent outcomes.

Revision ID: 0025
Revises: 0024
"""

from alembic import op
import sqlalchemy as sa

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def _replace_constraints(*, downgrade: bool = False) -> None:
    status_values = "'created','preparing','running','committing','succeeded','failed','cancelled'"
    terminal_values = (
        "'user_cancelled','disconnected','timed_out','orphaned','execution_failed',"
        "'source_unavailable','authorization_revoked','budget_exceeded','commit_failed'"
    )
    state_clause = (
        "(status IN ('failed','cancelled') AND terminal_code IS NOT NULL) OR "
        "(status IN ('created','preparing','running','committing','succeeded') AND terminal_code IS NULL)"
    )
    finished_clause = (
        "(status IN ('succeeded','failed','cancelled') AND finished_at IS NOT NULL) OR "
        "(status IN ('created','preparing','running','committing') AND finished_at IS NULL)"
    )
    turn_clause = (
        "(status = 'succeeded' AND committed_turn_id IS NOT NULL AND terminal_code IS NULL) OR "
        "(status <> 'succeeded' AND committed_turn_id IS NULL)"
    )
    if not downgrade:
        status_values = status_values.replace("'succeeded','failed'", "'succeeded','partial','failed'")
        terminal_values = terminal_values + ",'partial_result'"
        state_clause = (
            "(status IN ('failed','cancelled') AND terminal_code IS NOT NULL) OR "
            "(status = 'partial' AND terminal_code = 'partial_result') OR "
            "(status IN ('created','preparing','running','committing','succeeded') AND terminal_code IS NULL)"
        )
        finished_clause = (
            "(status IN ('succeeded','partial','failed','cancelled') AND finished_at IS NOT NULL) OR "
            "(status IN ('created','preparing','running','committing') AND finished_at IS NULL)"
        )
        turn_clause = (
            "(status = 'succeeded' AND committed_turn_id IS NOT NULL AND terminal_code IS NULL) OR "
            "(status = 'partial' AND committed_turn_id IS NOT NULL AND terminal_code = 'partial_result') OR "
            "(status NOT IN ('succeeded','partial') AND committed_turn_id IS NULL)"
        )
    with op.batch_alter_table("agent_runs") as batch:
        for name in (
            "ck_agent_run_status", "ck_agent_run_terminal_code", "ck_agent_run_terminal_state",
            "ck_agent_run_finished_state", "ck_agent_run_success_turn",
        ):
            batch.drop_constraint(name, type_="check")
        batch.create_check_constraint("ck_agent_run_status", f"status IN ({status_values})")
        batch.create_check_constraint("ck_agent_run_terminal_code", f"terminal_code IS NULL OR terminal_code IN ({terminal_values})")
        batch.create_check_constraint("ck_agent_run_terminal_state", state_clause)
        batch.create_check_constraint("ck_agent_run_finished_state", finished_clause)
        batch.create_check_constraint("ck_agent_run_success_turn", turn_clause)


def _restore_sqlite_run_snapshot_triggers() -> None:
    # SQLite rebuilds agent_runs for check changes; restore 0017's composite guard.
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


def upgrade() -> None:
    _replace_constraints()
    if op.get_bind().dialect.name == "sqlite":
        _restore_sqlite_run_snapshot_triggers()


def downgrade() -> None:
    partial_count = op.get_bind().scalar(sa.text("SELECT count(*) FROM agent_runs WHERE status='partial'"))
    if partial_count:
        raise RuntimeError("Cannot downgrade while partial Agent Runs retain committed review artifacts.")
    _replace_constraints(downgrade=True)
    if op.get_bind().dialect.name == "sqlite":
        _restore_sqlite_run_snapshot_triggers()
