"""Single-process-safe worker loop; PostgreSQL lease/fence is authoritative."""

from dataclasses import dataclass
from contextlib import contextmanager
from threading import Event, Thread
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .retrieval_chunker import chunk_page
from .retrieval_config import RetrievalConfigError, profile_from_environment
from .retrieval_embedding import EmbeddingUnavailable, OllamaEmbeddingProvider
from .retrieval_models import IndexJob
from .retrieval_store import Chunk, IndexConflict, IndexStore, Lease, Scope, manifest_digest, LEASE_SECONDS
from .retrieval_tokenizer import TokenizerUnavailable
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow

BATCH_SIZE = 16


@dataclass(frozen=True)
class ClaimedWork:
    lease: Lease
    scope: Scope
    title: str | None
    blocks: list[dict] | None
    revision: int | None


class RetrievalWorker:
    def __init__(self, engine: Engine, provider_factory=OllamaEmbeddingProvider, worker_id="folio-retrieval-1",
                 *, lease_seconds: float = LEASE_SECONDS):
        if engine.dialect.name != "postgresql":
            raise IndexConflict("retrieval_unsupported")
        self.engine = engine
        self.provider_factory = provider_factory
        self.worker_id = worker_id
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        self.lease_seconds = lease_seconds

    @contextmanager
    def _keep_lease(self, lease: Lease):
        """Heartbeat during potentially slow local embedding without sharing Sessions."""
        stopped = Event()
        lost = []
        interval = max(0.05, self.lease_seconds / 3)

        def heartbeat_loop():
            while not stopped.wait(interval):
                try:
                    with Session(self.engine) as session, session.begin():
                        IndexStore(session).heartbeat(lease, lease_seconds=self.lease_seconds)
                except IndexConflict as error:
                    if error.args and error.args[0] == "index_lease_lost":
                        lost.append(error)
                        return
                except Exception:
                    # A later heartbeat may recover; write/activation still
                    # rechecks the authoritative database lease and fence.
                    continue

        thread = Thread(target=heartbeat_loop, name=f"folio-lease-{lease.fence}", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join(timeout=max(1.0, interval * 2))
        if lost:
            raise IndexConflict("index_lease_lost")

    def _claim(self) -> ClaimedWork | None:
        with Session(self.engine) as session, session.begin():
            store = IndexStore(session)
            lease = store.claim(self.worker_id, lease_seconds=self.lease_seconds)
            if lease is None:
                return None
            row = session.get(IndexJob, lease.job_id)
            scope = Scope(row.workspace_id, row.page_id, row.profile_key)
            if row.kind == "cleanup":
                return ClaimedWork(lease, scope, None, None, None)
            page = session.scalar(select(WorkspaceNodeRow).where(
                WorkspaceNodeRow.workspace_id == row.workspace_id,
                WorkspaceNodeRow.id == row.page_id,
            ))
            snapshot = session.get(PageRevisionRow, (row.page_id, row.revision))
            if page is None or snapshot is None:
                store.discard_stale(lease)
                return None
            return ClaimedWork(lease, scope, page.title, snapshot.blocks, row.revision)

    def _execute_index(self, work: ClaimedWork) -> str:
        # 分块、加载 tokenizer、向量调用和批量写入都在同一次领取之后，
        # 都可能阻塞。覆盖这些阶段，激活时再由数据库验证租约和 fence。
        with self._keep_lease(work.lease):
            profile = profile_from_environment("postgresql")
            if work.scope.profile_key != profile.key:
                raise IndexConflict("index_profile_changed")
            drafts = chunk_page(work.title, work.blocks)
            provider = self.provider_factory(profile)
            if drafts:
                vectors = provider.embed([draft.input_text for draft in drafts], batch_size=BATCH_SIZE)
            else:
                vectors = []
            if len(vectors) != len(drafts):
                raise EmbeddingUnavailable("incomplete")
            chunks = tuple(Chunk(draft.ordinal, draft.body, vectors[index], draft.input_hash, draft.sources)
                           for index, draft in enumerate(drafts))
            with Session(self.engine) as session, session.begin():
                generation_id = IndexStore(session).begin_generation(work.lease, len(chunks), manifest_digest(chunks))
            for offset in range(0, len(chunks), BATCH_SIZE):
                with Session(self.engine) as session, session.begin():
                    IndexStore(session).write_chunks(work.lease, generation_id, chunks[offset:offset + BATCH_SIZE])
        with Session(self.engine) as session, session.begin():
            IndexStore(session).activate(work.lease, generation_id)
        return "succeeded"

    def _fail(self, work: ClaimedWork, error: Exception) -> None:
        code = getattr(error, "code", None) or (error.args[0] if isinstance(error, IndexConflict) and error.args else "execution_failed")
        if isinstance(error, TokenizerUnavailable):
            code = "invalid_input"
        with Session(self.engine) as session, session.begin():
            IndexStore(session).fail(work.lease, code, retryable=code not in ("invalid_input", "model_digest_mismatch",
                                                                             "model_dimensions_mismatch"))

    def run_once(self) -> str | None:
        work = self._claim()
        if work is None:
            return None
        try:
            if work.title is None:
                with Session(self.engine) as session, session.begin():
                    IndexStore(session).purge(work.lease)
                return "cleanup_succeeded"
            return self._execute_index(work)
        except IndexConflict as error:
            if error.args and error.args[0] == "index_lease_lost":
                return "lease_lost"
            try:
                with Session(self.engine) as session, session.begin():
                    IndexStore(session).discard_stale(work.lease)
                return "superseded"
            except IndexConflict:
                try:
                    self._fail(work, error)
                except IndexConflict:
                    return "superseded"
            return "failed"
        except (EmbeddingUnavailable, RetrievalConfigError, TokenizerUnavailable, ValueError) as error:
            try:
                self._fail(work, error)
            except IndexConflict:
                return "superseded"
            return "retry_wait_or_failed"
        except Exception as error:
            try:
                self._fail(work, error)
            except IndexConflict:
                return "superseded"
            return "retry_wait_or_failed"

    def run_forever(self, poll_seconds: float = 1.0) -> None:
        if poll_seconds <= 0:
            raise ValueError("poll_seconds must be positive")
        next_retention = monotonic()
        while True:
            if self.run_once() is None:
                sleep(poll_seconds)
            if monotonic() >= next_retention:
                with Session(self.engine) as session, session.begin():
                    IndexStore(session).retain_metadata()
                next_retention = monotonic() + 24 * 60 * 60
