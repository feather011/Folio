from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from folio.run_models import AgentRunRow
from folio.sqlite_to_postgres import REVISION, MigrationError, Target, _read_tables, frozen_snapshot
from tests.db import migrate


def seed(source: Path) -> dict:
    url = URL.create("sqlite", database=str(source)).render_as_string()
    migrate(url, "0009")
    ids = {key: uuid4() for key in (
        "wa", "wb", "oa", "ob", "folder", "page", "child", "trash", "entry", "tag", "missing",
        "context", "snapshot", "purged_page", "page_r1", "page_r2", "child_r1", "trash_r1", "purged_revision",
    )}
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executemany("INSERT INTO workspaces VALUES (?, ?, ?, 1)", [
            (ids["wa"].hex, ids["oa"].hex, "资料 A"),
            (ids["wb"].hex, ids["ob"].hex, "资料 B"),
        ])
        db.execute("INSERT INTO trash_entries (id, workspace_id, root_node_id, original_parent_id) VALUES (?, ?, ?, ?)",
                   tuple(ids[k].hex for k in ("entry", "wa", "trash", "missing")))
        db.executemany("INSERT INTO workspace_nodes VALUES (?, ?, ?, ?, ?, ?, ?)", [
            (ids["folder"].hex, ids["wa"].hex, None, "folder", "资料", None, None),
            (ids["page"].hex, ids["wa"].hex, ids["folder"].hex, "page", "可见页面", 2, None),
            (ids["child"].hex, ids["wa"].hex, ids["page"].hex, "page", "子页面", 1, None),
            (ids["trash"].hex, ids["wa"].hex, None, "page", "回收页面", 1, ids["entry"].hex),
        ])
        db.executemany("INSERT INTO page_revisions (page_id, revision, revision_id, blocks, created_at) VALUES (?, ?, ?, ?, ?)", [
            (ids[key].hex, version, ids[revision_key].hex,
             '[{"id":"b","type":"paragraph","props":{},"content":[{"type":"text","text":"中😀é","styles":{}}],"children":[]}]',
             "2026-11-28 04:05:06.123456")
            for key, version, revision_key in (("page", 1, "page_r1"), ("page", 2, "page_r2"),
                                               ("child", 1, "child_r1"), ("trash", 1, "trash_r1"))
        ])
        db.execute("INSERT INTO workspace_tags VALUES (?, ?, ?, ?)", (ids["tag"].hex, ids["wa"].hex, "标签", "标签"))
        db.execute("INSERT INTO page_tags VALUES (?, ?, ?)", tuple(ids[k].hex for k in ("wa", "page", "tag")))
        db.execute("INSERT INTO page_links VALUES (?, ?, ?)", tuple(ids[k].hex for k in ("wa", "page", "missing")))
        db.execute("INSERT INTO markdown_import_sources VALUES (?, ?, ?, ?, ?)",
                   (ids["wa"].hex, "root", "a" * 64, "b" * 64, ids["page"].hex))
        db.execute("UPDATE demo_notes SET title='Local Demo', version=7 WHERE id='sample'")
        stamp = "2026-11-28 04:05:06.123456"
        db.execute("INSERT INTO contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (ids["context"].hex, ids["wa"].hex, "迁移验收 Context", "验证目标", "操作指令", 3, stamp, stamp))
        db.executemany("INSERT INTO context_focus_sources VALUES (?, ?, ?, ?, ?)", [
            (ids["wa"].hex, ids["context"].hex, ids["folder"].hex, "folder", "full"),
            (ids["wa"].hex, ids["context"].hex, ids["page"].hex, "page", "on_demand"),
        ])
        db.executemany("INSERT INTO context_search_policies VALUES (?, ?, ?, ?, ?, ?)", [
            (ids["wa"].hex, ids["context"].hex, "research", "workspace", 1, 1),
            (ids["wa"].hex, ids["context"].hex, "editing", "custom", 1, 0),
            (ids["wa"].hex, ids["context"].hex, "curator", "focus", 1, 1),
        ])
        db.execute("INSERT INTO context_scope_sources VALUES (?, ?, ?, ?, ?)",
                   (ids["wa"].hex, ids["context"].hex, "editing", ids["page"].hex, "page"))
        db.execute("INSERT INTO context_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (ids["snapshot"].hex, ids["wa"].hex, ids["context"].hex, 3, "c" * 64, 1, "current",
                    '{"research":{"scope_mode":"workspace"},"editing":{"scope_mode":"custom"},"curator":{"scope_mode":"focus"}}', stamp))
        db.executemany("INSERT INTO context_snapshot_pages VALUES (?, ?, ?, ?, ?, ?)", [
            (ids["wa"].hex, ids["snapshot"].hex, ids["page"].hex, ids["page_r2"].hex, 2, "可见页面"),
            # A permanently purged Page remains a valid opaque historical reference.
            (ids["wa"].hex, ids["snapshot"].hex, ids["purged_page"].hex, ids["purged_revision"].hex, 9, "已清除页面"),
        ])
        db.execute("INSERT INTO context_snapshot_focus VALUES (?, ?, ?)",
                   (ids["snapshot"].hex, ids["page"].hex, "on_demand"))
        db.executemany("INSERT INTO context_snapshot_scope_pages VALUES (?, ?, ?)", [
            (ids["snapshot"].hex, "research", ids["page"].hex),
            (ids["snapshot"].hex, "editing", ids["page"].hex),
            (ids["snapshot"].hex, "curator", ids["page"].hex),
        ])
        db.execute("INSERT INTO context_current_snapshots VALUES (?, ?, ?)",
                   (ids["wa"].hex, ids["context"].hex, ids["snapshot"].hex))
    return ids


