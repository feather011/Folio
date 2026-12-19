"""在新的隔离 PostgreSQL schema 建立并核验四个评测工作区。"""
import json
import math
import os
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from eval.aq02.dataset import directory, require, write
from eval.aq02.records import digest_conditions
from eval.aq02.seed import database_url, isolated, profile
from eval.aq06.final_retest_fixture import build_workspaces
from folio.agent_runtime.contracts import ActorIdentity
from folio.document_citation_service import resolve_document_citation
from folio.evidence_domain import EvidenceCandidate, EvidenceSpan, validate_candidate
from folio.knowledge_tree import KnowledgeTreeService, PageRevisionRow
from folio.page_links import PageLinkRow
from folio.retrieval_models import IndexChunk, IndexChunkSource, IndexGeneration, IndexJob, PageIndexState
from folio.retrieval_worker import RetrievalWorker
from tests.db import migrate


def snapshot(engine, fixtures, environment):
    result = {}
    with Session(engine) as db:
        for name, entry in fixtures.items():
            actor = entry["actor"]
            rows = {}
            for label, page_id in entry["pages"].items():
                page = KnowledgeTreeService(engine).read_page(actor.owner_id, actor.workspace_id, page_id)
                revision = db.get_one(PageRevisionRow, (page_id, page.version))
                state = db.get(PageIndexState, (actor.workspace_id, page_id, environment["profile"]["key"]))
                require(state is not None and state.active_generation_id is not None, "index not ready")
                generation = db.get_one(IndexGeneration, state.active_generation_id)
                job = db.get_one(IndexJob, generation.job_id)
                require(generation.status == "active" and generation.revision == page.version
                        and state.desired_revision == page.version and job.status == "succeeded"
                        and job.fence == generation.claim_fence
                        and generation.config_fingerprint == state.config_fingerprint
                        and generation.input_fingerprint == state.desired_input_fingerprint
                        and generation.intent_seq == state.intent_seq
                        and generation.lifecycle_seq == state.lifecycle_seq, "index stale")
                chunks = db.scalars(select(IndexChunk).where(IndexChunk.generation_id == generation.id)
                                    .order_by(IndexChunk.ordinal)).all()
                require(len(chunks) == generation.chunk_count and bool(chunks), "chunks unavailable")
                refs = []
                for chunk in chunks:
                    require(len(chunk.embedding) == environment["profile"]["dimensions"]
                            and all(math.isfinite(x) for x in chunk.embedding)
                            and any(chunk.embedding), "invalid embedding")
                    sources = db.scalars(select(IndexChunkSource).where(IndexChunkSource.chunk_id == chunk.id)
                                         .order_by(IndexChunkSource.occurrence_ordinal,
                                                   IndexChunkSource.span_ordinal)).all()
                    require(bool(sources), "missing chunk source")
                    for source in sources:
                        validate_candidate(EvidenceCandidate(page_id=page_id, revision_id=revision.revision_id,
                            granularity="fragment", retention_basis="cited", spans=(EvidenceSpan(
                                block_id=source.block_id, block_path=tuple(source.block_path),
                                text_path=tuple(source.text_path), start_cp=source.start_cp, end_cp=source.end_cp,
                                fragment_hash=source.fragment_hash),)), page.blocks)
                    refs.append([chunk.content_hash, digest_conditions(list(chunk.embedding)),
                                 [[s.block_id, s.block_path, s.text_path,
                                                       s.start_cp, s.end_cp, s.fragment_hash] for s in sources]])
                rows[label] = {"page_id": str(page_id), "revision": page.version,
                               "revision_id": str(revision.revision_id),
                               "blocks_sha256": digest_conditions(page.blocks),
                               "tags": sorted(x.name for x in KnowledgeTreeService(engine).list_tags(
                                   actor.owner_id, actor.workspace_id, page_id)),
                               "index_sha256": digest_conditions(refs), "chunks": len(chunks)}
            if name == "cursor-rich-text":
                item = resolve_document_citation(db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                    page_id=entry["pages"]["target"], revision=rows["target"]["revision"],
                    citation_id=entry["citation_id"])
                require(item.status == "available" and item.sources[0].page_id == entry["pages"]["source"],
                        "citation unavailable")
            if name == "relationship-advice":
                link = db.get(PageLinkRow, (actor.workspace_id, entry["pages"]["索引"], entry["pages"]["引用"]))
                require(link is not None and rows["索引"]["tags"] == ["检索"]
                        and rows["引用"]["tags"] == [], "structure drift")
            result[name] = {"owner": str(actor.owner_id), "workspace": str(actor.workspace_id), "pages": rows,
                            "citation_id": str(entry["citation_id"]) if entry.get("citation_id") else None}
    return result


def reopen(name):
    from eval.aq02.dataset import read
    state = read(directory(name) / "seed.json")
    engine, settings = isolated(os.environ["AQ02_PG_DSN"], state["schema"])
    try:
        require(state["environment"] == profile() | settings, "environment changed")
        fixtures = {}
        for name, item in state["workspaces"].items():
            fixtures[name] = {"actor": ActorIdentity(owner_id=UUID(item["owner"]),
                                                       workspace_id=UUID(item["workspace"])),
                              "pages": {key: UUID(row["page_id"]) for key, row in item["pages"].items()}}
            if item["citation_id"]:
                fixtures[name]["citation_id"] = UUID(item["citation_id"])
        current = snapshot(engine, fixtures, state["environment"])
        require(current == state["workspaces"] and digest_conditions(current) == state["snapshot_sha256"],
                "fixture or index changed")
        return engine, state, fixtures
    except Exception:
        engine.dispose()
        raise


def seed(name):
    destination = directory(name)
    require(not destination.exists(), "fixture output already exists")
    environment = profile()
    raw = os.environ["AQ02_PG_DSN"]
    admin = create_engine(database_url(raw), hide_parameters=True, connect_args={"connect_timeout": 5})
    schema = "folio_aq02_" + uuid4().hex
    destination.mkdir(parents=True, exist_ok=False)
    write(destination / "started.json", {"schema": schema, "status": "started"})
    try:
        with admin.begin() as db:
            db.execute(CreateSchema(schema))
    finally:
        admin.dispose()
    migrate(database_url(raw, schema).render_as_string(hide_password=False))
    engine, settings = isolated(raw, schema)
    try:
        fixtures = build_workspaces(engine)
        with engine.begin() as db:
            db.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE status='queued'"))
        worker = RetrievalWorker(engine, worker_id="aq06-final-retest")
        outcomes = []
        for _ in range(100):
            outcome = worker.run_once()
            outcomes.append(outcome)
            if outcome in (None, "idle"):
                break
        write(destination / "worker.json", outcomes)
        data = snapshot(engine, fixtures, environment)
        state = {"schema": schema, "environment": environment | settings, "workspaces": data,
                 "snapshot_sha256": digest_conditions(data)}
        write(destination / "seed.json", state)
        return state
    finally:
        engine.dispose()


if __name__ == "__main__":
    import sys
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected a new fixture name")
        result = seed(sys.argv[1])
        print(json.dumps({"schema": result["schema"], "snapshot_sha256": result["snapshot_sha256"],
                          "workspaces": len(result["workspaces"])}, ensure_ascii=False))
    except Exception as error:
        print("Final Retest seed stopped:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
