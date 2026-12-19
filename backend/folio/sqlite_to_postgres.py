"""Offline transfer of Folio Knowledge, Session, Evidence and Proposal data."""

from argparse import ArgumentParser
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from sys import stderr
from uuid import UUID
import json
import os
import sqlite3

from alembic import command
from alembic.config import Config
from sqlalchemy import bindparam, cast, create_engine, inspect, select, text, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from .knowledge import NoteRow
from .knowledge_tree import PageRevisionRow, TrashEntryRow, WorkspaceNodeRow
from .markdown_import import ImportSourceRow
from .page_links import PageLinkRow
from .workspaces import WorkspaceRow
from .workspace_tags import PageTagRow, WorkspaceTagRow
from .session_models import (
    SessionMessageRow, SessionMessageSourceRow, SessionModelHistoryRow,
    RunInputSnapshotRow, SessionRow, SessionTurnRow, SessionTurnSourceRow,
)
from .evidence_models import (
    CitationEvidenceRow, CitationExternalEvidenceRow, CitationRow, EvidenceRecordRow,
    EvidenceSpanRow, ExternalEvidenceExcerptRow, ExternalEvidenceRow,
)
from .proposal_models import ProposalEvidenceRow, ProposalRow, ProposalSourceRow
from .run_models import AgentRunRow
from .research_report_models import ResearchReportSaveRow
from .editing_draft_models import EditingPageDraftRow
from .document_citation_models import DocumentCitationSourceRow, DocumentRevisionCitationRow
from .curation_models import CurationActionRow, CurationPlanRow


REVISION = "0025"
SUPPORTED = {f"{number:04d}" for number in range(1, 26)}
# Transfer only active application data at the current Alembic head. Legacy Context data is
# converted by migration 0017 into immutable RunInputSnapshots in the isolated SQLite copy.
BUSINESS_TABLES = (
    WorkspaceRow.__table__, TrashEntryRow.__table__, WorkspaceNodeRow.__table__, PageRevisionRow.__table__,
    WorkspaceTagRow.__table__, PageTagRow.__table__, PageLinkRow.__table__, ImportSourceRow.__table__,
    NoteRow.__table__,
    SessionRow.__table__, RunInputSnapshotRow.__table__,
    SessionTurnRow.__table__, SessionMessageRow.__table__, SessionMessageSourceRow.__table__,
    SessionTurnSourceRow.__table__, SessionModelHistoryRow.__table__,
    EvidenceRecordRow.__table__, EvidenceSpanRow.__table__, CitationRow.__table__, CitationEvidenceRow.__table__,
    ExternalEvidenceRow.__table__, ExternalEvidenceExcerptRow.__table__, CitationExternalEvidenceRow.__table__,
    ProposalRow.__table__, ProposalSourceRow.__table__, ProposalEvidenceRow.__table__,
    AgentRunRow.__table__, ResearchReportSaveRow.__table__, EditingPageDraftRow.__table__,
    DocumentCitationSourceRow.__table__, DocumentRevisionCitationRow.__table__,
    CurationPlanRow.__table__, CurationActionRow.__table__,
)
JSON_COLUMNS = {
    "page_revisions": {"blocks": list}, "demo_notes": {"blocks": list},
    "run_input_snapshots": {"basis": dict},
    "session_turns": {"capability_ids": list, "search_policy": dict},
    "evidence_spans": {"block_path": list, "text_path": list},
    "proposals": {"candidate_blocks": list, "candidate_document_citations": list},
    "agent_runs": {"capability_ids": list, "search_policy": dict, "frozen_sources": list,
                   "usage_counters": dict},
    "editing_page_drafts": {"blocks": list, "source_refs": dict},
    "document_citation_sources": {"locator": dict},
    "curation_plans": {"scope_basis": list},
    "curation_actions": {"operation": dict, "target_basis": dict, "source_basis": list},
}
POSTGRES_ONLY_TABLES = (
    "index_jobs", "index_generations", "page_index_states", "index_chunks", "index_chunk_sources",
)
# SHA-256 of the normalized sample row from Alembic 0001. A test covers the real seed.
BOOTSTRAP_SAMPLE = "06032d21558db5670cfbea6b2a4a14ea6e2c10c7941a45e948c9e0257f31d4db"


class MigrationError(Exception):
    """Safe to show without SQL parameters, note content or credentials."""


