"""Transaction primitives. The caller owns the Session and commits or rolls back."""

from dataclasses import dataclass
from datetime import timedelta
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isfinite
import re
from struct import pack, unpack
from uuid import UUID, uuid4

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow
from .page_search import _block_text
from .retrieval_models import NONTERMINAL, IndexChunk, IndexChunkSource, IndexGeneration, IndexJob, PageIndexState
from .workspaces import WorkspaceRow


class IndexConflict(Exception):
    """Domain error with a stable code and no document content."""


@dataclass(frozen=True)
class Scope:
    workspace_id: UUID
    page_id: UUID
    profile_key: str | None

    @property
    def key(self):
        return self.workspace_id, self.page_id, self.profile_key


@dataclass(frozen=True)
class DesiredInput:
    revision: int
    title_hash: str
    lifecycle_seq: int
    config_fingerprint: str
    input_fingerprint: str


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    owner: str
    fence: int


@dataclass(frozen=True)
class JobReceipt:
    job_id: UUID
    status: str
    replayed: bool


@dataclass(frozen=True)
class Source:
    occurrence_ordinal: int
    span_ordinal: int
    block_id: str
    block_path: tuple[int | str, ...]
    text_path: tuple[int | str, ...]
    start_cp: int
    end_cp: int
    fragment_hash: str


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    body: str
    embedding: tuple[float, ...]
    input_hash: str
    sources: tuple[Source, ...]


RETRY_DELAYS = (2, 10, 30)
MAX_ATTEMPTS = 1 + len(RETRY_DELAYS)
LEASE_SECONDS = 60
ERROR_CODES = {"invalid_input", "embedding_unavailable", "timeout", "incomplete", "lease_expired", "cleanup_failed"}
EMPTY_TEXT_BLOCKS = {"paragraph", "bulletListItem", "numberedListItem", "checkListItem", "codeBlock", "quote",
                     "toggleListItem", "table", "mathBlock", "folioMermaid"}
JOB_TRANSITIONS = {
    "queued": {"running", "superseded"},
    "running": {"running", "retry_wait", "succeeded", "failed", "superseded"},
    "retry_wait": {"running", "superseded"},
    "failed": {"superseded"},
    "succeeded": set(),
    "superseded": set(),
}
GENERATION_TRANSITIONS = {
    "building": {"ready", "failed", "superseded"},
    "ready": {"active"},
    "active": {"retired"},
}
FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def text_hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _vector(values):
    if len(values) != 1024 or not all(isfinite(value) for value in values):
        raise IndexConflict("invalid_vector")
    try:
        return unpack("!1024f", pack("!1024f", *values))
    except (OverflowError, ValueError):
        raise IndexConflict("invalid_vector") from None


def _source_key(source):
    return source.occurrence_ordinal, source.span_ordinal


def _chunk_digest(chunk):
    sources = [vars(source) for source in sorted(chunk.sources, key=_source_key)]
    value = json.dumps([chunk.ordinal, chunk.body, chunk.input_hash, sources], sort_keys=True, ensure_ascii=False)
    digest = sha256(value.encode("utf-8"))
    digest.update(pack("!1024f", *_vector(chunk.embedding)))
    return digest.digest()


def manifest_digest(chunks):
    digest = sha256()
    for chunk in sorted(chunks, key=lambda item: item.ordinal):
        digest.update(_chunk_digest(chunk))
    return digest.hexdigest()


def _walk(value, path):
    for segment in path:
        if type(segment) is int and isinstance(value, list) and segment >= 0:
            value = value[segment]
        elif isinstance(segment, str) and isinstance(value, dict):
            value = value[segment]
        else:
            raise ValueError
    return value


def _validate_chunk(chunk, blocks, count):
    keys = {_source_key(source) for source in chunk.sources}
    if (not 0 <= chunk.ordinal < count or not chunk.body or "\x00" in chunk.body
            or not FINGERPRINT.fullmatch(chunk.input_hash) or not keys or len(keys) != len(chunk.sources)):
        raise IndexConflict("invalid_chunk")
    _vector(chunk.embedding)
    for source in chunk.sources:
        try:
            if min(_source_key(source)) < 0 or not source.block_path or not source.text_path:
                raise ValueError
            block = _walk(blocks, source.block_path)
            original = _walk(block, source.text_path)
            if (block["id"] != source.block_id or not isinstance(original, str)
                    or not 0 <= source.start_cp < source.end_cp <= len(original)
                    or text_hash(original[source.start_cp:source.end_cp]) != source.fragment_hash):
                raise ValueError
        except (IndexError, KeyError, TypeError, ValueError):
            raise IndexConflict("invalid_source") from None