def seed_sessions(source: Path, ids: dict) -> dict:
    extra = {key: uuid4() for key in ("session", "focus_selector", "scope_selector", "run", "turn", "user_message",
                                      "assistant_message")}
    stamp = "2026-11-29 04:05:06.123456"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO sessions (id, owner_id, workspace_id, context_id, title, title_source, "
                   "config_version, override_version, history_version, next_turn_sequence, next_message_sequence, "
                   "mode_id, created_at, updated_at, last_activity_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, ids["oa"].hex, ids["wa"].hex, ids["context"].hex,
            "迁移 Session", "manual", 2, 3, 0, 1, 1, "editing", stamp, stamp, stamp,
        ))
        db.execute("INSERT INTO session_source_selectors VALUES (?, ?, ?, ?, ?, ?, ?)", (
            extra["focus_selector"].hex, extra["session"].hex, "focus_include", ids["page"].hex,
            "page", "full", 1,
        ))
        db.execute("INSERT INTO session_frozen_pages VALUES (?, ?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, extra["focus_selector"].hex, ids["page"].hex,
            ids["page_r2"].hex, 2, "可见页面", stamp,
        ))
        db.execute("INSERT INTO session_search_overrides VALUES (?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, "editing", "custom", 1, 0, 2,
        ))
        db.execute("INSERT INTO session_scope_selectors VALUES (?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, extra["scope_selector"].hex, "editing", ids["folder"].hex, "folder", 1,
        ))
        db.execute("INSERT INTO session_scope_pages VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, extra["scope_selector"].hex, ids["page"].hex,
            ids["page_r2"].hex, 2, "editing", "可见页面", stamp,
        ))
        db.execute("INSERT INTO session_turns VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            extra["turn"].hex, extra["session"].hex, extra["run"].hex, 1, 0, "d" * 64,
            ids["snapshot"].hex, "c" * 64, 3, 2, 3, "editing",
            '["read_page"]', '{"editing":{"scope_mode":"custom","keyword_enabled":true}}', stamp,
        ))
        db.execute("INSERT INTO session_messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            extra["user_message"].hex, extra["session"].hex, extra["turn"].hex, 1, "user",
            None, "omitted", "transient", 0, stamp,
        ))
        db.execute("INSERT INTO session_messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            extra["assistant_message"].hex, extra["session"].hex, extra["turn"].hex, 2, "assistant",
            "基于正式资料的结论", "source_bound", "source_bound", 0, stamp,
        ))
        db.execute("INSERT INTO session_message_sources VALUES (?, ?, ?)", (
            extra["assistant_message"].hex, ids["page"].hex, ids["page_r2"].hex,
        ))
        db.execute("INSERT INTO session_turn_sources VALUES (?, ?, ?, ?, ?, ?)", (
            extra["session"].hex, extra["turn"].hex, ids["page"].hex, ids["page_r2"].hex,
            "session_focus", extra["focus_selector"].hex,
        ))
        payload = '[{"kind":"request","parts":[{"kind":"user-prompt","content":"safe"}]}]'
        db.execute("INSERT INTO session_model_histories VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            uuid4().hex, extra["session"].hex, extra["turn"].hex, "complete", 1, "2.77.0", 1,
            sha256(payload.encode()).hexdigest(), payload, None, 0, stamp,
        ))
    return extra


