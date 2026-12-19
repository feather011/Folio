"""Deployment boundaries missed by direct service tests."""

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from folio.knowledge import build_engine


def test_worker_cli_can_start_and_load_its_dependencies():
    result = subprocess.run(
        [sys.executable, "-m", "folio.retrieval_worker_main", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "--worker-id" in result.stdout


def test_database_exception_does_not_log_bound_note_content():
    engine = build_engine("sqlite://")
    try:
        with engine.begin() as connection, pytest.raises(SQLAlchemyError) as failure:
            connection.execute(text("INSERT INTO missing_table VALUES (:note)"),
                               {"note": "private-synthetic-note"})
        assert "private-synthetic-note" not in str(failure.value)
    finally:
        engine.dispose()