def _inspect_sqlite(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise MigrationError("SQLite snapshot failed integrity_check")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise MigrationError("SQLite snapshot failed foreign_key_check")
        try:
            versions = db.execute("SELECT version_num FROM alembic_version").fetchall()
        except sqlite3.Error:
            raise MigrationError("SQLite source has no supported Alembic revision") from None
    if len(versions) != 1 or versions[0][0] not in SUPPORTED:
        raise MigrationError("SQLite source has no supported Alembic revision")
    return versions[0][0]


def _backup(source, destination, timeout):
    def reject_busy(status, _remaining, _total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise MigrationError("SQLite snapshot encountered a competing lock")

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=timeout)) as reader:
        with closing(sqlite3.connect(destination, timeout=timeout)) as output:
            reader.backup(output, pages=256, progress=reject_busy)


def _read_tables(connection):
    result = {}
    table_names = set(inspect(connection).get_table_names())
    revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    for table in BUSINESS_TABLES:
        introduced = {
            "agent_runs": "0013",
            "external_evidence": "0018",
            "external_evidence_excerpts": "0018",
            "citation_external_evidence": "0018",
            "research_report_saves": "0019",
            "editing_page_drafts": "0020",
            "document_citation_sources": "0021",
            "document_revision_citations": "0021",
            "curation_plans": "0024",
            "curation_actions": "0024",
        }.get(table.name)
        if table.name not in table_names and introduced and revision < introduced:
            # Tables added by later migrations are absent from valid older snapshots.
            result[table.name] = []
            continue
        json_columns = JSON_COLUMNS.get(table.name, {})
        available_columns = {column["name"] for column in inspect(connection).get_columns(table.name)}
        columns = [cast(column, Text).label(column.name) if column.name in json_columns else column
                   for column in table.columns if column.name in available_columns]
        try:
            records = [dict(row) for row in connection.execute(select(*columns)).mappings()]
            for row in records:
                for column, expected_type in json_columns.items():
                    if row[column] is None:
                        continue
                    row[column] = json.loads(row[column], parse_float=Decimal, parse_int=Decimal,
                                             parse_constant=Decimal, object_pairs_hook=_unique_object)
                    if row[column] is None:
                        continue
                    if not isinstance(row[column], expected_type):
                        raise ValueError(f"Unexpected JSON value in {table.name}.{column} ({type(row[column]).__name__})")
                if table.name == "proposals" and "candidate_document_citations" not in row:
                    row["candidate_document_citations"] = None
                if table.name == "document_revision_citations" and "excerpt" not in available_columns:
                    # 0021/0022 把网页引文保存在来源行；复制旧快照时将其
                    # 展开到每个 Citation 关联，迁移后仍保留旧页面的可读引用。
                    source = next((item for item in result.get("document_citation_sources", [])
                                   if item["source_id"] == row["source_id"]), None)
                    row["excerpt"] = source.get("excerpt") if source and source.get("source_kind") == "external" else None
            result[table.name] = records
        except (ValueError, SQLAlchemyError) as error:
            # Keep row values and credentials out of errors, but retain the
            # exception class so schema mismatches can be diagnosed safely.
            detail = str(error) if isinstance(error, ValueError) else type(error).__name__
            raise MigrationError(f"Invalid schema or value in {table.name}: {detail}") from None
    return result


def _key(table, row):
    return "/".join(str(row[column.name]) for column in table.primary_key)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON keys")
    return result


