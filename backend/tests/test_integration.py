import json

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from folio.knowledge import KnowledgeService
from folio.main import create_app
from tests.db import migrate


def test_edit_reload_and_agent_stream(database):
    migrate(database)
    with TestClient(create_app(database, "mock")) as client:
        assert client.get("/api/health").json() == {
            "status": "ok", "agent_mode": "mock", "database": make_url(database).get_backend_name(),
        }
        note = client.get("/api/notes/sample").json()
        note["blocks"][0]["content"][0]["text"] = "数据库中的新段落"
        edit = {"blocks": note["blocks"], "version": note["version"]}
        saved = client.put("/api/notes/sample", json=edit)
        assert saved.status_code == 200
        assert saved.json()["version"] == note["version"] + 1
        assert client.put("/api/notes/sample", json=edit).status_code == 409
        assert client.put("/api/notes/sample", json={"blocks": [{}], "version": 2}).status_code == 422

    with TestClient(create_app(database, "mock")) as client:
        assert client.get("/api/notes/sample").json() == saved.json()
        response = client.post("/api/agent/stream", json={"prompt": "读取示例笔记"})
        assert response.headers["content-type"].startswith("application/x-ndjson")
        events = [json.loads(line) for line in response.text.splitlines()]
        assert [event["type"] for event in events[:2]] == ["tool-started", "tool-completed"]
        assert events[-1]["type"] == "run-completed"
        assert all(event["schema_version"] == 1 for event in events)
        assert len({event["run_id"] for event in events}) == 1
        assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
        assert events[0]["payload"]["name"] == "read_sample_note"
        assert events[0]["payload"]["call_id"] == events[1]["payload"]["call_id"]
        assert events[1]["payload"]["result"] == {"note_id": "sample", "title": note["title"], "version": 2}
        response_text = "".join(
            event["payload"]["delta"] for event in events if event["type"] == "text-delta"
        )
        assert note["blocks"][0]["content"][0]["text"] in response_text
        assert client.post("/api/agent/stream", json={"prompt": "   "}).status_code == 422
        assert client.post(
            "/api/agent/stream", json={"prompt": "读取示例笔记", "owner_id": "attacker"}
        ).status_code == 422


def test_migration_round_trip(database):
    config = migrate(database, "0016")
    engine = create_engine(database)
    try:
        if engine.dialect.name == "postgresql":
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT pg_typeof(blocks)::text FROM demo_notes")) == "jsonb"
        command.downgrade(config, "base")
        assert not inspect(engine).has_table("demo_notes")
        command.upgrade(config, "head")
        assert inspect(engine).has_table("demo_notes")
    finally:
        engine.dispose()


def test_failed_tool_emits_terminal_error(tmp_path, monkeypatch):
    database = f"sqlite:///{(tmp_path / 'missing.sqlite3').as_posix()}"

    def unavailable(_self):
        raise RuntimeError("internal failure details")

    monkeypatch.setattr(KnowledgeService, "read_sample", unavailable)
    with TestClient(create_app(database, "mock")) as client:
        response = client.post("/api/agent/stream", json={"prompt": "读取示例笔记"})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["type"] == "run-failed"
    assert "internal failure details" not in response.text


def test_openai_mode_requires_explicit_configuration(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="requires OPENAI_API_KEY"):
        create_app(agent_mode="openai")


def test_demo_paid_provider_remains_disabled_without_verified_cost_gate(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only')
    monkeypatch.setenv('FOLIO_OPENAI_MODEL', 'synthetic-model')
    with pytest.raises(ValueError, match='cost gate'):
        create_app(agent_mode='openai')