def seed_evidence_proposals(source: Path, ids: dict, session_ids: dict) -> dict:
    evidence_id, citation_id, proposal_id, proposal_citation_id = uuid4(), uuid4(), uuid4(), uuid4()
    external_id = uuid4()
    report_save_id, report_request_id = uuid4(), uuid4()
    stamp = "2026-11-30 04:05:06.123456"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO evidence_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            evidence_id.hex, ids["oa"].hex, ids["wa"].hex, session_ids["session"].hex,
            session_ids["turn"].hex, 0, ids["page"].hex, ids["page_r2"].hex,
            "fragment", "cited", "a" * 64, stamp,
        ))
        db.execute("INSERT INTO evidence_spans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            session_ids["session"].hex, session_ids["turn"].hex, evidence_id.hex, 0,
            "b", "[0]", '["content",0,"text"]', 0, 5, "b" * 64,
        ))
        db.execute("INSERT INTO citations VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
            citation_id.hex, session_ids["session"].hex, session_ids["turn"].hex,
            session_ids["assistant_message"].hex, 0, "anchor", 0, stamp,
        ))
        db.execute("INSERT INTO citation_evidence VALUES (?, ?, ?, ?, ?)", (
            session_ids["session"].hex, session_ids["turn"].hex, citation_id.hex, evidence_id.hex, 0,
        ))
        db.execute("INSERT INTO external_evidence VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            external_id.hex, ids["oa"].hex, ids["wa"].hex, session_ids["session"].hex,
            session_ids["turn"].hex, 0, "tavily", "https://example.com/request", "https://example.com/final",
            "Public source", "d" * 64, stamp, None,
        ))
        quote = "A bounded verified quote."
        db.execute("INSERT INTO external_evidence_excerpts VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
            external_id.hex, 0, session_ids["session"].hex, session_ids["turn"].hex,
            quote, 10, 10 + len(quote), sha256(quote.encode()).hexdigest(),
        ))
        db.execute("INSERT INTO citation_external_evidence VALUES (?, ?, ?, ?, ?)", (
            session_ids["session"].hex, session_ids["turn"].hex, citation_id.hex, external_id.hex, 0,
        ))
        candidate = json.dumps([
            {"id": "candidate", "type": "paragraph", "props": {}, "content": [], "children": []},
            {"id": "citation", "type": "paragraph", "props": {}, "content": [{
                "type": "folioCitation", "props": {
                    "documentCitationId": str(proposal_citation_id), "displayLabel": "[1]",
                },
            }], "children": []},
        ])
        candidate_citations = json.dumps([{
            "citation_id": str(proposal_citation_id),
            "sources": [{
                "source_id": str(external_id), "source_kind": "external", "page_id": None,
                "revision_id": None, "granularity": None, "spans": [], "provider": "tavily",
                "source_url": "https://example.com/final", "title": "Public source", "excerpt": quote,
            }],
        }])
        db.execute("INSERT INTO proposals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            proposal_id.hex, ids["oa"].hex, ids["wa"].hex, session_ids["session"].hex,
            session_ids["turn"].hex, 0, ids["page"].hex, ids["page_r2"].hex, candidate,
            "safe reason", "c" * 64, "pending", 1, None, None, stamp, None, candidate_citations,
        ))
        db.execute("INSERT INTO proposal_sources VALUES (?, ?, ?, ?, ?, ?, ?)", (
            session_ids["session"].hex, session_ids["turn"].hex, proposal_id.hex,
            ids["wa"].hex, ids["page"].hex, ids["page_r2"].hex, "target",
        ))
        db.execute("INSERT INTO proposal_evidence VALUES (?, ?, ?, ?)", (
            session_ids["session"].hex, session_ids["turn"].hex, proposal_id.hex, evidence_id.hex,
        ))
        db.execute("INSERT INTO research_report_saves VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            report_save_id.hex, ids["oa"].hex, ids["wa"].hex, session_ids["session"].hex,
            report_request_id.hex, session_ids["turn"].hex, "迁移的研究报告", ids["folder"].hex,
            "e" * 64, "f" * 64, ids["page"].hex, stamp,
        ))
    return {"evidence": evidence_id, "external_evidence": external_id,
            "citation": citation_id, "proposal": proposal_id, "proposal_citation": proposal_citation_id,
            "report_save": report_save_id, "report_request": report_request_id}


def seed_terminal_agent_run(source: Path, ids: dict, session_ids: dict) -> UUID:
    engine = create_engine(URL.create("sqlite", database=str(source)))
    now = datetime.now(UTC)
    run_id = session_ids["run"]
    try:
        with Session(engine) as db, db.begin():
            db.add(AgentRunRow(
                id=run_id, owner_id=ids["oa"], workspace_id=ids["wa"], context_id=ids["context"],
                session_id=session_ids["session"], submission_id=uuid4(), status="succeeded",
                terminal_code=None, created_at=now, finished_at=now,
                deadline_at=now + timedelta(minutes=5),
                context_snapshot_id=ids["snapshot"], context_snapshot_fingerprint="f" * 64,
                expected_history_version=0, context_config_version=3, session_config_version=2,
                session_override_version=3, selected_mode_id="editing", capability_ids=["knowledge.read"],
                search_policy={"keyword": True, "semantic": False},
                process_instance_id=uuid4(), fence=1, lease_expires_at=now + timedelta(seconds=30),
                committed_turn_id=session_ids["turn"],
                frozen_sources=[{
                    "page_id": str(ids["page"]), "revision_id": str(ids["page_r2"]),
                    "revision_number": 2, "title_snapshot": "可见页面", "origin": "session_focus",
                    "selector_ids": [str(session_ids["focus_selector"])], "injection_mode": "full",
                }],
                usage_counters={"model_requests": 0, "tool_calls": 0},
            ))
        return run_id
    finally:
        engine.dispose()


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_snapshot_freezes_source_and_keeps_committed_changes(tmp_path, mode):
    source = tmp_path / "source.sqlite"
    seed(source)
    with closing(sqlite3.connect(source, timeout=0)) as writer:
        assert writer.execute(f"PRAGMA journal_mode={mode}").fetchone()[0] == mode
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE demo_notes SET version=8")
        writer.commit()
        if mode == "wal":
            assert Path(f"{source}-wal").stat().st_size > 32
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                writer.execute("UPDATE demo_notes SET version=9")
            assert writer.execute("SELECT version FROM demo_notes").fetchone() == (8,)
            assert snapshot.tables["demo_notes"][0]["version"] == 8
            snapshot.assert_held()
        writer.execute("UPDATE demo_notes SET version=10")
        writer.commit()
    with pytest.raises(MigrationError, match="freeze"):
        snapshot.assert_held()


def test_inflight_writer_aborts_before_snapshot(tmp_path):
    source = tmp_path / "source.sqlite"
    seed(source)
    output = tmp_path / "snapshot.sqlite"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("UPDATE demo_notes SET version=9")
        with pytest.raises(MigrationError, match="freeze"):
            with frozen_snapshot(source, output, timeout=0):
                pytest.fail("freeze was granted")
        assert not output.exists()