def _canonical(value):
    if isinstance(value, dict):
        return "{" + ",".join(
            json.dumps(key, ensure_ascii=False) + ":" + _canonical(value[key]) for key in sorted(value)
        ) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(_canonical, value)) + "]"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite JSON number")
        if not value:
            return "0"
        # PostgreSQL JSONB returns integer-looking JSON numbers as Decimal while
        # SQLite's JSON decoder returns int. Canonicalize both to the same JSON
        # spelling so cross-database snapshot hashes remain stable.
        normalized = format(value.normalize(), "f")
        return normalized.rstrip("0").rstrip(".") if "." in normalized else normalized
    if isinstance(value, datetime):
        value = (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
    if isinstance(value, UUID):
        value = str(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _difference_paths(left, right, path=""):
    if isinstance(left, dict) and isinstance(right, dict):
        result = []
        for key in left.keys() | right.keys():
            result.extend(_difference_paths(left.get(key), right.get(key), f"{path}.{key}"))
        return result
    if isinstance(left, list) and isinstance(right, list):
        result = []
        for index in range(max(len(left), len(right))):
            result.extend(_difference_paths(left[index] if index < len(left) else None,
                                            right[index] if index < len(right) else None,
                                            f"{path}[{index}]"))
        return result
    return [] if _canonical(left) == _canonical(right) else [path or "<root>"]


def _row_bytes(table, row):
    row = dict(row)
    try:
        for column, expected_type in JSON_COLUMNS.get(table.name, {}).items():
            if row[column] is None:
                continue
            if isinstance(row[column], str):
                row[column] = json.loads(row[column], parse_float=Decimal, parse_int=Decimal,
                                         parse_constant=Decimal, object_pairs_hook=_unique_object)
            if not isinstance(row[column], expected_type):
                raise ValueError(f"Unexpected JSON value in {table.name}.{column}")
        return _canonical(row).encode("utf-8")
    except (ValueError, TypeError, RecursionError, ArithmeticError):
        raise MigrationError(f"Invalid data in {table.name}, record {_key(table, row)}") from None


def _summarize(tables):
    report = {}
    for table in BUSINESS_TABLES:
        rows = sorted(tables[table.name], key=lambda row: _key(table, row))
        data = sha256()
        keys = sha256()
        for row in rows:
            keys.update(_key(table, row).encode("utf-8") + b"\n")
            data.update(sha256(_row_bytes(table, row)).digest())
        report[table.name] = {"rows": len(rows), "primary_keys_sha256": keys.hexdigest(), "sha256": data.hexdigest()}
    return report


def _ordered_nodes(rows):
    by_id = {row["id"]: row for row in rows}
    done = set()
    result = []
    for row in rows:
        pending = {}
        node = row
        while node and node["id"] not in done:
            node_id, parent = node["id"], node["parent_id"]
            if node_id in pending:
                raise MigrationError(f"Cycle in workspace_nodes, record {node_id}")
            pending[node_id] = node
            if parent is not None and (parent not in by_id or by_id[parent]["workspace_id"] != node["workspace_id"]):
                raise MigrationError(f"Invalid parent in workspace_nodes, record {node_id}")
            node = by_id.get(parent)
        result.extend(reversed(pending.values()))
        done.update(pending)
    return result


def _validate_relations(tables):
    nodes = {row["id"]: row for row in tables["workspace_nodes"]}
    trash = {row["id"]: row for row in tables["trash_entries"]}
    latest = {}
    defaults = set()
    for row in tables["workspaces"]:
        if row["is_default"]:
            if row["owner_id"] in defaults:
                raise MigrationError("Multiple default Workspaces for one owner")
            defaults.add(row["owner_id"])
    for rev in tables["page_revisions"]:
        page = rev["page_id"]
        if page not in nodes or nodes[page]["kind"] != "page" or rev["revision"] < 1:
            raise MigrationError(f"Invalid revision owner, Page {page}")
        latest[page] = max(latest.get(page, 0), rev["revision"])
    for node_id, node in nodes.items():
        if node["kind"] == "page" and latest.get(node_id) != node["current_revision"]:
            raise MigrationError(f"Missing or inconsistent current revision, Page {node_id}")
        entry = node["trash_entry_id"]
        if entry is not None and (entry not in trash or trash[entry]["workspace_id"] != node["workspace_id"]):
            raise MigrationError(f"Cross-Workspace trash entry, record {node_id}")
    for entry_id, entry in trash.items():
        root = nodes.get(entry["root_node_id"])
        parent = nodes.get(entry["original_parent_id"])
        if (root is None or root["trash_entry_id"] != entry_id or root["workspace_id"] != entry["workspace_id"]
                or (parent is not None and parent["workspace_id"] != entry["workspace_id"])):
            raise MigrationError(f"Invalid trash relationship, record {entry_id}")
    for table_name, page_key in (("page_links", "source_page_id"), ("page_tags", "page_id")):
        for row in tables[table_name]:
            page = nodes.get(row[page_key])
            target = nodes.get(row.get("target_page_id"))
            if (page is None or page["workspace_id"] != row["workspace_id"] or page["kind"] != "page"
                    or (target is not None and (target["workspace_id"] != row["workspace_id"] or target["kind"] != "page"))):
                raise MigrationError(f"Invalid Page relationship in {table_name}, record {row[page_key]}")

    workspaces = {row["id"]: row for row in tables["workspaces"]}
    sessions = {row["id"]: row for row in tables["sessions"]}
    for row in tables["sessions"]:
        workspace = workspaces.get(row["workspace_id"])
        if workspace is None or workspace["owner_id"] != row["owner_id"]:
            raise MigrationError(f"Invalid Session owner or Workspace, record {row['id']}")
    run_input_snapshots = {row["id"]: row for row in tables["run_input_snapshots"]}
    for row in run_input_snapshots.values():
        session = sessions.get(row["session_id"])
        if (session is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"]
                or not isinstance(row["basis"], dict) or len(row["fingerprint"]) != 64):
            raise MigrationError(f"Invalid Run input snapshot ownership, record {row['id']}")
    turns = {row["id"]: row for row in tables["session_turns"]}
    for row in tables["session_turns"]:
        session = sessions.get(row["session_id"])
        if (session is None or not isinstance(row["capability_ids"], list)
                or not isinstance(row["search_policy"], dict)
                or row.get("run_input_snapshot_id") not in run_input_snapshots):
            raise MigrationError(f"Invalid Session Turn basis, record {row['id']}")
    messages = {row["id"]: row for row in tables["session_messages"]}
    for row in tables["session_messages"]:
        turn = turns.get(row["turn_id"])
        if turn is None or turn["session_id"] != row["session_id"]:
            raise MigrationError(f"Invalid Session message, record {row['id']}")
    for row in tables["session_message_sources"]:
        message = messages.get(row["message_id"])
        if message is None or message["retention_state"] != "source_bound":
            raise MigrationError(f"Invalid Session message source, record {row['message_id']}")
    for row in tables["session_turn_sources"]:
        turn = turns.get(row["turn_id"])
        if turn is None or turn["session_id"] != row["session_id"]:
            raise MigrationError(f"Invalid Session Turn source, record {row['turn_id']}")
    for row in tables["session_model_histories"]:
        turn = turns.get(row["turn_id"])
        if turn is None or turn["session_id"] != row["session_id"]:
            raise MigrationError(f"Invalid Session model history, record {row['turn_id']}")

    evidence = {row["id"]: row for row in tables["evidence_records"]}
    citations = {row["id"]: row for row in tables["citations"]}
    for row in tables["evidence_records"]:
        session, turn = sessions.get(row["session_id"]), turns.get(row["turn_id"])
        if (session is None or turn is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"] or turn["session_id"] != row["session_id"]):
            raise MigrationError(f"Invalid Evidence owner or Turn, record {row['id']}")
        node = nodes.get(row["page_id"])
        if node is not None and node["workspace_id"] != row["workspace_id"]:
            raise MigrationError(f"Cross-Workspace Evidence source, record {row['id']}")
    for row in tables["evidence_spans"]:
        parent = evidence.get(row["evidence_id"])
        if parent is None or parent["session_id"] != row["session_id"] or parent["turn_id"] != row["turn_id"]:
            raise MigrationError(f"Invalid Evidence span owner, record {row['evidence_id']}")
    for row in tables["citations"]:
        message, turn = messages.get(row["message_id"]), turns.get(row["turn_id"])
        if (message is None or turn is None or message["session_id"] != row["session_id"]
                or message["turn_id"] != row["turn_id"] or turn["session_id"] != row["session_id"]):
            raise MigrationError(f"Invalid Citation message anchor, record {row['id']}")
    for row in tables["citation_evidence"]:
        citation, source = citations.get(row["citation_id"]), evidence.get(row["evidence_id"])
        if (citation is None or source is None or citation["session_id"] != row["session_id"]
                or citation["turn_id"] != row["turn_id"] or source["session_id"] != row["session_id"]
                or source["turn_id"] != row["turn_id"]):
            raise MigrationError(f"Invalid Citation Evidence relation, record {row['citation_id']}")

    external_sources = {row["id"]: row for row in tables["external_evidence"]}
    for row in external_sources.values():
        session, turn = sessions.get(row["session_id"]), turns.get(row["turn_id"])
        if (session is None or turn is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"] or turn["session_id"] != row["session_id"]):
            raise MigrationError(f"Invalid external Evidence owner or Turn, record {row['id']}")
        deleted = row["deleted_at"] is not None
        content_fields = ("provider", "requested_url", "final_url", "title", "content_fingerprint", "fetched_at")
        if deleted != all(row[name] is None for name in content_fields):
            raise MigrationError(f"Invalid external Evidence deletion marker, record {row['id']}")
        if not deleted and any(row[name] is None for name in content_fields):
            raise MigrationError(f"Incomplete external Evidence source, record {row['id']}")
    citations_external = {row["id"]: row for row in tables["citations"]}
    for row in tables["external_evidence_excerpts"]:
        source = external_sources.get(row["source_id"])
        if (source is None or source["deleted_at"] is not None or source["session_id"] != row["session_id"]
                or source["turn_id"] != row["turn_id"]):
            raise MigrationError(f"Invalid external Evidence excerpt, record {row['source_id']}")
    for row in tables["citation_external_evidence"]:
        citation = citations_external.get(row["citation_id"])
        source = external_sources.get(row["external_source_id"])
        if (citation is None or source is None or citation["session_id"] != row["session_id"]
                or citation["turn_id"] != row["turn_id"] or source["session_id"] != row["session_id"]
                or source["turn_id"] != row["turn_id"]):
            raise MigrationError(f"Invalid external Citation relation, record {row['citation_id']}")
    if any(source["deleted_at"] is not None and any(
            excerpt["source_id"] == source["id"] for excerpt in tables["external_evidence_excerpts"]
    ) for source in external_sources.values()):
        raise MigrationError("Deleted external Evidence cannot retain excerpts")

    proposals = {row["id"]: row for row in tables["proposals"]}
    for row in tables["proposals"]:
        session, turn = sessions.get(row["session_id"]), turns.get(row["turn_id"])
        if (session is None or turn is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"] or turn["session_id"] != row["session_id"]):
            raise MigrationError(f"Invalid Proposal owner or Turn, record {row['id']}")
        cleared = row["content_cleared_at"] is not None
        if cleared != (row["candidate_blocks"] is None and row["rationale"] is None
                       and row["content_digest"] is None):
            raise MigrationError(f"Invalid Proposal content-cleared state, record {row['id']}")
        if cleared and row.get("candidate_document_citations") is not None:
            raise MigrationError(f"Cleared Proposal retains Citation content, record {row['id']}")
        citations = row.get("candidate_document_citations") or []
        if not isinstance(citations, list):
            raise MigrationError(f"Invalid Proposal Citation mappings, record {row['id']}")
        citation_ids = [item.get("citation_id") for item in citations if isinstance(item, dict)]
        if len(citation_ids) != len(citations) or len(citation_ids) != len(set(citation_ids)):
            raise MigrationError(f"Invalid Proposal Citation identities, record {row['id']}")
        anchors: set[str] = set()
        def find_anchors(value):
            if isinstance(value, dict):
                if value.get("type") == "folioCitation":
                    props = value.get("props")
                    if not isinstance(props, dict) or not isinstance(props.get("documentCitationId"), str):
                        raise MigrationError(f"Invalid Proposal Citation anchor, record {row['id']}")
                    anchors.add(props["documentCitationId"])
                for child in value.values():
                    find_anchors(child)
            elif isinstance(value, list):
                for child in value:
                    find_anchors(child)
        find_anchors(row["candidate_blocks"] or [])
        if not set(citation_ids) <= anchors:
            raise MigrationError(f"Proposal Citation does not bind a visible anchor, record {row['id']}")
    for row in tables["proposal_sources"]:
        proposal = proposals.get(row["proposal_id"])
        node = nodes.get(row["page_id"])
        if (proposal is None or proposal["session_id"] != row["session_id"]
                or proposal["turn_id"] != row["turn_id"] or proposal["workspace_id"] != row["workspace_id"]
                or (node is not None and node["workspace_id"] != row["workspace_id"])):
            raise MigrationError(f"Invalid Proposal source dependency, record {row['proposal_id']}")
    proposal_source_ids = {
        (row["proposal_id"], str(row["page_id"]), str(row["revision_id"]))
        for row in tables["proposal_sources"]
    }
    external_sources_by_id = {str(row["id"]): row for row in tables["external_evidence"]}
    external_quotes = {(str(row["source_id"]), row["quote"]) for row in tables["external_evidence_excerpts"]}
    for row in tables["proposals"]:
        for citation in row.get("candidate_document_citations") or []:
            sources = citation.get("sources")
            if not isinstance(sources, list) or not sources:
                raise MigrationError(f"Invalid Proposal Citation sources, record {row['id']}")
            for source in sources:
                if source.get("source_kind") == "internal":
                    identity = (row["id"], str(source.get("page_id")), str(source.get("revision_id")))
                    if identity not in proposal_source_ids:
                        raise MigrationError(f"Unbound Proposal Citation source, record {row['id']}")
                elif source.get("source_kind") == "external":
                    external = external_sources_by_id.get(str(source.get("source_id")))
                    if (external is None or external["session_id"] != row["session_id"]
                            or external["turn_id"] != row["turn_id"] or external["deleted_at"] is not None
                            or not source.get("excerpt")
                            or (str(source.get("source_id")), source.get("excerpt")) not in external_quotes):
                        raise MigrationError(f"Invalid external Proposal Citation source, record {row['id']}")
                else:
                    raise MigrationError(f"Unknown Proposal Citation source type, record {row['id']}")
    for row in tables["proposal_evidence"]:
        proposal, source = proposals.get(row["proposal_id"]), evidence.get(row["evidence_id"])
        if (proposal is None or source is None or proposal["session_id"] != row["session_id"]
                or proposal["turn_id"] != row["turn_id"] or source["session_id"] != row["session_id"]
                or source["turn_id"] != row["turn_id"]):
            raise MigrationError(f"Invalid Proposal Evidence dependency, record {row['proposal_id']}")

    for row in tables["agent_runs"]:
        session = sessions.get(row["session_id"])
        if (session is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"]
                or session["context_id"] != row["context_id"]
                or row.get("run_input_snapshot_id") not in run_input_snapshots):
            raise MigrationError(f"Invalid Run owner or Session, record {row['id']}")
        if row["status"] in {"created", "preparing", "running", "committing"}:
            raise MigrationError("SQLite migration requires all Agent Runs to be terminal")
        if row["status"] not in {"succeeded", "partial", "failed", "cancelled"}:
            raise MigrationError(f"Invalid Run lifecycle state, record {row['id']}")

    plans = {row["id"]: row for row in tables["curation_plans"]}
    nodes_by_string_id = {str(node_id): node for node_id, node in nodes.items()}
    revisions_by_id = {str(row["revision_id"]): row for row in tables["page_revisions"]}
    for row in plans.values():
        session, turn = sessions.get(row["session_id"]), turns.get(row["turn_id"])
        if (session is None or turn is None or session["owner_id"] != row["owner_id"]
                or session["workspace_id"] != row["workspace_id"]
                or turn["session_id"] != row["session_id"] or turn["run_id"] != row["run_id"]
                or not isinstance(row["scope_basis"], list) or len(row["basis_fingerprint"]) != 64
                or len(row["candidate_fingerprint"]) != 64
                or row["status"] not in {"pending", "partial", "completed", "rejected", "expired"}
                or row["expires_at"] <= row["created_at"]):
            raise MigrationError(f"Invalid Curation plan owner, Turn or state, record {row['id']}")
        scope = set()
        for source in row["scope_basis"]:
            if not isinstance(source, dict):
                raise MigrationError(f"Invalid Curation scope source, record {row['id']}")
            try:
                identity = (source["page_id"], source["revision_id"], source["revision_number"])
            except KeyError:
                raise MigrationError(f"Incomplete Curation scope source, record {row['id']}") from None
            revision = revisions_by_id.get(str(identity[1]))
            node = nodes_by_string_id.get(str(identity[0]))
            if (node is not None and (node["workspace_id"] != row["workspace_id"] or node["kind"] != "page")):
                raise MigrationError(f"Cross-Workspace Curation scope source, record {row['id']}")
            if revision is not None and (str(revision["page_id"]) != str(identity[0])
                                         or revision["revision"] != identity[2]):
                raise MigrationError(f"Mismatched Curation scope Revision, record {row['id']}")
            scope.add(tuple(map(str, identity)))

    for row in tables["curation_actions"]:
        plan = plans.get(row["plan_id"])
        if (plan is None or row["action_type"] not in {"set_tag", "move_node", "rename_node", "proposal_review"}
                or row["status"] not in {"pending", "applied", "stale", "unavailable", "rejected", "expired"}
                or not isinstance(row["source_basis"], list)):
            raise MigrationError(f"Invalid Curation action owner or state, record {row['id']}")
        target = nodes_by_string_id.get(str(row["target_id"]))
        if target is not None and target["workspace_id"] != plan["workspace_id"]:
            raise MigrationError(f"Cross-Workspace Curation target, record {row['id']}")
        for source in row["source_basis"]:
            if not isinstance(source, dict):
                raise MigrationError(f"Invalid Curation action source, record {row['id']}")
            try:
                identity = tuple(map(str, (
                    source["page_id"], source["revision_id"], source["revision_number"],
                )))
            except KeyError:
                raise MigrationError(f"Incomplete Curation action source, record {row['id']}") from None
            if identity not in scope:
                raise MigrationError(f"Curation action source is outside plan scope, record {row['id']}")
            revision = revisions_by_id.get(str(identity[1]))
            if revision is not None and (str(revision["page_id"]) != identity[0]
                                         or str(revision["revision"]) != identity[2]):
                raise MigrationError(f"Mismatched Curation action Revision, record {row['id']}")
        if row["status"] != "pending" and (row["operation"] is not None or row["target_basis"] is not None):
            raise MigrationError(f"Terminal Curation action retains executable content, record {row['id']}")


def _check_target_constraints(connection, schema):
    inspector = inspect(connection)
    for table in BUSINESS_TABLES:
        primary_key = inspector.get_pk_constraint(table.name, schema=schema)["constrained_columns"]
        if primary_key != [column.name for column in table.primary_key]:
            raise MigrationError(f"Target primary key differs for {table.name}")
        expected = {
            (tuple(fk.column_keys), schema, fk.referred_table.name,
             tuple(item.column.name for item in fk.elements), fk.ondelete)
            for fk in table.foreign_key_constraints
        }
        actual = {
            (tuple(fk["constrained_columns"]), fk["referred_schema"] or schema, fk["referred_table"],
             tuple(fk["referred_columns"]), fk["options"].get("ondelete"))
            for fk in inspector.get_foreign_keys(table.name, schema=schema, postgresql_ignore_search_path=True)
        }
        if actual != expected:
            raise MigrationError(f"Target foreign keys differ for {table.name}")


@dataclass
class FrozenSnapshot:
    source: Path
    source_revision: str
    tables: dict
    summary: dict
    _lock: sqlite3.Connection
    _file_identity: tuple[int, int]

    def assert_held(self):
        try:
            meta = self.source.stat()
            held = self._lock.in_transaction and (meta.st_dev, meta.st_ino) == self._file_identity
        except (OSError, sqlite3.Error):
            held = False
        if not held:
            raise MigrationError("SQLite freeze was lost. Capture and verify a new snapshot")


@contextmanager
def frozen_snapshot(source: Path, destination: Path, *, timeout=3.0):
    source = source.resolve(strict=True)
    destination = destination.absolute()
    if destination.exists():
        raise MigrationError("Snapshot output already exists")
    uri = source.as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=timeout)) as lock:
        meta = source.stat()
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            raise MigrationError("Cannot freeze SQLite. Drain existing writers and retry") from None
        with destination.open("xb"):
            pass
        _backup(source, destination, timeout)
        version = _inspect_sqlite(destination)
        if version != REVISION:
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["database_url"] = URL.create("sqlite", database=str(destination)).render_as_string()
            try:
                command.upgrade(config, REVISION)
            except (RuntimeError, SQLAlchemyError) as error:
                raise MigrationError(str(error)) from None
            _inspect_sqlite(destination)
        snapshot_engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(
            destination.as_uri() + "?mode=ro", uri=True), poolclass=NullPool, hide_parameters=True)
        try:
            with snapshot_engine.connect() as connection:
                tables = _read_tables(connection)
        finally:
            snapshot_engine.dispose()
        tables["workspace_nodes"] = _ordered_nodes(tables["workspace_nodes"])
        _validate_relations(tables)
        snapshot = FrozenSnapshot(source, version, tables, _summarize(tables), lock, (meta.st_dev, meta.st_ino))
        snapshot.assert_held()
        yield snapshot


@dataclass
class Target:
    engine: Engine
    database: str
    schema: str

    @classmethod
    def from_dsn(cls, dsn, database, schema="public"):
        url = make_url(dsn)
        if url.drivername != "postgresql+psycopg" or not database or url.database != database or not schema:
            raise MigrationError("Specify an explicit matching PostgreSQL database and schema")
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
        return cls(engine, database, schema)

    def _lock_and_read(self, connection, *, verify_only=False):
        connection.exec_driver_sql("SET LOCAL lock_timeout = '3s'")
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        # PostgreSQL fails rather than letting RLS silently hide a target row during comparison.
        connection.exec_driver_sql("SET LOCAL row_security = off")
        actual = connection.execute(text("SELECT current_database(), current_schema()")).one()
        if tuple(actual) != (self.database, self.schema):
            raise MigrationError("Connected PostgreSQL database or schema differs from explicit target")
        tables = [table.name for table in BUSINESS_TABLES] + list(POSTGRES_ONLY_TABLES) + ["alembic_version"]
        if set(inspect(connection).get_table_names(schema=self.schema)) != set(tables):
            raise MigrationError(f"Target must have only the dedicated Folio {REVISION} application schema")
        quote = connection.dialect.identifier_preparer.quote_identifier
        qualified = ", ".join(f"{quote(self.schema)}.{quote(table)}" for table in sorted(tables))
        mode = "ACCESS SHARE" if verify_only else "SHARE ROW EXCLUSIVE"
        connection.exec_driver_sql(f"LOCK TABLE {qualified} IN {mode} MODE")
        # Pin table resolution and exclude implicit pg_temp shadow tables.
        connection.exec_driver_sql(f"SET LOCAL search_path = pg_catalog, {quote(self.schema)}, pg_temp")
        if connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all() != [REVISION]:
            raise MigrationError(f"Target Alembic revision must be {REVISION}")
        _check_target_constraints(connection, self.schema)
        rows = _read_tables(connection)
        for table_name in POSTGRES_ONLY_TABLES:
            qualified_table = f"{quote(self.schema)}.{quote(table_name)}"
            if connection.exec_driver_sql(f"SELECT 1 FROM {qualified_table} LIMIT 1").first():
                raise MigrationError("Target Retrieval projection must be empty before Knowledge migration")
        return rows

    def copy(self, snapshot: FrozenSnapshot):
        """Check, copy and compare all business tables within one PostgreSQL transaction."""
        snapshot.assert_held()
        try:
            with self.engine.connect() as connection:
                with connection.begin():
                    initial = self._lock_and_read(connection)
                    if _summarize(initial) == snapshot.summary:
                        status = "already_matches"
                    else:
                        self._copy_into_bootstrap(connection, initial, snapshot)
                        copied_summary = _summarize(_read_tables(connection))
                        if copied_summary != snapshot.summary:
                            changed = sorted(name for name, expected in snapshot.summary.items()
                                             if copied_summary.get(name) != expected)
                            copied_rows = _read_tables(connection)
                            details = []
                            for table_name in changed:
                                expected_rows = {_key(next(table for table in BUSINESS_TABLES
                                                           if table.name == table_name), row): row
                                                 for row in snapshot.tables[table_name]}
                                actual_rows = {_key(next(table for table in BUSINESS_TABLES
                                                         if table.name == table_name), row): row
                                               for row in copied_rows[table_name]}
                                for row_key in expected_rows.keys() & actual_rows.keys():
                                    left, right = expected_rows[row_key], actual_rows[row_key]
                                    for column in left.keys() | right.keys():
                                        details.extend(f"{table_name}.{column}{suffix}"
                                                       for suffix in _difference_paths(
                                                           left.get(column), right.get(column), ""))
                            raise MigrationError(
                                "PostgreSQL differs from the frozen SQLite snapshot in: "
                                + ", ".join(sorted(set(details)) or changed)
                            )
                        status = "copied"
                    snapshot.assert_held()
        except SQLAlchemyError:
            raise MigrationError("Target transaction failed or commit is unknown. Verify or retry with a frozen source") from None
        return self._report(snapshot, status)

    @staticmethod
    def _copy_into_bootstrap(connection, initial, snapshot):
        samples = initial["demo_notes"]
        allow_seed = len(samples) == 1 and sha256(_row_bytes(NoteRow.__table__, samples[0])).hexdigest() == BOOTSTRAP_SAMPLE
        if any(rows for name, rows in initial.items() if name != "demo_notes") or (samples and not allow_seed):
            raise MigrationError("Target conflict: existing business rows or modified Demo seed")
        if allow_seed:
            connection.execute(NoteRow.__table__.delete().where(NoteRow.__table__.c.id == "sample"))
        for table in BUSINESS_TABLES:
            statement = table.insert()
            json_columns = JSON_COLUMNS.get(table.name, {})
            if json_columns:
                statement = statement.values(**{
                    name: cast(bindparam(name, type_=Text), JSONB) for name in json_columns
                })
            for row in snapshot.tables[table.name]:
                values = {
                    key: (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC)
                    if isinstance(value, datetime) else value for key, value in row.items()
                }
                for json_column in json_columns:
                    values[json_column] = _canonical(values[json_column])
                try:
                    connection.execute(statement, values)
                except (SQLAlchemyError, ValueError):
                    raise MigrationError(f"PostgreSQL rejected {table.name}, record {_key(table, row)}") from None

    def verify(self, snapshot: FrozenSnapshot):
        """Read-only comparison before switching business writes."""
        snapshot.assert_held()
        with self.engine.connect() as connection, connection.begin():
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if _summarize(self._lock_and_read(connection, verify_only=True)) != snapshot.summary:
                raise MigrationError("PostgreSQL differs from the frozen SQLite snapshot")
        snapshot.assert_held()
        return self._report(snapshot, "verified")

    @staticmethod
    def _report(snapshot, status):
        return {"status": status, "source_revision": snapshot.source_revision, "copy_revision": REVISION,
                "tables": snapshot.summary}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True, help="New protected SQLite backup path")
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--target-schema", required=True)
    parser.add_argument("--confirm-offline-dedicated-target", action="store_true", required=True)
    args = parser.parse_args()
    target = None
    try:
        if not os.environ.get("FOLIO_MIGRATION_TARGET_URL"):
            raise MigrationError("Set FOLIO_MIGRATION_TARGET_URL explicitly")
        target = Target.from_dsn(os.environ["FOLIO_MIGRATION_TARGET_URL"], args.target_database, args.target_schema)
        with frozen_snapshot(args.source, args.snapshot) as snapshot:
            print(json.dumps(target.copy(snapshot), indent=2), flush=True)
            print("SQLite remains write-locked. Follow the read-only cutover runbook.", file=stderr)
            while True:
                action = input("verify / source-offline / cancel> ").strip()
                if action == "verify":
                    print(json.dumps(target.verify(snapshot), indent=2), flush=True)
                elif action == "source-offline":
                    print(json.dumps(target.verify(snapshot), indent=2), flush=True)
                    return 0
                elif action == "cancel":
                    print("Session ended. A future attempt needs a new frozen snapshot.", file=stderr)
                    return 1
    except (EOFError, KeyboardInterrupt):
        print("Freeze released. Capture a new snapshot before any new cutover attempt.", file=stderr)
        return 1
    except MigrationError as error:
        print(str(error), file=stderr)
        return 1
    except (OSError, sqlite3.Error, SQLAlchemyError, ValueError):
        print("Migration failed. Check input paths, schema and connectivity without exposing credentials.", file=stderr)
        return 1
    finally:
        if target is not None:
            target.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
