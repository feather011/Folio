"""Fresh schema only. Never migrate, drop or reseed a supplied schema."""
import hashlib
import math
import os
import re
from dataclasses import asdict
from uuid import UUID, uuid4

import httpx
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from .dataset import MANIFEST, blocks, inputs, read, require, write
from .records import digest_conditions
from folio.knowledge_tree import (KnowledgeItemNotFound, KnowledgeTreeService, NodeCreate, PageEdit,
                                  PageRevisionRow, TagName, WorkspaceNodeRow)
from folio.retrieval_config import MODEL_NAME, profile_from_environment
from folio.retrieval_models import IndexChunk, IndexChunkSource, IndexGeneration, IndexJob, PageIndexState
from folio.retrieval_tokenizer import load_tokenizer
from folio.retrieval_worker import RetrievalWorker
from folio.workspaces import WorkspaceService
from tests.db import migrate


def database_url(raw, schema=None):
    url = make_url(raw)
    require(url.drivername == "postgresql+psycopg" and url.host == "127.0.0.1"
            and url.database in ("folio_test", "folio_final03") and url.port not in (None, 5432)
            and not url.query, "explicit local isolated PostgreSQL required")
    if schema is None:
        return url
    require(re.fullmatch("folio_aq02_[0-9a-f]{32}", schema), "unsafe schema")
    return url.update_query_dict({"options": f"-csearch_path={schema},public"})


def profile():
    require(os.getenv("FOLIO_OLLAMA_URL", "http://127.0.0.1:11434") == "http://127.0.0.1:11434",
            "local Ollama only")
    load_tokenizer()
    config = profile_from_environment("postgresql")
    with httpx.Client(trust_env=False, timeout=5) as client:
        models = client.get("http://127.0.0.1:11434/api/tags").raise_for_status().json()["models"]
        require(any(m["name"] == MODEL_NAME and m["digest"] == config.model_digest for m in models),
                "pinned embedding missing")
        version = client.get("http://127.0.0.1:11434/api/version").raise_for_status().json()["version"]
    return {"profile": asdict(config), "ollama": version}


def isolated(raw, schema):
    url = database_url(raw, schema)
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})
    with engine.connect() as db:
        require(db.scalar(text("select current_schema()")) == schema, "schema mismatch")
        extensions = dict(db.execute(text("select extname, extversion from pg_extension "
                                          "where extname in ('vector','pg_trgm')")).all())
        require(len(extensions) == 2, "missing PG extensions")
        # 不能让缺表或失效的 search_path 回退到 public 中的业务表。
        names = set(db.scalars(text("select tablename from pg_tables where schemaname=current_schema()")))
        from folio.sqlite_to_postgres import BUSINESS_TABLES, POSTGRES_ONLY_TABLES, REVISION
        required = {table.name for table in BUSINESS_TABLES} | set(POSTGRES_ONLY_TABLES) | {"alembic_version"}
        require(required <= names and db.scalars(text("select version_num from alembic_version")).all()
                == [REVISION], "incomplete isolated schema")
        settings = {"postgres": db.scalar(text("show server_version")), "extensions": extensions}
    return engine, settings


def index_entry(db, page, node, profile_data):
    config = profile_data["profile"]
    state = db.get(PageIndexState, (node.workspace_id, node.id, config["key"]))
    require(state and state.active_generation_id, "index not ready")
    gen = db.get(IndexGeneration, state.active_generation_id)
    require(gen and gen.status == "active" and gen.revision == node.current_revision == state.desired_revision
            and gen.config_fingerprint == state.config_fingerprint == config["config_fingerprint"]
            and gen.input_fingerprint == state.desired_input_fingerprint
            and gen.title_hash == state.desired_title_hash
            and all(getattr(gen, k) == getattr(state, k)
                    for k in ("workspace_id","page_id","profile_key","intent_seq","lifecycle_seq")), "stale generation")
    job = db.get(IndexJob, gen.job_id)
    require(job and job.status == "succeeded" and job.fence == gen.claim_fence, "job not successful")
    chunks = db.scalars(select(IndexChunk).where(IndexChunk.generation_id == gen.id)
                        .order_by(IndexChunk.ordinal)).all()
    require(len(chunks) == gen.chunk_count > 0, "chunk count")
    rows, covered = [], set()
    canonical = blocks(page)
    for chunk in chunks:
        require(len(chunk.embedding) == config["dimensions"] and any(chunk.embedding)
                and all(math.isfinite(x) for x in chunk.embedding), "invalid embedding")
        sources = db.scalars(select(IndexChunkSource).where(IndexChunkSource.chunk_id == chunk.id)
                             .order_by(IndexChunkSource.occurrence_ordinal, IndexChunkSource.span_ordinal)).all()
        require(sources, "missing chunk sources")
        refs = []
        for src in sources:
            block = canonical[src.block_path[0]]
            body = block["content"][0]["text"]
            require(src.block_path == [src.block_path[0]] and src.block_id == block["id"]
                    and src.text_path == ["content",0,"text"] and 0 <= src.start_cp < src.end_cp <= len(body)
                    and hashlib.sha256(body[src.start_cp:src.end_cp].encode()).hexdigest() == src.fragment_hash,
                    "invalid chunk locator")
            covered.add(src.block_id)
            refs.append([src.block_id, src.start_cp, src.end_cp, src.fragment_hash])
        rows.append([chunk.ordinal, chunk.body, chunk.content_hash, chunk.input_hash,
                     digest_conditions(chunk.embedding), refs])
    require(covered == {b["id"] for b in canonical}, "missing indexed blocks")
    return digest_conditions(rows), str(gen.id), len(rows)