def test_old_schema_is_only_upgraded_on_snapshot(tmp_path):
    source = tmp_path / "source.sqlite"
    migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0003")
    with frozen_snapshot(source, tmp_path / "upgraded.sqlite") as snapshot:
        assert snapshot.source_revision == "0003"
        assert snapshot.tables["trash_entries"] == []
        with closing(sqlite3.connect(source)) as original:
            assert original.execute("SELECT version_num FROM alembic_version").fetchone() == ("0003",)


def test_0008_source_is_upgraded_to_current_v2_schema_only_in_snapshot(tmp_path):
    source = tmp_path / "source.sqlite"
    migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0008")
    with frozen_snapshot(source, tmp_path / "upgraded.sqlite") as snapshot:
        assert snapshot.source_revision == "0008"
        assert set(snapshot.tables) >= {"page_revisions", "run_input_snapshots", "sessions", "external_evidence"}
        assert "contexts" not in snapshot.tables
        with closing(sqlite3.connect(source)) as original:
            assert original.execute("SELECT version_num FROM alembic_version").fetchone() == ("0008",)
    with closing(sqlite3.connect(tmp_path / "upgraded.sqlite")) as copy:
        assert copy.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
    with closing(sqlite3.connect(tmp_path / "upgraded.sqlite")) as copy:
        assert copy.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
        assert copy.execute("SELECT count(*) FROM sessions").fetchone() == (0,)


def test_0009_source_upgrades_to_empty_session_schema_in_snapshot(tmp_path):
    source = tmp_path / "source.sqlite"
    migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0009")
    with frozen_snapshot(source, tmp_path / "upgraded.sqlite") as snapshot:
        assert snapshot.source_revision == "0009"
        assert snapshot.tables["sessions"] == []
    with closing(sqlite3.connect(source)) as original:
        assert original.execute("SELECT version_num FROM alembic_version").fetchone() == ("0009",)
    with closing(sqlite3.connect(tmp_path / "upgraded.sqlite")) as copy:
        assert copy.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
        assert copy.execute("SELECT count(*) FROM sessions").fetchone() == (0,)


def test_0018_snapshot_without_report_save_table_remains_readable(tmp_path):
    source = tmp_path / "pre-report-save.sqlite"
    migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0018")
    engine = create_engine(URL.create("sqlite", database=str(source)).render_as_string())
    try:
        with engine.connect() as connection:
            tables = _read_tables(connection)
        assert tables["research_report_saves"] == []
        assert tables["external_evidence"] == []
        assert tables["citation_external_evidence"] == []
    finally:
        engine.dispose()


def test_incomplete_legacy_context_is_not_backfilled_during_v2_snapshot_migration(tmp_path):
    source = tmp_path / "source.sqlite"
    ids = seed(source)
    source_url = URL.create("sqlite", database=str(source)).render_as_string()
    migrate(source_url, "0010")
    seed_sessions(source, ids)
    with closing(sqlite3.connect(source)) as database, database:
        database.execute("DELETE FROM session_message_sources")
        database.execute("DELETE FROM session_turn_sources")
        database.execute("DELETE FROM session_model_histories")
        database.execute("DELETE FROM session_messages")
        database.execute("DELETE FROM session_turns")
    migrate(source_url, "0016")
    output = tmp_path / "blocked.sqlite"
    with frozen_snapshot(source, output) as snapshot:
        assert len(snapshot.tables["sessions"]) == 1
        assert snapshot.tables["sessions"][0]["goal"] == ""
        assert snapshot.tables["sessions"][0]["instructions"] == ""
    with closing(sqlite3.connect(source)) as database:
        assert database.execute("SELECT version_num FROM alembic_version").fetchone() == ("0016",)
        assert database.execute("SELECT goal, instructions FROM sessions").fetchone() == ("", "")
        assert database.execute(
            "SELECT goal_snapshot, instructions_snapshot FROM context_snapshots").fetchone() == (None, None)


def test_sqlite_head_without_projection_is_supported_as_migration_source(tmp_path):
    source = tmp_path / "source.sqlite"
    source_url = URL.create("sqlite", database=str(source)).render_as_string()
    migrate(source_url, "0007")
    with closing(sqlite3.connect(source)) as database, database:
        database.execute("UPDATE demo_notes SET title='Local Demo', version=7 WHERE id='sample'")
    copy = tmp_path / "snapshot.sqlite"
    with frozen_snapshot(source, copy) as snapshot:
        assert snapshot.source_revision == "0007"
        assert snapshot.tables["demo_notes"][0]["version"] == 7
        assert snapshot.tables["page_revisions"] == []
        assert "contexts" not in snapshot.tables
        with closing(sqlite3.connect(copy)) as database:
            assert database.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
            assert database.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
    with closing(sqlite3.connect(source)) as database:
        assert database.execute("SELECT version_num FROM alembic_version").fetchone() == ("0007",)


def test_existing_output_is_preserved(tmp_path):
    source = tmp_path / "source.sqlite"
    seed(source)
    output = tmp_path / "already.sqlite"
    output.write_bytes(b"existing")
    with pytest.raises(MigrationError, match="exists"):
        with frozen_snapshot(source, output):
            pytest.fail("existing output was accepted")
    assert output.read_bytes() == b"existing"


