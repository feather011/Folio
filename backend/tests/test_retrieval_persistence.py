from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import create_engine, inspect, literal, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, WorkspaceNodeRow
from folio.retrieval_models import IndexChunk, IndexChunkSource, IndexGeneration, IndexJob, PageIndexState
from folio.retrieval_store import (
    Chunk, DesiredInput, IndexConflict, IndexStore, Scope, Source, manifest_digest, text_hash,
)
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_page_versions import make_blocks


def parallel(run):
    start = Barrier(2, timeout=10)

    def call(worker):
        start.wait()
        return run(worker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(call, ("a", "b")))


def test_sqlite_upgrade_and_downgrade_preserve_knowledge(tmp_path):
    url = f"sqlite:///{(tmp_path / 'knowledge.sqlite').as_posix()}"
    config = migrate(url, "0016")
    engine = create_engine(url)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    service = KnowledgeTreeService(engine)
    page = service.create_node(owner, workspace.id, NodeCreate(kind="page", title="中文索引"))
    service.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=make_blocks("保留正文")))
    with engine.connect() as conn:
        seed = conn.execute(text("SELECT * FROM demo_notes")).all()
    command.downgrade(config, "0008")
    assert service.read_page(owner, workspace.id, page.id).version == 2
    command.downgrade(config, "0007")
    for revision in ("0007", "0006"):
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == revision
            assert conn.execute(text("SELECT * FROM demo_notes")).all() == seed
            assert "index_generations" not in inspect(conn).get_table_names()
        if revision == "0007":
            command.downgrade(config, "0006")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_revision FROM workspace_nodes WHERE id=:id"),
                            {"id": page.id.hex}).scalar_one() == 2
        assert conn.execute(text("SELECT count(*) FROM page_revisions WHERE page_id=:id"),
                            {"id": page.id.hex}).scalar_one() == 2
    command.upgrade(config, "head")
    assert service.read_page(owner, workspace.id, page.id).version == 2
    assert service.search_pages(owner, workspace.id, "留")[0].page_id == page.id
    engine.dispose()


@pytest.fixture
def index_db(database):
    migrate(database)
    engine = create_engine(database, hide_parameters=True)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Notes"))
    blocks = make_blocks("same 😀")
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=blocks))
    yield engine, owner, Scope(workspace.id, page.id, "profile-a"), blocks
    engine.dispose()


def desired(revision=2, title="Notes", lifecycle=1):
    return DesiredInput(revision, text_hash(title), lifecycle, text_hash("configuration"),
                        text_hash(f"{title}:{revision}:{lifecycle}"))


def chunk(blocks, ordinal=0):
    value = "same 😀"
    return Chunk(ordinal, value, (1.0,) + (0.0,) * 1023, text_hash(value), (
        Source(0, 0, blocks[0]["id"], (0,), ("content", 0, "text"), 0, len(value), text_hash(value)),
    ))


def execute(engine, method, *args, **kwargs):
    with Session(engine) as session, session.begin():
        return getattr(IndexStore(session), method)(*args, **kwargs)


def expire(engine, job_id):
    with engine.begin() as conn:
        conn.execute(text("UPDATE index_jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=:id"),
                     {"id": job_id})


def complete(engine, lease, chunks):
    generation = execute(engine, "begin_generation", lease, len(chunks), manifest_digest(chunks))
    execute(engine, "write_chunks", lease, generation, chunks)
    execute(engine, "activate", lease, generation)
    return generation