def snapshot(engine, state, pages):
    owner, space = UUID(state["owner"]), UUID(state["workspace"])
    tree = KnowledgeTreeService(engine)
    nodes = {n.id:n for n in tree.list_nodes(owner, space)}
    require(len(nodes) == len(pages)+len(state["folders"]), "unexpected tree")
    try:
        tree.list_nodes(uuid4(), space)
    except KnowledgeItemNotFound:
        pass
    else:
        raise ValueError("foreign owner accepted")
    mapping, fingerprints = {}, {}
    with Session(engine) as db:
        for key, page in pages.items():
            pid = UUID(state["ids"][key])
            node = db.get(WorkspaceNodeRow, pid)
            folder = UUID(state["folders"][page["folder"]])
            rev = db.get(PageRevisionRow, (pid, 2))
            require(pid in nodes and nodes[folder].title == page["folder"] and node.parent_id == folder
                    and node.title == page["title"] and node.current_revision == 2 and rev.blocks == blocks(page)
                    and sorted(t.name for t in tree.list_tags(owner,space,pid)) == sorted(page["tags"]),
                    "knowledge drift")
            fingerprint, generation, count = index_entry(db, page, node, state["environment"])
            fingerprints[key] = fingerprint
            mapping[key] = dict(page_id=str(pid), revision_id=str(rev.revision_id), revision=2,
                                block_ids=[b["id"] for b in rev.blocks], body_sha256=digest_conditions(rev.blocks),
                                generation_id=generation, chunk_count=count)
    return {"pages":mapping, "index_sha256":digest_conditions(fingerprints)}


def seed(directory, split):
    pages, _ = inputs(split)
    raw = os.environ["AQ02_PG_DSN"]
    admin = create_engine(database_url(raw), hide_parameters=True, connect_args={"connect_timeout":5})
    environment = profile()
    schema = "folio_aq02_" + uuid4().hex
    directory.mkdir(parents=True, exist_ok=False)
    write(directory/"started.json", dict(schema=schema, split=split, manifest=MANIFEST))
    with admin.begin() as db:
        db.execute(CreateSchema(schema))
    admin.dispose()
    migrate(database_url(raw,schema).render_as_string(hide_password=False))
    engine, settings = isolated(raw, schema)
    try:
        owner = uuid4()
        space = WorkspaceService(engine).ensure_default(owner).id
        tree = KnowledgeTreeService(engine)
        folders, tags, ids = {}, {}, {}
        for key, page in pages.items():
            folder = page["folder"]
            if folder not in folders:
                folders[folder] = str(tree.create_node(owner, space, NodeCreate(kind="folder", title=folder)).id)
            pid = tree.create_node(owner, space, NodeCreate(kind="page", title=page["title"],
                                                          parent_id=UUID(folders[folder]))).id
            ids[key] = str(pid)
            tree.save_page(owner, space, pid, PageEdit(version=1, blocks=blocks(page)))
            for name in page["tags"]:
                if name not in tags:
                    tags[name] = tree.write_tag(owner, space, TagName(name=name)).id
                tree.set_page_tag(owner, space, pid, tags[name], True)
        with engine.begin() as db:
            db.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE status='queued'"))
        worker = RetrievalWorker(engine, worker_id="aq02-synthetic")
        outcomes = []
        for _ in range(len(pages)*4):
            outcome = worker.run_once()
            outcomes.append(outcome)
            if outcome in (None, "idle"):
                break
        write(directory/"worker.json", outcomes)
        state = dict(schema=schema, split=split, manifest=MANIFEST, owner=str(owner), workspace=str(space),
                     folders=folders, ids=ids, environment=environment | settings)
        state.update(snapshot(engine,state,pages))
        write(directory/"seed.json", state)
        return state
    finally:
        engine.dispose()


def reopen(directory, split):
    state = read(directory/"seed.json")
    require(state["manifest"] == MANIFEST and state["split"] == split, "wrong release or split")
    pages, _ = inputs(split)
    engine, settings = isolated(os.environ["AQ02_PG_DSN"],state["schema"])
    require(state["environment"] == profile() | settings, "environment changed")
    validate_snapshot(engine,state,pages)
    return engine, state


def validate_snapshot(engine,state,pages):
    now = snapshot(engine,state,pages)
    require(all(state[k] == v for k,v in now.items()), "seed or index changed")