def _has_body_text(blocks):
    pending = list(blocks)
    while pending:
        block = pending.pop()
        pending.extend(block.get("children", []))
        kind = block.get("type")
        if kind == "heading":
            continue
        if kind not in EMPTY_TEXT_BLOCKS or any(
            value.strip() for value in _block_text([{**block, "children": []}], {})
        ):
            return True
    return False


def _in_scope(model, scope):
    return (model.workspace_id == scope.workspace_id, model.page_id == scope.page_id,
            model.profile_key == scope.profile_key)


def _state_input(state):
    return DesiredInput(state.desired_revision, state.desired_title_hash, state.lifecycle_seq,
                        state.config_fingerprint, state.desired_input_fingerprint)


def _job_input(job):
    return DesiredInput(job.revision, job.title_hash, job.lifecycle_seq, job.config_fingerprint, job.input_fingerprint)


def _scope(row):
    return Scope(row.workspace_id, row.page_id, row.profile_key)


class IndexStore:
    def __init__(self, session: Session):
        if session.get_bind().dialect.name != "postgresql":
            raise IndexConflict("retrieval_unsupported")
        if not session.in_transaction():
            raise RuntimeError("IndexStore requires a caller-owned transaction")
        self.session = session

    def _now(self):
        return self.session.scalar(select(func.clock_timestamp()))

    def _one_locked(self, model, *criteria):
        return self.session.scalar(select(model).where(*criteria).with_for_update()
                                   .execution_options(populate_existing=True))

    def _workspace(self, workspace_id, owner_id=None):
        criteria = [WorkspaceRow.id == workspace_id]
        if owner_id is not None:
            criteria.append(WorkspaceRow.owner_id == owner_id)
        if self._one_locked(WorkspaceRow, *criteria) is None:
            raise IndexConflict("index_scope_unavailable")

    def _page(self, scope, *, active=True):
        page = self._one_locked(WorkspaceNodeRow, WorkspaceNodeRow.workspace_id == scope.workspace_id,
                                WorkspaceNodeRow.id == scope.page_id)
        if active and (page is None or page.kind != "page" or page.trash_entry_id is not None):
            raise IndexConflict("index_scope_unavailable")
        return page

    def _state(self, scope):
        return self._one_locked(PageIndexState, *_in_scope(PageIndexState, scope))

    def _current(self, scope):
        return self._one_locked(IndexJob, *_in_scope(IndexJob, scope), IndexJob.kind == "index",
                                IndexJob.status.in_(NONTERMINAL))

    def _check_input(self, page, desired):
        if (desired.revision != page.current_revision or desired.lifecycle_seq < 1
                or desired.title_hash != text_hash(page.title)
                or not all(FINGERPRINT.fullmatch(value) for value in (desired.config_fingerprint, desired.input_fingerprint))
                or self.session.get(PageRevisionRow, (page.id, page.current_revision)) is None):
            raise IndexConflict("index_input_changed")

    def _set_state(self, scope, state, desired):
        if state is None:
            state = PageIndexState(workspace_id=scope.workspace_id, page_id=scope.page_id,
                                   profile_key=scope.profile_key, intent_seq=0)
            self.session.add(state)
        state.intent_seq += 1
        state.lifecycle_seq = desired.lifecycle_seq
        state.desired_revision = desired.revision
        state.desired_title_hash = desired.title_hash
        state.config_fingerprint = desired.config_fingerprint
        state.desired_input_fingerprint = desired.input_fingerprint
        return state

    def _new_job(self, scope, *, cause, now, delay=0, kind="index", **fields):
        row = IndexJob(id=uuid4(), workspace_id=scope.workspace_id, page_id=scope.page_id,
                       profile_key=scope.profile_key, kind=kind, cause=cause, status="queued",
                       not_before=now + timedelta(seconds=delay), attempt=0, fence=0, **fields)
        self.session.add(row)
        return row

    @staticmethod
    def _job_values(state):
        return dict(revision=state.desired_revision, title_hash=state.desired_title_hash,
                    lifecycle_seq=state.lifecycle_seq, intent_seq=state.intent_seq,
                    config_fingerprint=state.config_fingerprint, input_fingerprint=state.desired_input_fingerprint)

    def _transition_job(self, job, status, now):
        allowed = status in JOB_TRANSITIONS[job.status] or (
            job.kind == "cleanup" and job.status == "failed" and status == "queued"
        )
        if not allowed:
            raise IndexConflict("invalid_job_transition")
        job.status = status
        job.finished_at = None if status in NONTERMINAL else now
        if status != "running":
            job.lease_owner = job.lease_until = None

    def _transition_generation(self, row, status, now):
        if status not in GENERATION_TRANSITIONS.get(row.status, ()):
            raise IndexConflict("invalid_generation_transition")
        row.status = status
        if status in ("retired", "failed", "superseded"):
            row.finished_at = now
            self._new_job(_scope(row), cause="retired_generation", kind="cleanup", now=now,
                          cleanup_generation_id=row.id)

    def _generation_for_fence(self, job):
        return self._one_locked(IndexGeneration, IndexGeneration.job_id == job.id,
                                IndexGeneration.claim_fence == job.fence)

    def _end_build(self, job, status, now):
        generation = self._generation_for_fence(job)
        if generation is not None and generation.status == "building":
            self._transition_generation(generation, status, now)

    def _retire(self, state, now):
        if state is not None and state.active_generation_id is not None:
            active = self._one_locked(IndexGeneration, IndexGeneration.id == state.active_generation_id)
            self._transition_generation(active, "retired", now)
            state.active_generation_id = None

    def record_intent(self, scope: Scope, desired: DesiredInput, *, debounce=2) -> UUID | None:
        """Record effective input changes in the same transaction as business writes."""
        self._workspace(scope.workspace_id)
        page = self._page(scope)
        self._check_input(page, desired)
        state = self._state(scope)
        current = self._current(scope)
        now = self._now()
        if debounce < 0 or (state is None and desired.lifecycle_seq != 1):
            raise IndexConflict("invalid_index_intent")
        if state is not None:
            if desired.lifecycle_seq != state.lifecycle_seq and desired.lifecycle_seq != state.lifecycle_seq + 1:
                raise IndexConflict("index_lifecycle_changed")
            if _state_input(state) == desired:
                return current.id if current else None
            if state.config_fingerprint != desired.config_fingerprint:
                raise IndexConflict("index_profile_changed")
        can_merge = (current is not None and current.status == "queued" and current.attempt == 0
                     and current.cause == "automatic")
        if current is not None and not can_merge:
            self._end_build(current, "superseded", now)
            self._transition_job(current, "superseded", now)
            current.fence += 1
        if state is not None:
            self._retire(state, now)
        self.session.flush()  # Release the partial unique key before a new INSERT.
        state = self._set_state(scope, state, desired)
        if can_merge:
            for name, value in self._job_values(state).items():
                setattr(current, name, value)
            current.not_before = now + timedelta(seconds=debounce)
            return current.id
        return self._new_job(scope, cause="automatic", now=now, delay=debounce, **self._job_values(state)).id

    def intent_version(self, owner_id: UUID, scope: Scope) -> int:
        """Read the version of an authorized active Page without initializing state."""
        found = self.session.execute(
            select(PageIndexState.intent_seq).select_from(WorkspaceNodeRow)
            .join(WorkspaceRow, WorkspaceRow.id == WorkspaceNodeRow.workspace_id)
            .outerjoin(PageIndexState, and_(*_in_scope(PageIndexState, scope)))
            .where(WorkspaceRow.id == scope.workspace_id, WorkspaceRow.owner_id == owner_id,
                   WorkspaceNodeRow.id == scope.page_id, WorkspaceNodeRow.kind == "page",
                   WorkspaceNodeRow.trash_entry_id.is_(None))
        ).one_or_none()
        if found is None:
            raise IndexConflict("index_scope_unavailable")
        return found.intent_seq or 0

    def rebuild(self, owner_id: UUID, scope: Scope, expected_intent_seq: int,
                initial_input: DesiredInput | None = None) -> JobReceipt:
        self._workspace(scope.workspace_id, owner_id)
        page = self._page(scope)
        state = self._state(scope)
        replay = self.session.scalar(select(IndexJob).where(
            *_in_scope(IndexJob, scope), IndexJob.rebuild_from_intent_seq == expected_intent_seq))
        if replay is not None:
            return JobReceipt(replay.id, replay.status, True)
        if expected_intent_seq != (state.intent_seq if state else 0):
            raise IndexConflict("index_intent_changed")
        if self._current(scope) is not None:
            raise IndexConflict("index_in_progress")
        desired = _state_input(state) if state is not None else initial_input
        if desired is None or (state is None and desired.lifecycle_seq != 1):
            raise IndexConflict("index_input_changed")
        self._check_input(page, desired)
        state = self._set_state(scope, state, desired)
        job = self._new_job(scope, cause="rebuild", now=self._now(),
                            rebuild_from_intent_seq=expected_intent_seq, **self._job_values(state))
        return JobReceipt(job.id, job.status, False)

    def retry(self, owner_id: UUID, scope: Scope, failed_job_id: UUID) -> JobReceipt:
        self._workspace(scope.workspace_id, owner_id)
        page = self._page(scope)
        state = self._state(scope)
        predecessor = self._one_locked(IndexJob, IndexJob.id == failed_job_id, *_in_scope(IndexJob, scope),
                                       IndexJob.kind == "index")
        if predecessor is None:
            raise IndexConflict("index_job_unavailable")
        replay = self.session.scalar(select(IndexJob).where(
            *_in_scope(IndexJob, scope), IndexJob.retry_of_job_id == predecessor.id))
        if replay is not None:
            return JobReceipt(replay.id, replay.status, True)
        if (predecessor.status != "failed" or state is None or predecessor.intent_seq != state.intent_seq
                or _job_input(predecessor) != _state_input(state) or self._current(scope) is not None):
            raise IndexConflict("index_intent_changed")
        self._check_input(page, _state_input(state))
        job = self._new_job(scope, cause="retry", now=self._now(), retry_of_job_id=predecessor.id,
                            **self._job_values(state))
        return JobReceipt(job.id, job.status, False)

    @staticmethod
    def _due():
        now = func.clock_timestamp()
        return or_(and_(IndexJob.status.in_(("queued", "retry_wait")), IndexJob.not_before <= now),
                   and_(IndexJob.status == "running", IndexJob.lease_until <= now))

    def claim(self, worker: str, *, lease_seconds=LEASE_SECONDS) -> Lease | None:
        if not worker or len(worker) > 128 or lease_seconds <= 0:
            raise IndexConflict("invalid_lease")
        # Lock the workspace first. This also avoids a FK lock inversion when orphan cleanup is enqueued.
        while True:
            candidate = self.session.execute(
                select(IndexJob.id, IndexJob.workspace_id).join(WorkspaceRow, WorkspaceRow.id == IndexJob.workspace_id)
                .where(self._due()).order_by(IndexJob.not_before, IndexJob.id).limit(1)
                .with_for_update(of=WorkspaceRow, skip_locked=True)
            ).one_or_none()
            if candidate is None:
                return None
            job = self._one_locked(IndexJob, IndexJob.id == candidate.id, self._due())
            if job is None:
                continue
            now = self._now()
            if job.status == "running":
                exhausted = job.attempt >= MAX_ATTEMPTS
                self._end_build(job, "failed" if exhausted else "superseded", now)
                if exhausted:
                    self._transition_job(job, "failed", now)
                    job.fence += 1
                    job.error_code = "lease_expired"
                    self.session.flush()
                    continue
            self._transition_job(job, "running", now)
            job.attempt += 1
            job.fence += 1
            job.lease_owner = worker
            job.lease_until = now + timedelta(seconds=lease_seconds)
            return Lease(job.id, worker, job.fence)

    def _leased(self, lease, job):
        now = self._now()
        if (job is None or job.status != "running" or job.lease_owner != lease.owner
                or job.fence != lease.fence or job.lease_until <= now):
            raise IndexConflict("index_lease_lost")
        return now

    def heartbeat(self, lease: Lease, *, lease_seconds=LEASE_SECONDS):
        if lease_seconds <= 0:
            raise IndexConflict("invalid_lease")
        job = self._one_locked(IndexJob, IndexJob.id == lease.job_id)
        job.lease_until = self._leased(lease, job) + timedelta(seconds=lease_seconds)

    def _run_context(self, lease, *, require_current=True):
        identity = self.session.execute(select(IndexJob.workspace_id, IndexJob.page_id, IndexJob.profile_key,
                                               IndexJob.kind).where(IndexJob.id == lease.job_id)).one_or_none()
        if identity is None:
            raise IndexConflict("index_lease_lost")
        scope = _scope(identity)
        self._workspace(scope.workspace_id)
        page = self._page(scope, active=False)
        state = self._state(scope) if identity.kind == "index" else None
        job = self._one_locked(IndexJob, IndexJob.id == lease.job_id)
        now = self._leased(lease, job)
        if require_current:
            self._check_current(job, page, state)
        return job, page, state, now

    def _check_current(self, job, page, state):
        if (job.kind != "index" or page is None or page.kind != "page" or page.trash_entry_id is not None
                or state is None or state.intent_seq != job.intent_seq or _state_input(state) != _job_input(job)):
            raise IndexConflict("index_input_changed")
        self._check_input(page, _job_input(job))

    def discard_stale(self, lease):
        """Close a fenced execution after the caller observes its input is obsolete."""
        job, page, state, _ = self._run_context(lease, require_current=False)
        if job.kind != "index":
            raise IndexConflict("invalid_job_transition")
        current = (page is not None and page.kind == "page" and page.trash_entry_id is None and state is not None
                   and state.intent_seq == job.intent_seq and _state_input(state) == _job_input(job)
                   and page.current_revision == job.revision and text_hash(page.title) == job.title_hash)
        if current:
            raise IndexConflict("index_input_current")
        now = self._leased(lease, job)
        self._end_build(job, "superseded", now)
        self._transition_job(job, "superseded", now)
        job.fence += 1

    def fail(self, lease, error_code, *, retryable=True):
        job, page, state, _ = self._run_context(lease, require_current=False)
        if job.kind == "index":
            self._check_current(job, page, state)
        generation = self._generation_for_fence(job)
        now = self._leased(lease, job)
        if generation is not None and generation.status == "building":
            self._transition_generation(generation, "failed", now)
        job.error_code = error_code if error_code in ERROR_CODES else "execution_failed"
        if retryable and job.attempt < MAX_ATTEMPTS:
            self._transition_job(job, "retry_wait", now)
            job.not_before = now + timedelta(seconds=RETRY_DELAYS[job.attempt - 1])
        else:
            self._transition_job(job, "failed", now)

    def begin_generation(self, lease, chunk_count, digest):
        if chunk_count < 0 or not FINGERPRINT.fullmatch(digest):
            raise IndexConflict("invalid_manifest")
        job, _, state, _ = self._run_context(lease)
        existing = self._generation_for_fence(job)
        self._leased(lease, job)
        if existing is not None:
            if (existing.status != "building" or existing.chunk_count != chunk_count
                    or existing.manifest_digest != digest):
                raise IndexConflict("index_generation_changed")
            return existing.id
        row = IndexGeneration(id=uuid4(), workspace_id=job.workspace_id, page_id=job.page_id, profile_key=job.profile_key,
                              job_id=job.id, claim_fence=job.fence, status="building", chunk_count=chunk_count,
                              manifest_digest=digest, **self._job_values(state))
        self.session.add(row)
        return row.id

    def _building(self, job, generation_id):
        row = self._generation_for_fence(job)
        if (row is None or row.id != generation_id or row.status != "building" or _scope(row) != _scope(job)
                or row.intent_seq != job.intent_seq or _job_input(row) != _job_input(job)):
            raise IndexConflict("index_generation_changed")
        return row

    def _stored_chunks(self, generation_id, ordinals=None):
        query = select(IndexChunk).where(IndexChunk.generation_id == generation_id)
        if ordinals is not None:
            query = query.where(IndexChunk.ordinal.in_(ordinals))
        chunks = self.session.scalars(query.order_by(IndexChunk.ordinal)).all()
        sources = self.session.scalars(select(IndexChunkSource).where(
            IndexChunkSource.chunk_id.in_([row.id for row in chunks]))).all()
        by_chunk = {}
        for row in sources:
            by_chunk.setdefault(row.chunk_id, []).append(Source(
                row.occurrence_ordinal, row.span_ordinal, row.block_id, tuple(row.block_path), tuple(row.text_path),
                row.start_cp, row.end_cp, row.fragment_hash))
        result = []
        for row in chunks:
            if row.content_hash != text_hash(row.body):
                raise IndexConflict("index_content_changed")
            result.append(Chunk(row.ordinal, row.body, row.embedding, row.input_hash, tuple(by_chunk.get(row.id, ()))))
        return result

    def write_chunks(self, lease: Lease, generation_id: UUID, chunks: tuple[Chunk, ...]):
        job, _, _, _ = self._run_context(lease)
        row = self._building(job, generation_id)
        blocks = self.session.get(PageRevisionRow, (job.page_id, job.revision)).blocks
        if len({chunk.ordinal for chunk in chunks}) != len(chunks):
            raise IndexConflict("invalid_chunk")
        stored = {item.ordinal: item for item in self._stored_chunks(row.id, [chunk.ordinal for chunk in chunks])}
        for chunk in chunks:
            _validate_chunk(chunk, blocks, row.chunk_count)
            if chunk.ordinal in stored and _chunk_digest(chunk) != _chunk_digest(stored[chunk.ordinal]):
                raise IndexConflict("index_chunk_conflict")
        new = [chunk for chunk in chunks if chunk.ordinal not in stored]
        with self.session.begin_nested():
            self._leased(lease, job)
            records = [(uuid4(), chunk) for chunk in new]
            self.session.add_all(IndexChunk(
                id=chunk_id, generation_id=row.id, ordinal=chunk.ordinal, body=chunk.body,
                embedding=_vector(chunk.embedding), content_hash=text_hash(chunk.body), input_hash=chunk.input_hash,
            ) for chunk_id, chunk in records)
            self.session.flush()
            self.session.add_all(IndexChunkSource(chunk_id=chunk_id, **vars(source))
                                 for chunk_id, chunk in records for source in chunk.sources)
            self.session.flush()
            self._leased(lease, job)

    def activate(self, lease: Lease, generation_id: UUID):
        job, _, state, _ = self._run_context(lease)
        row = self._building(job, generation_id)
        chunks = self._stored_chunks(row.id)
        if len(chunks) != row.chunk_count or any(chunk.ordinal != ordinal for ordinal, chunk in enumerate(chunks)):
            raise IndexConflict("index_generation_incomplete")
        blocks = self.session.get(PageRevisionRow, (job.page_id, job.revision)).blocks
        if not chunks and _has_body_text(blocks):
            raise IndexConflict("index_generation_incomplete")
        for chunk in chunks:
            _validate_chunk(chunk, blocks, row.chunk_count)
        if manifest_digest(chunks) != row.manifest_digest:
            raise IndexConflict("index_generation_incomplete")
        with self.session.begin_nested():
            now = self._leased(lease, job)
            self._transition_generation(row, "ready", now)
            self._retire(state, now)
            self.session.flush()  # Retire before setting active to respect the partial unique index.
            now = self._leased(lease, job)
            self._transition_generation(row, "active", now)
            state.active_generation_id = row.id
            self._transition_job(job, "succeeded", now)
            job.error_code = None

    def prepare_permanent_delete(self, workspace_id, page_id):
        """Revoke all profiles before the caller deletes the Page in this transaction."""
        scope = Scope(workspace_id, page_id, None)
        self._workspace(workspace_id)
        page = self._page(scope, active=False)
        if page is None or page.kind != "page" or page.trash_entry_id is None:
            raise IndexConflict("index_scope_unavailable")
        states = self.session.scalars(select(PageIndexState).where(
            PageIndexState.workspace_id == workspace_id, PageIndexState.page_id == page_id,
        ).order_by(PageIndexState.profile_key).with_for_update()).all()
        jobs = self.session.scalars(select(IndexJob).where(
            IndexJob.workspace_id == workspace_id, IndexJob.page_id == page_id,
            IndexJob.kind == "index", IndexJob.status.in_(NONTERMINAL),
        ).order_by(IndexJob.id).with_for_update()).all()
        existing = self._one_locked(IndexJob, *_in_scope(IndexJob, scope), IndexJob.kind == "cleanup")
        generations = self.session.scalars(select(IndexGeneration).where(
            IndexGeneration.workspace_id == workspace_id, IndexGeneration.page_id == page_id,
            IndexGeneration.status.in_(("active", "building")),
        ).order_by(IndexGeneration.id).with_for_update()).all()
        now = self._now()
        for state in states:
            state.active_generation_id = None
        for job in jobs:
            self._transition_job(job, "superseded", now)
            job.fence += 1
        for generation in generations:
            self._transition_generation(generation, "retired" if generation.status == "active" else "superseded", now)
        if existing is not None:
            return existing.id
        return self._new_job(scope, kind="cleanup", cause="deleted_page", now=now).id

    def requeue_cleanup(self, job_id):
        """Retry the same cleanup target after automatic retries are exhausted."""
        job = self._one_locked(IndexJob, IndexJob.id == job_id, IndexJob.kind == "cleanup")
        if job is None or job.status != "failed":
            raise IndexConflict("index_job_unavailable")
        now = self._now()
        self._transition_job(job, "queued", now)
        job.not_before, job.attempt, job.error_code = now, 0, None

    def purge(self, lease: Lease):
        job, page, _, _ = self._run_context(lease, require_current=False)
        if job.kind != "cleanup":
            raise IndexConflict("invalid_job_transition")
        scope = _scope(job)
        query = select(IndexGeneration).where(IndexGeneration.workspace_id == scope.workspace_id,
                                              IndexGeneration.page_id == scope.page_id)
        if job.cleanup_generation_id is None:
            if page is not None:
                raise IndexConflict("cleanup_page_exists")
        else:
            query = query.where(IndexGeneration.id == job.cleanup_generation_id,
                                IndexGeneration.profile_key == scope.profile_key)
        rows = self.session.scalars(query.order_by(IndexGeneration.id).with_for_update()).all()
        for row in rows:
            if row.status not in ("retired", "failed", "superseded") or self.session.scalar(
                select(PageIndexState.page_id).where(PageIndexState.active_generation_id == row.id).limit(1)
            ) is not None:
                raise IndexConflict("cleanup_generation_in_use")
            active_fence = self.session.scalar(select(IndexJob.id).where(
                IndexJob.id == row.job_id, IndexJob.fence == row.claim_fence,
                IndexJob.status == "running", IndexJob.lease_until > func.clock_timestamp()))
            if active_fence is not None:
                raise IndexConflict("cleanup_generation_in_use")
        with self.session.begin_nested():
            for row in rows:
                if row.purged_at is None:
                    self._leased(lease, job)
                    self.session.execute(delete(IndexChunk).where(IndexChunk.generation_id == row.id))
                    row.purged_at = self._now()
            self._transition_job(job, "succeeded", self._leased(lease, job))
            job.error_code = None

    def retain_metadata(self, *, now: datetime | None = None, limit: int = 500) -> dict[str, int]:
        """Prune bounded operational metadata without deleting live projections.

        Caller must run this in a PostgreSQL transaction. Active generations and
        unresolved current failures remain; retry receipts are deleted as pairs.
        """
        if not 1 <= limit <= 5000:
            raise IndexConflict("invalid_retention_limit")
        now = now or self._now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        generation_rows = self.session.scalars(select(IndexGeneration).where(
            IndexGeneration.status.in_(("retired", "superseded", "failed")),
            IndexGeneration.purged_at.is_not(None),
        ).order_by(IndexGeneration.purged_at, IndexGeneration.id).limit(limit).with_for_update()).all()
        generation_cutoff = {"retired": timedelta(days=30), "superseded": timedelta(days=7),
                             "failed": timedelta(days=90)}
        generations_removed = 0
        for generation in generation_rows:
            if now - generation.purged_at < generation_cutoff[generation.status]:
                continue
            if self.session.scalar(select(PageIndexState.page_id).where(
                PageIndexState.active_generation_id == generation.id,
            ).limit(1)) is not None:
                continue
            live_execution = self.session.scalar(select(IndexJob.id).where(
                IndexJob.id == generation.job_id, IndexJob.fence == generation.claim_fence,
                IndexJob.status == "running", IndexJob.lease_until > now,
            ).limit(1))
            if live_execution is not None:
                continue
            self.session.execute(delete(IndexJob).where(
                IndexJob.kind == "cleanup", IndexJob.cleanup_generation_id == generation.id,
                IndexJob.status.in_(("succeeded", "failed", "superseded")),
            ))
            self.session.delete(generation)
            generations_removed += 1

        candidates = self.session.scalars(select(IndexJob).where(
            IndexJob.status.in_(("succeeded", "failed", "superseded")),
            IndexJob.finished_at.is_not(None),
        ).order_by(IndexJob.finished_at, IndexJob.id).limit(limit).with_for_update()).all()
        candidate_ids = {job.id for job in candidates}
        job_by_id = {job.id: job for job in candidates}

        def expired(job):
            age = now - job.finished_at
            if job.kind == "cleanup":
                if job.status != "succeeded":
                    return False
                # The whole-Page cleanup row is the short-lived deletion tombstone.
                if job.profile_key is None:
                    if age < timedelta(days=7):
                        return False
                    generations_left = self.session.scalar(select(IndexGeneration.id).where(
                        IndexGeneration.workspace_id == job.workspace_id,
                        IndexGeneration.page_id == job.page_id,
                    ).limit(1))
                    active_job = self.session.scalar(select(IndexJob.id).where(
                        IndexJob.workspace_id == job.workspace_id, IndexJob.page_id == job.page_id,
                        IndexJob.kind == "index", IndexJob.status == "running",
                        IndexJob.lease_until > now,
                    ).limit(1))
                    return generations_left is None and active_job is None
                return age >= timedelta(days=30)
            if job.status == "succeeded":
                return age >= timedelta(days=30)
            if job.status == "superseded":
                if age < timedelta(days=7):
                    return False
                related = self.session.scalars(select(IndexGeneration).where(
                    IndexGeneration.job_id == job.id,
                )).all()
                return all(generation.purged_at is not None
                           and now - generation.purged_at >= timedelta(days=7) for generation in related)
            if age < timedelta(days=90):
                return False
            # Keep a current, unresolved failure visible for manual retry.
            current = self.session.scalar(select(PageIndexState.page_id).where(
                PageIndexState.workspace_id == job.workspace_id,
                PageIndexState.page_id == job.page_id,
                PageIndexState.profile_key == job.profile_key,
                PageIndexState.intent_seq == job.intent_seq,
                PageIndexState.desired_input_fingerprint == job.input_fingerprint,
            ).limit(1))
            if current is not None:
                retry_exists = self.session.scalar(select(IndexJob.id).where(
                    IndexJob.retry_of_job_id == job.id,
                ).limit(1))
                if retry_exists is None:
                    return False
            unpurged = self.session.scalar(select(IndexGeneration.id).where(
                IndexGeneration.job_id == job.id, IndexGeneration.purged_at.is_(None),
            ).limit(1))
            return unpurged is None

        eligible = {job.id for job in candidates if expired(job)}
        # Retry request receipts are a predecessor/successor pair. Preserve both
        # until both have reached their own retention boundary.
        paired = set()
        for job in candidates:
            other_id = job.retry_of_job_id
            if other_id is None:
                other_id = self.session.scalar(select(IndexJob.id).where(IndexJob.retry_of_job_id == job.id))
            if other_id is not None:
                if other_id in candidate_ids and job.id in eligible and other_id in eligible:
                    paired.update((job.id, other_id))
                else:
                    eligible.discard(job.id)
                    eligible.discard(other_id)
        eligible |= paired

        # Active generation metadata is intentionally decoupled from its Job;
        # the immutable generation identity retains its original job/fence.
        jobs_removed = 0
        tombstones_removed = 0
        for job_id in eligible:
            job = job_by_id[job_id]
            if job.kind == "cleanup" and job.profile_key is None:
                tombstones_removed += 1
            self.session.delete(job)
            jobs_removed += 1
        self.session.flush()
        return {"jobs_removed": jobs_removed, "generations_removed": generations_removed,
                "tombstones_removed": tombstones_removed}