@pytest.fixture
def prepared(database, tmp_path):
    assert make_url(database).drivername == "postgresql+psycopg"
    migrate(database, "head")
    source = tmp_path / "source.sqlite"
    ids = seed(source)
    url = make_url(database)
    target_schema = url.query["options"].split("=", 1)[1].split(",", 1)[0]
    target = Target.from_dsn(database, url.database, target_schema)
    try:
        yield source, ids, target
    finally:
        target.engine.dispose()


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
class TestPostgresMigration:
    def test_transfer_curator_plan_and_outcome_with_identity_and_retry(self, prepared, tmp_path):
        source, ids, target = prepared
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0010")
        session_ids = seed_sessions(source, ids)
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0016")
        seed_terminal_agent_run(source, ids, session_ids)
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "head")
        plan_id, action_id = uuid4(), uuid4()
        stamp = "2026-11-30 04:05:06.123456"
        scope = json.dumps([{"page_id": str(ids["page"]), "revision_id": str(ids["page_r2"]),
                             "revision_number": 2, "spans": []}])
        action_sources = scope
        with closing(sqlite3.connect(source)) as source_db, source_db:
            source_db.execute("INSERT INTO curation_plans "
                              "(id, owner_id, workspace_id, session_id, run_id, turn_id, summary, status, "
                              "scope_basis, basis_fingerprint, candidate_fingerprint, expires_at, created_at) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                plan_id.hex, ids["oa"].hex, ids["wa"].hex, session_ids["session"].hex,
                session_ids["run"].hex, session_ids["turn"].hex, "Tag related notes", "pending",
                scope, "c" * 64, "d" * 64, "2026-12-14 04:05:06.123456", stamp,
            ))
            source_db.execute("INSERT INTO curation_actions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                action_id.hex, plan_id.hex, ids["page"].hex, "set_tag",
                '{"tag_name":"systems","present":true}',
                '{"kind":"page","title":"可见页面","parent_id":"' + str(ids["folder"])
                + '","current_revision":2,"tag_id":null,"assigned":false}',
                action_sources, "pending", None, None,
            ))

        output = tmp_path / "curator-snapshot.sqlite"
        with frozen_snapshot(source, output) as snapshot:
            first = target.copy(snapshot)
            replay = target.copy(snapshot)
            assert first["status"] == "copied"
            assert replay["status"] == "already_matches"
            assert first["tables"] == replay["tables"] == target.verify(snapshot)["tables"]
            assert first["tables"]["curation_plans"]["rows"] == 1
            assert first["tables"]["curation_actions"]["rows"] == 1
        with target.engine.connect() as connection:
            assert connection.execute(text(
                "SELECT id, status FROM curation_plans WHERE id=:id"), {"id": plan_id}).one() == (plan_id, "pending")
            assert connection.execute(text(
                "SELECT id, status, target_id FROM curation_actions WHERE id=:id"), {"id": action_id}
            ).one() == (action_id, "pending", ids["page"])

    def test_preserve_all_tables_and_replay_without_duplicate_writes(self, prepared, tmp_path):
        source, ids, target = prepared
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            first = target.copy(snapshot)
            again = target.copy(snapshot)
            assert first["status"] == "copied"
            assert again["status"] == "already_matches"
            assert first["tables"] == again["tables"] == target.verify(snapshot)["tables"]
            assert first["tables"]["page_revisions"]["rows"] == 4
            assert first["tables"]["workspaces"]["rows"] == 2
        with target.engine.connect() as conn:
            assert conn.execute(text("SELECT current_revision FROM workspace_nodes WHERE id=:id"),
                                {"id": ids["page"]}).scalar_one() == 2
            assert conn.execute(text("SELECT original_parent_id FROM trash_entries")).scalar_one() == ids["missing"]
            assert conn.execute(text("SELECT target_page_id FROM page_links")).scalar_one() == ids["missing"]
            assert conn.execute(text("SELECT revision_id FROM page_revisions "
                                     "WHERE page_id=:id AND revision=2"),
                                {"id": ids["page"]}).scalar_one() == ids["page_r2"]
            assert conn.execute(text("SELECT count(*) FROM index_jobs")).scalar_one() == 0

    def test_transfer_head_full_session_evidence_proposals_and_report_save(self, prepared, tmp_path):
        source, ids, target = prepared
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0010")
        session_ids = seed_sessions(source, ids)
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "0016")
        with closing(sqlite3.connect(source)) as source_db, source_db:
            source_db.execute(
                "UPDATE context_snapshots SET schema_version=2, goal_snapshot=?, instructions_snapshot=? WHERE id=?",
                ("冻结的历史目标", "冻结的历史指令", ids["snapshot"].hex),
            )
        agent_run_id = seed_terminal_agent_run(source, ids, session_ids)
        migrate(URL.create("sqlite", database=str(source)).render_as_string(), "head")
        domain_ids = seed_evidence_proposals(source, ids, session_ids)
        internal_document_source = uuid4()
        external_document_citation = uuid4()
        with closing(sqlite3.connect(source)) as source_db, source_db:
            source_db.execute("INSERT INTO document_citation_sources VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                internal_document_source.hex, ids["oa"].hex, ids["wa"].hex, "internal",
                ids["page"].hex, ids["page_r2"].hex, "fragment",
                '{"spans":[{"block_id":"b","start_cp":0,"end_cp":5}]}',
                None, None, None, None, None, None, "2026-11-30 05:05:06.123456",
            ))
            source_db.execute("INSERT INTO document_citation_sources VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                domain_ids["external_evidence"].hex, ids["oa"].hex, ids["wa"].hex, "external",
                None, None, None, None, domain_ids["external_evidence"].hex, "tavily",
                "https://example.com/final", "Public source", "A bounded verified quote.", None,
                "2026-11-30 05:05:06.123456",
            ))
            source_db.executemany("INSERT INTO document_revision_citations VALUES (?, ?, ?, ?, ?, ?)", [
                (ids["page"].hex, 2, external_document_citation.hex, internal_document_source.hex, 0, None),
                (ids["page"].hex, 2, external_document_citation.hex,
                 domain_ids["external_evidence"].hex, 1, "A bounded verified quote."),
            ])
        with closing(sqlite3.connect(source)) as source_db, source_db:
            run_input_snapshot_count = source_db.execute(
                "SELECT count(*) FROM run_input_snapshots"
            ).fetchone()[0]
            source_db.execute("UPDATE agent_runs SET status='running', terminal_code=NULL, finished_at=NULL, "
                              "committed_turn_id=NULL "
                              "WHERE id=?", (agent_run_id.hex,))
        with pytest.raises(MigrationError, match="terminal"):
            with frozen_snapshot(source, tmp_path / "active-run.sqlite"):
                pytest.fail("active Run was accepted for offline migration")
        with closing(sqlite3.connect(source)) as source_db:
            assert source_db.execute("SELECT status FROM agent_runs WHERE id=?",
                                     (agent_run_id.hex,)).fetchone() == ("running",)
            assert source_db.execute("SELECT count(*) FROM run_input_snapshots").fetchone() == \
                (run_input_snapshot_count,)
        with closing(sqlite3.connect(source)) as source_db, source_db:
            source_db.execute("UPDATE agent_runs SET status='succeeded', terminal_code=NULL, "
                              "committed_turn_id=?, finished_at='2026-11-30 05:05:06.123456' WHERE id=?",
                              (session_ids["turn"].hex, agent_run_id.hex))
        with frozen_snapshot(source, tmp_path / "full-session.sqlite") as snapshot:
            copied = target.copy(snapshot)
            assert copied["status"] == "copied"
            assert copied["tables"]["sessions"]["rows"] == 1
            assert copied["tables"]["session_turns"]["rows"] == 1
            assert copied["tables"]["session_model_histories"]["rows"] == 1
            assert copied["tables"]["evidence_records"]["rows"] == 1
            assert copied["tables"]["citations"]["rows"] == 1
            assert copied["tables"]["external_evidence"]["rows"] == 1
            assert copied["tables"]["external_evidence_excerpts"]["rows"] == 1
            assert copied["tables"]["citation_external_evidence"]["rows"] == 1
            assert copied["tables"]["proposals"]["rows"] == 1
            assert copied["tables"]["agent_runs"]["rows"] == 1
            assert copied["tables"]["run_input_snapshots"]["rows"] == 1
            assert copied["tables"]["research_report_saves"]["rows"] == 1
            assert copied["tables"]["document_citation_sources"]["rows"] == 2
            assert copied["tables"]["document_revision_citations"]["rows"] == 2
            assert target.copy(snapshot)["status"] == "already_matches"
            assert target.verify(snapshot)["tables"] == copied["tables"]
        with target.engine.connect() as connection:
            frozen_basis = connection.execute(text(
                "SELECT basis FROM run_input_snapshots WHERE session_id=:id"
            ), {"id": session_ids["session"]}).scalar_one()
            assert any(source["revision_id"] == str(ids["page_r2"])
                       for source in frozen_basis["sources"])
            assert connection.execute(text("SELECT retention_state FROM session_messages WHERE session_id=:id "
                                           "ORDER BY message_sequence"),
                                      {"id": session_ids["session"]}).scalars().all() == ["omitted", "source_bound"]
            assert connection.execute(text("SELECT payload_digest FROM session_model_histories WHERE session_id=:id"),
                                      {"id": session_ids["session"]}).scalar_one() == sha256(
                                          '[{"kind":"request","parts":[{"kind":"user-prompt","content":"safe"}]}]'.encode()
                                      ).hexdigest()
            assert connection.execute(text("SELECT revision_id FROM evidence_records WHERE id=:id"),
                                      {"id": domain_ids["evidence"]}).scalar_one() == ids["page_r2"]
            assert connection.execute(text("SELECT proposal_id FROM proposal_evidence WHERE evidence_id=:id"),
                                      {"id": domain_ids["evidence"]}).scalar_one() == domain_ids["proposal"]
            proposal_citations = connection.execute(text(
                "SELECT candidate_document_citations FROM proposals WHERE id=:id"
            ), {"id": domain_ids["proposal"]}).scalar_one()
            assert proposal_citations[0]["citation_id"] == str(domain_ids["proposal_citation"])
            assert proposal_citations[0]["sources"][0]["source_id"] == str(domain_ids["external_evidence"])
            assert connection.execute(text("SELECT final_url FROM external_evidence WHERE id=:id"),
                                      {"id": domain_ids["external_evidence"]}).scalar_one() == "https://example.com/final"
            assert connection.execute(text("SELECT quote FROM external_evidence_excerpts WHERE source_id=:id"),
                                      {"id": domain_ids["external_evidence"]}).scalar_one() == "A bounded verified quote."
            assert connection.execute(text("SELECT external_source_id FROM citation_external_evidence WHERE citation_id=:id"),
                                      {"id": domain_ids["citation"]}).scalar_one() == domain_ids["external_evidence"]
            assert connection.execute(text(
                "SELECT source_kind, page_id, revision_id, granularity FROM document_citation_sources "
                "WHERE source_id=:id"
            ), {"id": internal_document_source}).one() == (
                "internal", ids["page"], ids["page_r2"], "fragment")
            assert connection.execute(text(
                "SELECT source_url, title, excerpt FROM document_citation_sources WHERE source_id=:id"
            ), {"id": domain_ids["external_evidence"]}).one() == (
                "https://example.com/final", "Public source", "A bounded verified quote.")
            assert connection.execute(text(
                "SELECT count(*) FROM document_revision_citations WHERE page_id=:id AND revision=2"
            ), {"id": ids["page"]}).scalar_one() == 2
            assert connection.execute(text(
                "SELECT request_id, source_turn_id, title, destination_folder_id, created_page_id "
                "FROM research_report_saves WHERE id=:id"
            ), {"id": domain_ids["report_save"]}).one() == (
                domain_ids["report_request"], session_ids["turn"], "迁移的研究报告",
                ids["folder"], ids["page"],
            )
            assert connection.execute(text("SELECT status FROM agent_runs WHERE id=:id"),
                                      {"id": agent_run_id}).scalar_one() == "succeeded"
            assert connection.execute(text("SELECT goal, instructions FROM sessions WHERE id=:id"),
                                      {"id": session_ids["session"]}).one() == (
                                          "冻结的历史目标", "冻结的历史指令")
            run_snapshot = connection.execute(text(
                "SELECT s.id, s.basis, r.run_input_snapshot_id AS run_snapshot_id, "
                "t.run_input_snapshot_id AS turn_snapshot_id FROM run_input_snapshots s "
                "JOIN agent_runs r ON r.run_input_snapshot_id=s.id "
                "JOIN session_turns t ON t.run_input_snapshot_id=s.id WHERE r.id=:id"),
                {"id": agent_run_id}).one()
            assert run_snapshot.id == run_snapshot.run_snapshot_id == run_snapshot.turn_snapshot_id
            assert run_snapshot.basis["session_goal"] == "冻结的历史目标"
            assert run_snapshot.basis["session_instructions"] == "冻结的历史指令"
            assert run_snapshot.basis["sources"][0]["page_id"] == str(ids["page"])
            assert run_snapshot.basis["sources"][0]["revision_id"] == str(ids["page_r2"])
            frozen_source = run_snapshot.basis["sources"][0]
            assert frozen_source["origin"] == "session_focus"
            assert frozen_source["revision_id"] == str(ids["page_r2"])
            assert frozen_source["selector_ids"] == [str(session_ids["focus_selector"])]
            assert connection.execute(text(
                "SELECT count(*) FROM session_messages WHERE session_id=:id"),
                {"id": session_ids["session"]}).scalar_one() == 2

    def test_reject_populated_target_or_modified_seed(self, prepared, tmp_path):
        source, _, target = prepared
        with target.engine.begin() as conn:
            conn.execute(text("UPDATE demo_notes SET version=42"))
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            with pytest.raises(MigrationError, match="conflict"):
                target.copy(snapshot)
        with target.engine.connect() as conn:
            assert conn.execute(text("SELECT version FROM demo_notes")).scalar_one() == 42
            assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0

    def test_operator_cli_copies_and_verifies_before_releasing_freeze(self, prepared, tmp_path):
        source, _, target = prepared
        env = dict(os.environ, FOLIO_MIGRATION_TARGET_URL=target.engine.url.render_as_string(hide_password=False))
        completed = subprocess.run(
            [sys.executable, "-m", "folio.sqlite_to_postgres", "--source", str(source),
             "--snapshot", str(tmp_path / "operator.sqlite"), "--target-database", target.database,
             "--target-schema", target.schema, "--confirm-offline-dedicated-target"],
            input="verify\nsource-offline\n", capture_output=True, text=True, env=env, timeout=20,
            cwd=Path(__file__).resolve().parents[1],
        )
        assert completed.returncode == 0, completed.stderr
        assert '"status": "copied"' in completed.stdout
        assert completed.stdout.count('"status": "verified"') == 2
        assert "postgresql+" not in completed.stdout + completed.stderr
        with target.engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT count(*) FROM workspaces").scalar_one() == 2

    def test_reject_bootstrap_with_missing_business_foreign_key(self, prepared, tmp_path):
        source, _, target = prepared
        with target.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE page_revisions DROP CONSTRAINT page_revisions_page_id_fkey")
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            with pytest.raises(MigrationError, match="foreign keys"):
                target.copy(snapshot)
        with target.engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM workspaces").scalar_one() == 0

    def test_real_constraint_failure_rolls_back_and_retry_succeeds(self, prepared, tmp_path):
        source, _, target = prepared
        with target.engine.begin() as conn:
            conn.execute(text("ALTER TABLE markdown_import_sources ADD CONSTRAINT injected CHECK (false)"))
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            with pytest.raises(MigrationError, match="markdown_import_sources"):
                target.copy(snapshot)
            with target.engine.begin() as conn:
                assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0
                assert conn.execute(text("SELECT version FROM demo_notes")).scalar_one() == 1
                conn.execute(text("ALTER TABLE markdown_import_sources DROP CONSTRAINT injected"))
            assert target.copy(snapshot)["status"] == "copied"

    def test_incompatible_json_fails_without_leaking_body(self, prepared, tmp_path):
        source, ids, target = prepared
        with closing(sqlite3.connect(source)) as conn, conn:
            conn.execute("UPDATE page_revisions SET blocks=? WHERE page_id=? AND revision=2",
                         ('[{"s":"PRIVATE\\u0000DATA"}]', ids["page"].hex))
        with pytest.raises(MigrationError) as exc:
            with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
                target.copy(snapshot)
        assert "page_revisions" in str(exc.value)
        assert str(ids["page"]) in str(exc.value)
        assert "PRIVATE" not in str(exc.value)
        with target.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0

    def test_real_commit_with_lost_receipt_can_be_verified_and_replayed(self, prepared, tmp_path, monkeypatch):
        source, _, target = prepared
        commit = target.engine.dialect.do_commit

        def lost_receipt(connection):
            commit(connection)
            raise psycopg.OperationalError("simulated lost acknowledgment after real commit")

        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            with monkeypatch.context() as patch:
                patch.setattr(target.engine.dialect, "do_commit", lost_receipt)
                with pytest.raises(MigrationError, match="commit is unknown"):
                    target.copy(snapshot)
            assert target.verify(snapshot)["status"] == "verified"
            assert target.copy(snapshot)["status"] == "already_matches"

    def test_read_only_verification_detects_target_drift_and_released_source(self, prepared, tmp_path):
        source, _, target = prepared
        with frozen_snapshot(source, tmp_path / "snapshot.sqlite") as snapshot:
            target.copy(snapshot)
            with target.engine.begin() as conn:
                conn.execute(text("UPDATE demo_notes SET version=8"))
            with pytest.raises(MigrationError, match="differs"):
                target.verify(snapshot)
        with pytest.raises(MigrationError, match="freeze"):
            target.verify(snapshot)

    def test_non_owner_acceptance_and_both_cutover_boundaries(self, prepared, tmp_path):
        source, ids, target = prepared
        role = f"folio_ret01_read_{uuid4().hex}"
        schema = target.engine.dialect.identifier_preparer.quote_identifier(target.schema)
        with target.engine.begin() as connection:
            connection.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS")
            connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
            connection.exec_driver_sql(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {role}")
        base = target.engine.url
        read_url = base.update_query_dict({
            "options": f"{base.query['options']} -crole={role} -cdefault_transaction_read_only=on",
        }).render_as_string(hide_password=False)
        reader = Target.from_dsn(read_url, target.database, target.schema)
        try:
            with frozen_snapshot(source, tmp_path / "rehearsal.sqlite") as snapshot:
                target.copy(snapshot)
                assert reader.verify(snapshot)["status"] == "verified"
                with reader.engine.connect() as connection:
                    assert connection.exec_driver_sql("SELECT current_user").scalar_one() == role
                    assert connection.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
                    with pytest.raises(DBAPIError) as denied:
                        connection.exec_driver_sql("UPDATE demo_notes SET version=66")
                    assert denied.value.orig.sqlstate in ("25006", "42501")
        # The offline transfer target is the current application schema. Verify
                # revision UUIDs and opaque references survived the frozen copy.
                with reader.engine.connect() as connection:
                    assert connection.execute(text("SELECT owner_id FROM workspaces WHERE id=:id"),
                                              {"id": ids["wa"]}).scalar_one() == ids["oa"]
                    assert connection.execute(text("SELECT count(*) FROM page_revisions WHERE page_id=:id"),
                                              {"id": ids["page"]}).scalar_one() == 2
                    assert connection.execute(text("SELECT name FROM workspace_tags WHERE id=:id"),
                                              {"id": ids["tag"]}).scalar_one() == "标签"
                    assert connection.execute(text("SELECT root_node_id FROM trash_entries WHERE id=:id"),
                                              {"id": ids["entry"]}).scalar_one() == ids["trash"]
                    assert connection.execute(text("SELECT count(*) FROM workspaces WHERE id=:id"),
                                              {"id": ids["wb"]}).scalar_one() == 1
            # A pre-write abort returns authority to SQLite. Any later attempt needs a fresh snapshot.
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("UPDATE demo_notes SET version=8")
            with frozen_snapshot(source, tmp_path / "after-rollback.sqlite") as new_snapshot:
                with pytest.raises(MigrationError, match="differs"):
                    reader.verify(new_snapshot)
            # Use the exact original data for a separate cutover rehearsal.
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("UPDATE demo_notes SET version=7")
            with frozen_snapshot(source, tmp_path / "cutover.sqlite") as snapshot:
                assert reader.verify(snapshot)["status"] == "verified"
            # Source writers remain offline. A first target write makes the snapshot stale.
            with target.engine.begin() as connection:
                connection.exec_driver_sql("UPDATE demo_notes SET version=9")
            with frozen_snapshot(source, tmp_path / "would-be-stale.sqlite") as snapshot:
                with pytest.raises(MigrationError, match="differs"):
                    reader.verify(snapshot)
                with pytest.raises(MigrationError, match="conflict"):
                    target.copy(snapshot)
            with target.engine.connect() as connection:
                assert connection.exec_driver_sql("SELECT version FROM demo_notes").scalar_one() == 9
        finally:
            reader.engine.dispose()
            with target.engine.begin() as connection:
                connection.exec_driver_sql(f"DROP OWNED BY {role}")
                connection.exec_driver_sql(f"DROP ROLE {role}")