@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
class TestPostgresIndex:
    def test_concurrent_enqueue_and_unique_constraint(self, index_db):
        engine, owner, scope, _ = index_db
        jobs = parallel(lambda _: execute(engine, "record_intent", scope, desired(), debounce=0))
        assert jobs[0] == jobs[1]
        with Session(engine) as session:
            job = session.get(IndexJob, jobs[0])
            assert job.status == "queued"
            with pytest.raises(IntegrityError) as refused, session.begin_nested():
                columns = list(IndexJob.__table__.columns)
                session.execute(IndexJob.__table__.insert().from_select(
                    columns, select(*(literal(uuid4()) if column.name == "id" else column for column in columns))
                    .where(IndexJob.id == job.id),
                ))
            assert refused.value.orig.diag.constraint_name == "uq_index_job_current"

    def test_rebuild_response_replay_conflict_and_new_command(self, index_db):
        engine, owner, scope, blocks = index_db
        assert execute(engine, "intent_version", owner, scope) == 0
        with Session(engine) as session:
            assert session.get(PageIndexState, scope.key) is None
        ids = parallel(lambda _: execute(engine, "rebuild", owner, scope, 0, desired()).job_id)
        assert ids[0] == ids[1]
        lease = execute(engine, "claim", "a")
        complete(engine, lease, (chunk(blocks),))
        replay = execute(engine, "rebuild", owner, scope, 0, desired())
        assert (replay.job_id, replay.status, replay.replayed) == (lease.job_id, "succeeded", True)
        assert execute(engine, "intent_version", owner, scope) == 1
        with pytest.raises(IndexConflict):
            execute(engine, "rebuild", uuid4(), scope, 1, desired())
        assert execute(engine, "rebuild", owner, scope, 1, desired()).job_id != replay.job_id
        with pytest.raises(IndexConflict, match="in_progress"):
            execute(engine, "rebuild", owner, scope, 2, desired())
        with engine.begin() as conn:
            conn.execute(IndexJob.__table__.delete().where(IndexJob.id == replay.job_id))
        with pytest.raises(IndexConflict, match="intent_changed"):
            execute(engine, "rebuild", owner, scope, 0, desired())

    def test_manual_retry_is_unique_and_old_intent_cannot_requeue(self, index_db):
        engine, owner, scope, _ = index_db
        failed = execute(engine, "record_intent", scope, desired(), debounce=0)
        lease = execute(engine, "claim", "worker")
        execute(engine, "fail", lease, "invalid_input", retryable=False)
        ids = parallel(lambda _: execute(engine, "retry", owner, scope, failed).job_id)
        assert ids[0] == ids[1]
        with Session(engine) as session:
            retry = session.get(IndexJob, ids[0])
            assert retry.retry_of_job_id == failed and retry.attempt == 0
        with pytest.raises(IndexConflict):
            execute(engine, "retry", uuid4(), scope, failed)

    def test_workers_claim_once_and_reclaim_fences_all_old_writes(self, index_db):
        engine, _, scope, blocks = index_db
        job = execute(engine, "record_intent", scope, desired(), debounce=0)
        leases = parallel(lambda worker: execute(engine, "claim", worker))
        assert sum(lease is not None for lease in leases) == 1
        old = next(lease for lease in leases if lease)
        data = (chunk(blocks),)
        g1 = execute(engine, "begin_generation", old, 1, manifest_digest(data))
        execute(engine, "write_chunks", old, g1, data)
        expire(engine, job)
        fresh = execute(engine, "claim", "replacement")
        assert fresh.job_id == old.job_id and fresh.fence > old.fence
        g2 = execute(engine, "begin_generation", fresh, 1, manifest_digest(data))
        for name, args in (("heartbeat", ()), ("fail", ("late",)), ("write_chunks", (g1, data)),
                           ("write_chunks", (g2, data)), ("activate", (g1,))):
            with pytest.raises(IndexConflict):
                execute(engine, name, old, *args)
        execute(engine, "write_chunks", fresh, g2, data)
        execute(engine, "activate", fresh, g2)
        with Session(engine) as session:
            assert session.get(IndexGeneration, g1).status == "superseded"
            assert session.get(IndexGeneration, g2).status == "active"

    def test_write_uses_database_time_after_waiting_for_lock(self, index_db):
        engine, _, scope, blocks = index_db
        job_id = execute(engine, "record_intent", scope, desired(), debounce=0)
        lease = execute(engine, "claim", "worker")
        data = (chunk(blocks),)
        generation = execute(engine, "begin_generation", lease, 1, manifest_digest(data))
        started = Event()
        pid = []

        def blocked_write():
            with Session(engine) as session, session.begin():
                pid.append(session.scalar(text("SELECT pg_backend_pid()")))
                started.set()
                IndexStore(session).write_chunks(lease, generation, data)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with engine.begin() as blocker:
                blocker.execute(text("SELECT id FROM workspaces WHERE id=:id FOR UPDATE"), {"id": scope.workspace_id})
                waiting = pool.submit(blocked_write)
                assert started.wait(10)
                deadline = monotonic() + 5
                while monotonic() < deadline:
                    with engine.connect() as observer:
                        if observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pid[0]}):
                            break
                    sleep(0.02)
                else:
                    pytest.fail("Writer did not reach a real PostgreSQL lock wait")
                # The writer transaction started before this expiry was recorded.
                blocker.execute(text("UPDATE index_jobs SET lease_until=clock_timestamp() - interval '1 microsecond' "
                                     "WHERE id=:id"), {"id": job_id})
            with pytest.raises(IndexConflict, match="lease_lost"):
                waiting.result(timeout=10)
        with Session(engine) as session:
            assert session.scalar(select(IndexChunk.id)) is None

    def test_auto_retry_budget_and_ops_cleanup_retry(self, index_db):
        engine, _, scope, blocks = index_db
        job_id = execute(engine, "record_intent", scope, desired(), debounce=0)
        data = (chunk(blocks),)
        fences = []
        for attempt in range(1, 5):
            lease = execute(engine, "claim", "worker")
            assert lease.job_id == job_id
            fences.append(lease.fence)
            if attempt == 4:
                expired = execute(engine, "begin_generation", lease, 1, manifest_digest(data))
                execute(engine, "write_chunks", lease, expired, data)
                expire(engine, job_id)
                break
            execute(engine, "fail", lease, "timeout")
            with engine.begin() as conn:
                assert conn.scalar(select(IndexJob.status).where(IndexJob.id == job_id)) == "retry_wait"
                conn.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE id=:id"), {"id": job_id})
        assert fences == sorted(set(fences))
        cleanup = execute(engine, "claim", "cleanup")
        assert cleanup.job_id != job_id
        with Session(engine) as session:
            assert session.get(IndexJob, job_id).status == "failed"
            assert session.get(IndexGeneration, expired).status == "failed"
        execute(engine, "fail", cleanup, "cleanup_failed", retryable=False)
        execute(engine, "requeue_cleanup", cleanup.job_id)
        resumed = execute(engine, "claim", "replacement")
        assert resumed.job_id == cleanup.job_id and resumed.fence > cleanup.fence
        with pytest.raises(IndexConflict, match="lease_lost"):
            execute(engine, "purge", cleanup)
        execute(engine, "purge", resumed)
        with Session(engine) as session:
            assert session.get(IndexGeneration, expired).purged_at is not None
            assert session.scalar(select(IndexChunk.id)) is None

    def test_activation_rollback_and_exact_cleanup_preserve_other_profile(self, index_db):
        engine, owner, scope, blocks = index_db
        data = (chunk(blocks), chunk(blocks, 1))
        execute(engine, "record_intent", scope, desired(), debounce=0)
        old = complete(engine, execute(engine, "claim", "a"), data)
        other = replace(scope, profile_key="profile-b")
        execute(engine, "record_intent", other, desired(), debounce=0)
        other_id = complete(engine, execute(engine, "claim", "a"), data)
        execute(engine, "rebuild", owner, scope, 1, desired())
        lease = execute(engine, "claim", "a")
        if lease is None:
            with engine.connect() as connection:
                state = connection.execute(text(
                    "SELECT status, not_before, clock_timestamp() AS db_now, "
                    "workspace_id, page_id, profile_key, kind "
                    "FROM index_jobs ORDER BY not_before, id"
                )).mappings().all()
                lock_state = connection.execute(text(
                    "SELECT pg_blocking_pids(pg_backend_pid()) AS blockers, "
                    "current_setting('search_path') AS search_path"
                )).mappings().one()
            pytest.fail(f"claim returned no lease; jobs={state!r}; db={lock_state!r}")
        new = execute(engine, "begin_generation", lease, 2, manifest_digest(data))
        execute(engine, "write_chunks", lease, new, data[:1])
        with pytest.raises(IndexConflict, match="incomplete"):
            execute(engine, "activate", lease, new)
        execute(engine, "write_chunks", lease, new, data)
        with pytest.raises(RuntimeError, match="injected"):
            with Session(engine) as session, session.begin():
                IndexStore(session).activate(lease, new)
                session.flush()
                raise RuntimeError("injected failure")
        with Session(engine) as session:
            assert session.get(IndexGeneration, old).status == "active"
            assert session.get(IndexGeneration, new).status == "building"
            assert session.get(PageIndexState, scope.key).active_generation_id == old
            assert session.scalar(select(IndexJob.id).where(IndexJob.cleanup_generation_id == old)) is None
        execute(engine, "activate", lease, new)
        cleanup = execute(engine, "claim", "cleanup")
        execute(engine, "purge", cleanup)
        with Session(engine) as session:
            assert session.get(IndexGeneration, old).purged_at is not None
            assert session.get(IndexGeneration, new).status == "active"
            assert session.get(IndexGeneration, other_id).status == "active"
            assert set(session.scalars(select(IndexChunk.generation_id))) == {new, other_id}
            assert len(list(session.scalars(select(IndexChunkSource)))) == 4

    def test_reject_invalid_sources_and_nonempty_zero_chunk_then_activate_blank(self, index_db):
        engine, owner, scope, blocks = index_db
        tree = KnowledgeTreeService(engine)
        blank = tree.create_node(owner, scope.workspace_id, NodeCreate(kind="page", title="Blank"))
        blank_scope = replace(scope, page_id=blank.id)
        execute(engine, "record_intent", blank_scope, desired(1, "Blank"), debounce=0)
        empty = complete(engine, execute(engine, "claim", "a"), ())
        execute(engine, "record_intent", scope, desired(), debounce=0)
        lease = execute(engine, "claim", "a")
        item = chunk(blocks)
        generation = execute(engine, "begin_generation", lease, 1, manifest_digest((item,)))
        invalid = replace(item, sources=(replace(item.sources[0], end_cp=99),))
        with pytest.raises(IndexConflict, match="invalid_source"):
            execute(engine, "write_chunks", lease, generation, (invalid,))
        execute(engine, "write_chunks", lease, generation, (item,))
        execute(engine, "write_chunks", lease, generation, (item,))
        with pytest.raises(IndexConflict, match="chunk_conflict"):
            execute(engine, "write_chunks", lease, generation, (replace(item, body="altered"),))
        execute(engine, "fail", lease, "invalid_input", retryable=False)
        execute(engine, "retry", owner, scope, lease.job_id)
        run = execute(engine, "claim", "cleanup")
        execute(engine, "purge", run)
        retry = execute(engine, "claim", "retry")
        wrong_zero = execute(engine, "begin_generation", retry, 0, manifest_digest(()))
        with pytest.raises(IndexConflict, match="incomplete"):
            execute(engine, "activate", retry, wrong_zero)
        with Session(engine) as session:
            assert session.get(IndexGeneration, empty).status == "active"
            assert session.get(IndexGeneration, wrong_zero).status == "building"

    def test_permanent_delete_tombstone_and_restart_fence_late_writes(self, index_db):
        engine, owner, scope, blocks = index_db
        item = (chunk(blocks),)
        execute(engine, "record_intent", scope, desired(), debounce=0)
        old = complete(engine, execute(engine, "claim", "worker"), item)
        execute(engine, "rebuild", owner, scope, 1, desired())
        late = execute(engine, "claim", "old-worker")
        pending = execute(engine, "begin_generation", late, 1, manifest_digest(item))
        execute(engine, "write_chunks", late, pending, item)
        service = KnowledgeTreeService(engine)
        service.delete_node(owner, scope.workspace_id, scope.page_id)
        with Session(engine) as session, session.begin():
            store = IndexStore(session)
            tombstone = store.prepare_permanent_delete(scope.workspace_id, scope.page_id)
            session.delete(session.get(WorkspaceNodeRow, scope.page_id))
        with pytest.raises(IndexConflict, match="lease_lost"):
            execute(engine, "write_chunks", late, pending, item)
        cleanup = execute(engine, "claim", "cleanup")
        expire(engine, cleanup.job_id)
        resumed = execute(engine, "claim", "replacement")
        assert resumed.job_id == cleanup.job_id
        with pytest.raises(IndexConflict, match="lease_lost"):
            execute(engine, "purge", cleanup)
        execute(engine, "purge", resumed)
        remaining = []
        for _ in range(2):
            remaining.append(execute(engine, "claim", "cleanup-more"))
            execute(engine, "purge", remaining[-1])
        assert tombstone in {lease.job_id for lease in [resumed, *remaining]}
        with Session(engine) as session:
            assert session.get(PageIndexState, scope.key) is None
            assert session.get(IndexJob, tombstone).status == "succeeded"
            assert session.get(IndexGeneration, old).purged_at is not None
            assert session.get(IndexGeneration, pending).purged_at is not None
            assert session.scalar(select(IndexChunk.id)) is None

    def test_same_session_business_update_and_projection_rollback(self, index_db):
        engine, _, scope, blocks = index_db
        execute(engine, "record_intent", scope, desired(), debounce=0)
        g1 = complete(engine, execute(engine, "claim", "a"), (chunk(blocks),))
        with pytest.raises(RuntimeError, match="abort"):
            with Session(engine) as session, session.begin():
                session.get(WorkspaceNodeRow, scope.page_id).title = "Renamed"
                IndexStore(session).record_intent(scope, desired(title="Renamed"), debounce=0)
                raise RuntimeError("abort")
        with Session(engine) as session:
            assert session.get(PageIndexState, scope.key).active_generation_id == g1
        with Session(engine) as session, session.begin():
            session.get(WorkspaceNodeRow, scope.page_id).title = "Renamed"
            IndexStore(session).record_intent(scope, desired(title="Renamed"), debounce=0)
        with Session(engine) as session:
            assert session.get(PageIndexState, scope.key).active_generation_id is None
            assert session.get(IndexGeneration, g1).status == "retired"

    def test_stale_revision_cannot_activate_and_new_intent_takes_over(self, index_db):
        engine, owner, scope, blocks = index_db
        old_job_id = execute(engine, "record_intent", scope, desired(), debounce=0)
        old = execute(engine, "claim", "old")
        data = (chunk(blocks),)
        g1 = execute(engine, "begin_generation", old, 1, manifest_digest(data))
        execute(engine, "write_chunks", old, g1, data)
        tree = KnowledgeTreeService(engine)
        tree.save_page(owner, scope.workspace_id, scope.page_id, PageEdit(version=2, blocks=blocks))
        with pytest.raises(IndexConflict, match="input_changed"):
            execute(engine, "activate", old, g1)
        new_job_id = execute(engine, "record_intent", scope, desired(3), debounce=0)
        assert new_job_id != old_job_id
        while (new := execute(engine, "claim", "new")).job_id != new_job_id:
            execute(engine, "purge", new)
        active = complete(engine, new, data)
        with Session(engine) as session:
            assert session.get(IndexGeneration, active).revision == 3
            assert session.get(IndexGeneration, g1).status == "superseded"

    def test_wrong_manifest_and_concurrent_activation(self, index_db):
        engine, _, scope, blocks = index_db
        execute(engine, "record_intent", scope, desired(), debounce=0)
        lease = execute(engine, "claim", "worker")
        data = (chunk(blocks),)
        generation = execute(engine, "begin_generation", lease, 1, manifest_digest(data))
        with engine.begin() as conn:
            conn.execute(text("UPDATE index_generations SET input_fingerprint=:hash WHERE id=:id"),
                         {"hash": text_hash("different input"), "id": generation})
        with pytest.raises(IndexConflict, match="generation_changed"):
            execute(engine, "write_chunks", lease, generation, data)
        with engine.begin() as conn:
            conn.execute(text("UPDATE index_generations SET input_fingerprint=:hash WHERE id=:id"),
                         {"hash": desired().input_fingerprint, "id": generation})
        execute(engine, "write_chunks", lease, generation, (replace(data[0], input_hash=text_hash("wrong")),))
        with pytest.raises(IndexConflict, match="incomplete"):
            execute(engine, "activate", lease, generation)
        with engine.begin() as conn:
            conn.execute(text("UPDATE index_chunks SET input_hash=:hash WHERE generation_id=:id"),
                         {"hash": data[0].input_hash, "id": generation})

        def activate(_):
            try:
                execute(engine, "activate", lease, generation)
                return "active"
            except IndexConflict as error:
                return str(error)

        assert sorted(parallel(activate)) == ["active", "index_lease_lost"]
        with Session(engine) as session:
            assert list(session.scalars(select(IndexGeneration.id).where(IndexGeneration.status == "active"))) == [
                generation
            ]

    def test_migration_downgrade_drops_only_projection(self, database):
        # Exercise the reversible Retrieval downgrade before the destructive
        # Context contract cutover at 0017.
        config = migrate(database, "0016")
        engine = create_engine(database)
        try:
            with engine.connect() as conn:
                indexes = {item["name"] for item in inspect(conn).get_indexes("index_chunks")}
                assert {"ix_index_chunk_trgm", "ix_index_chunk_vector"} <= indexes
                seed = conn.execute(text("SELECT * FROM demo_notes")).all()
            command.downgrade(config, "0006")
            with engine.connect() as conn:
                assert "index_chunks" not in inspect(conn).get_table_names()
                assert conn.execute(text("SELECT * FROM demo_notes")).all() == seed
                assert conn.scalar(text("SELECT count(*) FROM pg_extension WHERE extname IN ('vector','pg_trgm')")) == 2
        finally:
            engine.dispose()

    def test_database_scope_constraints_and_non_owner_permissions(self, index_db):
        engine, owner, scope, blocks = index_db
        execute(engine, "record_intent", scope, desired(), debounce=0)
        lease = execute(engine, "claim", "worker")
        generation = complete(engine, lease, (chunk(blocks),))
        other = WorkspaceService(engine).ensure_default(uuid4())
        with pytest.raises(IndexConflict):
            execute(engine, "record_intent", replace(scope, workspace_id=other.id), desired())
        peer = KnowledgeTreeService(engine).create_node(owner, scope.workspace_id, NodeCreate(kind="page", title="Peer"))
        peer_scope = replace(scope, page_id=peer.id)
        execute(engine, "record_intent", peer_scope, desired(1, "Peer"))
        other_profile = replace(scope, profile_key="other")
        execute(engine, "record_intent", other_profile, desired())
        with Session(engine) as session, session.begin():
            for key in (peer_scope.key, other_profile.key):
                with pytest.raises(IntegrityError) as refused, session.begin_nested():
                    session.get(PageIndexState, key).active_generation_id = generation
                    session.flush()
                assert refused.value.orig.diag.constraint_name == "fk_index_state_active_generation"
            for sql, constraint in (
                ("UPDATE index_jobs SET status = 'nonexistent', finished_at = NULL", "ck_index_job_status"),
                ("UPDATE index_generations SET status = 'retired'", "ck_index_generation_retention"),
                ("UPDATE index_chunk_sources SET end_cp = start_cp", "ck_index_source_range"),
            ):
                with pytest.raises(IntegrityError) as refused, session.begin_nested():
                    session.execute(text(sql))
                assert refused.value.orig.diag.constraint_name == constraint
            gen_columns = list(IndexGeneration.__table__.columns)
            for new_fence, constraint in (
                (False, "uq_index_generation_claim"), (True, "uq_index_generation_active"),
            ):
                with pytest.raises(IntegrityError) as refused, session.begin_nested():
                    # A retired copy isolates the claim uniqueness check from the active index.
                    overrides = {"id": literal(uuid4())}
                    if new_fence:
                        overrides["claim_fence"] = IndexGeneration.claim_fence + 1
                    else:
                        overrides.update(status=literal("retired"), finished_at=text("clock_timestamp()"))
                    session.execute(IndexGeneration.__table__.insert().from_select(
                        gen_columns, select(*(overrides.get(column.name, column) for column in gen_columns))
                        .where(IndexGeneration.id == generation),
                    ))
                assert refused.value.orig.diag.constraint_name == constraint
            for sql in (
                "UPDATE index_chunks SET generation_id = gen_random_uuid()",
                "UPDATE index_chunk_sources SET chunk_id = gen_random_uuid()",
            ):
                with pytest.raises(IntegrityError) as refused, session.begin_nested():
                    session.execute(text(sql))
                assert refused.value.orig.sqlstate == "23503"
        role = f"ret02_{uuid4().hex}"
        with engine.begin() as conn:
            schema = conn.scalar(text("SELECT current_schema()"))
            quoted = conn.dialect.identifier_preparer.quote_identifier(schema)
            conn.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS")
            conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {quoted} TO {role}")
            conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
            assert conn.scalar(text("SELECT current_user")) == role
            with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                conn.scalar(select(IndexChunk.body))
            assert denied.value.orig.sqlstate == "42501"
            conn.exec_driver_sql("RESET ROLE")
            conn.exec_driver_sql(f"DROP OWNED BY {role}")
            conn.exec_driver_sql(f"DROP ROLE {role}")
