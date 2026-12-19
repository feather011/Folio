"""Authorized PostgreSQL Retrieval V1 endpoints; legacy literal search is untouched."""

from contextlib import contextmanager
from typing import Annotated
from uuid import UUID
import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Text, and_, cast, func, literal, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge_tree import (
    PageRevisionRow, WorkspaceNodeRow, active_nodes,
)
from .page_links import PageLinkRow
from .page_search import directory_path
from .retrieval_config import RetrievalConfigError, profile_from_environment
from .retrieval_embedding import EmbeddingUnavailable, OllamaEmbeddingProvider
from .retrieval_models import (
    IndexChunk, IndexChunkSource, IndexGeneration, IndexJob, PageIndexState, Vector1024,
)
from .retrieval_store import DesiredInput, IndexConflict, IndexStore, Scope, text_hash
from .retrieval_intent import input_fingerprint
from .workspaces import WorkspaceRow, select_owned_workspace
from .workspace_tags import PageTagRow, WorkspaceTagRow

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
FINAL_SNAPSHOT_ATTEMPTS = 2


@contextmanager
def _retrieval_transaction(engine: Engine):
    """Use one PostgreSQL snapshot for scope, ranking and source resolution."""
    with engine.connect() as connection:
        if engine.dialect.name == "postgresql":
            connection = connection.execution_options(isolation_level="REPEATABLE READ")
        with Session(bind=connection) as session, session.begin():
            yield session


class RetrievalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: SearchText
    page_ids: list[UUID] | None = Field(default=None, max_length=1000)
    tag_id: UUID | None = None
    limit: int = Field(default=10, ge=1, le=50, strict=True)

    @model_validator(mode="after")
    def unique_page_ids(self):
        if self.page_ids is not None and len(set(self.page_ids)) != len(self.page_ids):
            raise ValueError("page_ids must be unique")
        return self


class SourceEvidence(BaseModel):
    page_id: UUID
    revision: int
    block_id: str
    block_path: list[int | str]
    text_path: list[int | str]
    start_cp: int
    end_cp: int
    start_utf16: int
    end_utf16: int
    text: str


class RetrievalCandidate(BaseModel):
    page_id: UUID
    title: str
    revision: int
    path: list[str]
    score: float
    matched_by: list[str]
    excerpt: str
    sources: list[SourceEvidence]


class RetrievalResponse(BaseModel):
    kind: str = "candidates"
    mode: str
    complete: bool
    eligible_count: int
    ready_count: int
    candidates: list[RetrievalCandidate]


def _walk(value, path):
    for segment in path:
        value = value[segment]
    return value


def _source_evidence(session, page_id, revision, chunk_ids, blocks):
    if not chunk_ids:
        return []
    rows = session.scalars(select(IndexChunkSource).where(IndexChunkSource.chunk_id.in_(chunk_ids))
                           .order_by(IndexChunkSource.chunk_id, IndexChunkSource.occurrence_ordinal,
                                     IndexChunkSource.span_ordinal)).all()
    result = []
    seen = set()
    for row in rows:
        identity = (tuple(row.block_path), tuple(row.text_path), row.start_cp, row.end_cp, row.fragment_hash)
        if identity in seen:
            continue
        seen.add(identity)
        try:
            block = _walk(blocks, row.block_path)
            text = _walk(block, row.text_path)
            if (block.get("id") != row.block_id or not isinstance(text, str)
                    or text_hash(text[row.start_cp:row.end_cp]) != row.fragment_hash):
                continue
            fragment = text[row.start_cp:row.end_cp]
        except (IndexError, KeyError, TypeError):
            continue
        result.append(SourceEvidence(
            page_id=page_id, revision=revision, block_id=row.block_id, block_path=row.block_path,
            text_path=row.text_path, start_cp=row.start_cp, end_cp=row.end_cp,
            start_utf16=len(text[:row.start_cp].encode("utf-16-le")) // 2,
            end_utf16=len(text[:row.end_cp].encode("utf-16-le")) // 2, text=fragment,
        ))
    return result


def _literal_sources(page_id, revision, blocks, query, maximum=10):
    from .retrieval_chunker import _units
    matches = []
    seen = set()
    for unit in _units(blocks):
        for source in unit.sources:
            try:
                block = _walk(blocks, source.block_path)
                raw = _walk(block, source.text_path)
            except (IndexError, KeyError, TypeError):
                continue
            for found in re.finditer(re.escape(query), raw, re.IGNORECASE):
                key = (source.block_path, source.text_path, found.start(), found.end())
                if key in seen:
                    continue
                seen.add(key)
                matches.append(SourceEvidence(
                    page_id=page_id, revision=revision, block_id=source.block_id,
                    block_path=list(source.block_path), text_path=list(source.text_path),
                    start_cp=found.start(), end_cp=found.end(),
                    start_utf16=len(raw[:found.start()].encode("utf-16-le")) // 2,
                    end_utf16=len(raw[:found.end()].encode("utf-16-le")) // 2,
                    text=raw[found.start():found.end()],
                ))
                if len(matches) >= maximum:
                    return matches
    return matches


def _literal_fallback(session, workspace_id, page_rows, query, limit, eligible_count, ready_count):
    from .page_search import find_page_matches
    ids = [row.id for row in page_rows]
    titles = {row.id: row.title for row in page_rows}
    revisions = {row.page_id: row.blocks for row in session.scalars(
        select(PageRevisionRow).where(PageRevisionRow.page_id.in_(ids),
            PageRevisionRow.revision == WorkspaceNodeRow.current_revision)
        .join(WorkspaceNodeRow, and_(WorkspaceNodeRow.id == PageRevisionRow.page_id,
                                     WorkspaceNodeRow.workspace_id == workspace_id))
    ).all()}
    row_map = {row.id: row for row in page_rows}
    search_rows = [(row.id, row.parent_id, row.title, revisions.get(row.id)) for row in page_rows]
    matches = find_page_matches(search_rows, query, titles)[:limit]
    nodes = {row.id: (row.parent_id, row.title) for row in session.scalars(
        select(WorkspaceNodeRow).where(active_nodes(workspace_id))
    ).all()}
    return RetrievalResponse(
        mode="literal_fallback", complete=False, eligible_count=eligible_count, ready_count=ready_count,
        candidates=[RetrievalCandidate(
            page_id=match.page_id, title=match.title, revision=row_map[match.page_id].current_revision,
            path=directory_path(match.page_id, nodes), score=1.0, matched_by=["literal"],
            excerpt=match.excerpt,
            sources=_literal_sources(match.page_id, row_map[match.page_id].current_revision,
                                     revisions.get(match.page_id, []), query),
        ) for match in matches],
    )


def _resolve_scope(session, owner_id, workspace_id, data: RetrievalRequest, *, lock=False):
    workspace_query = select(WorkspaceRow.id).where(
        WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
    )
    if lock:
        # Workspace mutations use this row as their first write lock. Holding a
        # shared lock through the final response snapshot stabilizes ownership
        # and prevents new/changed scope membership during assembly.
        workspace_query = workspace_query.with_for_update(read=True)
    if session.scalar(workspace_query) is None:
        raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
    query = select(WorkspaceNodeRow).where(active_nodes(workspace_id), WorkspaceNodeRow.kind == "page")
    if data.page_ids is not None:
        if not data.page_ids:
            return []
        query = query.where(WorkspaceNodeRow.id.in_(data.page_ids))
    query = query.order_by(WorkspaceNodeRow.id)
    if lock:
        query = query.with_for_update(read=True)
    rows = session.scalars(query).all()
    if data.page_ids is not None and len(rows) != len(data.page_ids):
        raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
    if data.tag_id is not None:
        tag_exists = session.scalar(select(WorkspaceTagRow.id).where(
            WorkspaceTagRow.workspace_id == workspace_id, WorkspaceTagRow.id == data.tag_id,
        ))
        if tag_exists is None:
            raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
        tagged = set(session.scalars(select(PageTagRow.page_id).where(
            PageTagRow.workspace_id == workspace_id, PageTagRow.tag_id == data.tag_id,
        )))
        rows = [row for row in rows if row.id in tagged]
    return rows


def _ready_generations(session, workspace_id, page_rows, profile):
    if not page_rows:
        return {}
    ids = [row.id for row in page_rows]
    state_rows = session.execute(select(PageIndexState, IndexGeneration).outerjoin(
        IndexGeneration, and_(IndexGeneration.id == PageIndexState.active_generation_id,
                              IndexGeneration.status == "active",
                              IndexGeneration.workspace_id == PageIndexState.workspace_id,
                              IndexGeneration.page_id == PageIndexState.page_id,
                              IndexGeneration.profile_key == PageIndexState.profile_key),
    ).where(PageIndexState.workspace_id == workspace_id, PageIndexState.page_id.in_(ids),
            PageIndexState.profile_key == profile.key)).all()
    states = {state.page_id: (state, generation) for state, generation in state_rows}
    ready = {}
    for row in page_rows:
        pair = states.get(row.id)
        if pair is None or pair[1] is None:
            continue
        state, generation = pair
        if (state.active_generation_id == generation.id and state.desired_revision == row.current_revision
                and generation.revision == row.current_revision and generation.title_hash == text_hash(row.title)
                and generation.lifecycle_seq == state.lifecycle_seq
                and generation.config_fingerprint == profile.config_fingerprint
                and generation.input_fingerprint == state.desired_input_fingerprint):
            ready[row.id] = generation
    return ready


def _search(session, workspace_id, page_rows, data, profile, query_vector, *, method="hybrid"):
    if method not in {"hybrid", "keyword", "semantic"}:
        raise ValueError("Unsupported Retrieval method")
    if not page_rows:
        return RetrievalResponse(mode=method, complete=True, eligible_count=0, ready_count=0, candidates=[])
    ids = [row.id for row in page_rows]
    ready = _ready_generations(session, workspace_id, page_rows, profile)
    if len(ready) != len(page_rows):
        if method == "semantic":
            return RetrievalResponse(mode="semantic_unavailable", complete=False, eligible_count=len(page_rows),
                                     ready_count=len(ready), candidates=[])
        return _literal_fallback(session, workspace_id, page_rows, data.query, data.limit,
                                 len(page_rows), len(ready))

    query = data.query
    candidates_depth = 50
    keyword = {}
    chunks_base = select(IndexChunk, IndexGeneration.page_id).join(
        IndexGeneration, IndexGeneration.id == IndexChunk.generation_id,
    ).where(IndexGeneration.id.in_([generation.id for generation in ready.values()]))
    if method in {"hybrid", "keyword"}:
        title_lc = query.casefold()
        for row in page_rows:
            if title_lc in row.title.casefold():
                keyword[row.id] = (0, None, 1.0)

        query_text = cast(literal(query), Text())
        like = IndexChunk.body.contains(query, autoescape=True)
        if len(query) >= 3:
            like = or_(like, IndexChunk.body.op("%")(query_text))
        body_rows = session.execute(chunks_base.add_columns(func.similarity(IndexChunk.body, query_text).label("trgm_score"))
            .where(like).order_by(func.similarity(IndexChunk.body, query_text).desc(), IndexChunk.id)
            .limit(candidates_depth)).all()
        for rank, (chunk, page_id, trgm_score) in enumerate(body_rows, 1):
            previous = keyword.get(page_id)
            if previous is None or previous[1] is None or rank < previous[0]:
                keyword[page_id] = (rank, chunk, float(trgm_score))

        # Only current titles of targets in this already authorized set may match.
        link_rows = session.execute(select(PageLinkRow.source_page_id, WorkspaceNodeRow.title).join(
            WorkspaceNodeRow, and_(WorkspaceNodeRow.id == PageLinkRow.target_page_id,
                                   WorkspaceNodeRow.workspace_id == PageLinkRow.workspace_id),
        ).where(PageLinkRow.workspace_id == workspace_id, PageLinkRow.source_page_id.in_(ids),
                PageLinkRow.target_page_id.in_(ids), active_nodes(workspace_id),
                WorkspaceNodeRow.kind == "page")).all()
        for source_id, target_title in link_rows:
            if title_lc in target_title.casefold() and source_id not in keyword:
                keyword[source_id] = (len(keyword) + 1, None, 0.9)

    vector_rank = {}
    if method in {"hybrid", "semantic"}:
        if query_vector is None:
            raise RuntimeError("A current Retrieval scope requires a query vector")
        vector = query_vector
        vector_literal = literal(vector, type_=Vector1024())
        distance = IndexChunk.embedding.op("<=>")(vector_literal)
        vector_rows = session.execute(chunks_base.order_by(distance, IndexChunk.id).limit(candidates_depth)).all()
        for rank, (chunk, page_id) in enumerate(vector_rows, 1):
            vector_rank.setdefault(page_id, (rank, chunk, 1.0 / (1.0 + rank)))

    nodes = {row.id: (row.parent_id, row.title) for row in session.scalars(
        select(WorkspaceNodeRow).where(active_nodes(workspace_id))
    ).all()}
    revisions = {page_id: session.get(PageRevisionRow, (page_id, row.current_revision))
                 for page_id, row in ((row.id, row) for row in page_rows)}
    fused = []
    for row in page_rows:
        k = keyword.get(row.id)
        v = vector_rank.get(row.id)
        score = ((0.7 if method == "hybrid" else 1.0) / (60 + k[0]) if k else 0) + (
            (0.3 if method == "hybrid" else 1.0) / (60 + v[0]) if v else 0
        )
        if not score:
            continue
        gen = ready[row.id]
        chosen = k[1] if k and k[1] else (v[1] if v else None)
        evidence_chunks = []
        if chosen is not None:
            ordinals = [chosen.ordinal - 1, chosen.ordinal, chosen.ordinal + 1]
            evidence_chunks = session.scalars(select(IndexChunk).where(
                IndexChunk.generation_id == gen.id, IndexChunk.ordinal.in_(ordinals),
            ).order_by(IndexChunk.ordinal)).all()
        snapshot = revisions[row.id]
        sources = _source_evidence(session, row.id, snapshot.revision,
                                   [item.id for item in evidence_chunks], snapshot.blocks) if snapshot else []
        fused.append(RetrievalCandidate(
            page_id=row.id, title=row.title, revision=row.current_revision, path=directory_path(row.id, nodes),
            score=score, matched_by=[name for name, found in (("keyword", k), ("vector", v)) if found],
            excerpt=chosen.body if chosen else row.title, sources=sources,
        ))
    fused.sort(key=lambda row: (-row.score, str(row.page_id)))
    return RetrievalResponse(mode=method, complete=True, eligible_count=len(page_rows), ready_count=len(ready),
                             candidates=fused[:data.limit])


def retrieval_router(engine: Engine, local_auth: LocalWorkspaceAuth | None) -> APIRouter:
    router = APIRouter(prefix="/api/workspaces/{workspace_id}")
    Owner = Annotated[UUID, Depends(workspace_owner_dependency(local_auth))]

    @router.post("/retrieval/search", response_model=RetrievalResponse)
    def search(workspace_id: UUID, owner_id: Owner, data: RetrievalRequest):
        if engine.dialect.name != "postgresql":
            with Session(engine) as session:
                if session.scalar(select(WorkspaceRow.id).where(
                    WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
                )) is None:
                    raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            raise HTTPException(status_code=501, detail={"code": "retrieval_unsupported"})

        try:
            profile = profile_from_environment(engine.dialect.name)
        except RetrievalConfigError as error:
            raise HTTPException(status_code=503, detail={"code": error.code}) from error

        # Preflight supplies no response data. It decides whether the external
        # query embedding is useful, then closes its snapshot before I/O.
        with _retrieval_transaction(engine) as session:
            preflight_rows = _resolve_scope(session, owner_id, workspace_id, data)
            preflight_ready = _ready_generations(session, workspace_id, preflight_rows, profile)
            needs_vector = bool(preflight_rows) and len(preflight_ready) == len(preflight_rows)

        query_vector = None
        provider = None

        def embed_query():
            nonlocal provider
            try:
                if provider is None:
                    provider = OllamaEmbeddingProvider(profile)
                return provider.embed([data.query])[0]
            except EmbeddingUnavailable as error:
                raise HTTPException(status_code=503, detail={"code": error.code}) from error

        if needs_vector:
            query_vector = embed_query()

        for attempt in range(FINAL_SNAPSHOT_ATTEMPTS):
            try:
                with _retrieval_transaction(engine) as session:
                    # This is the response's authorization/source snapshot. The
                    # locks are deliberately acquired after all model I/O.
                    rows = _resolve_scope(session, owner_id, workspace_id, data, lock=True)
                    ready = _ready_generations(session, workspace_id, rows, profile)
                    if not rows:
                        return RetrievalResponse(mode="hybrid", complete=True, eligible_count=0,
                                                 ready_count=0, candidates=[])
                    if len(ready) != len(rows):
                        response = _literal_fallback(session, workspace_id, rows, data.query, data.limit,
                                                     len(rows), len(ready))
                    elif query_vector is None:
                        needs_vector = True
                        response = None
                    else:
                        response = _search(session, workspace_id, rows, data, profile, query_vector)
                if needs_vector and query_vector is None:
                    query_vector = embed_query()
                    needs_vector = False
                    continue
                return response
            except DBAPIError as error:
                # PostgreSQL raises 40001 when REPEATABLE READ waited behind a
                # writer that changed a row after this snapshot began.
                if getattr(error.orig, "sqlstate", None) != "40001":
                    raise
                if attempt + 1 == FINAL_SNAPSHOT_ATTEMPTS:
                    raise HTTPException(status_code=409, detail={"code": "scope_changed"}) from error
            except IndexConflict as error:
                raise HTTPException(status_code=503, detail={"code": "retrieval_source_unavailable"}) from error
        raise HTTPException(status_code=409, detail={"code": "scope_changed"})

    @router.get("/retrieval/index-jobs/{job_id}")
    def get_job(workspace_id: UUID, job_id: UUID, owner_id: Owner):
        with Session(engine) as session:
            if session.scalar(select(WorkspaceRow.id).where(
                WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
            )) is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            if engine.dialect.name != "postgresql":
                raise HTTPException(status_code=501, detail={"code": "retrieval_unsupported"})
            row = session.scalar(select(IndexJob).where(IndexJob.id == job_id,
                IndexJob.workspace_id == workspace_id, IndexJob.profile_key.is_not(None)))
            if row is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            return {"id": row.id, "status": row.status, "attempt": row.attempt,
                    "error_code": row.error_code, "not_before": row.not_before}

    @router.get("/pages/{page_id}/retrieval/index-state")
    def get_state(workspace_id: UUID, page_id: UUID, owner_id: Owner):
        with Session(engine) as session:
            if session.scalar(select(WorkspaceRow.id).where(
                WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
            )) is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            if engine.dialect.name != "postgresql":
                raise HTTPException(status_code=501, detail={"code": "retrieval_unsupported"})
            try:
                profile = profile_from_environment(engine.dialect.name)
            except RetrievalConfigError as error:
                raise HTTPException(status_code=503, detail={"code": error.code}) from error
            page = session.scalar(select(WorkspaceNodeRow).where(active_nodes(workspace_id),
                WorkspaceNodeRow.id == page_id, WorkspaceNodeRow.kind == "page"))
            if page is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            scope = Scope(workspace_id, page_id, profile.key)
            state = session.get(PageIndexState, scope.key)
            job = session.scalar(select(IndexJob).where(IndexJob.workspace_id == workspace_id,
                IndexJob.page_id == page_id, IndexJob.profile_key == profile.key,
                IndexJob.status.in_(("queued", "running", "retry_wait"))).order_by(IndexJob.not_before.desc()))
            return {"intent_seq": state.intent_seq if state else 0,
                    "current_revision": page.current_revision,
                    "status": job.status if job else ("ready" if state and state.active_generation_id else "pending"),
                    "job_id": job.id if job else None}

    @router.post("/pages/{page_id}/retrieval/rebuild")
    def rebuild(workspace_id: UUID, page_id: UUID, owner_id: Owner, data: dict, response: Response):
        expected = data.get("expected_intent_seq") if set(data) == {"expected_intent_seq"} else None
        if type(expected) is not int or expected < 0:
            raise HTTPException(status_code=422, detail={"code": "invalid_input"})
        with Session(engine) as session, session.begin():
            if session.scalar(select(WorkspaceRow.id).where(
                WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
            )) is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            if engine.dialect.name != "postgresql":
                raise HTTPException(status_code=501, detail={"code": "retrieval_unsupported"})
            try:
                profile = profile_from_environment(engine.dialect.name)
                page = session.scalar(select(WorkspaceNodeRow).where(active_nodes(workspace_id),
                    WorkspaceNodeRow.id == page_id, WorkspaceNodeRow.kind == "page").with_for_update())
                if page is None:
                    raise IndexConflict("index_scope_unavailable")
                state = session.get(PageIndexState, (workspace_id, page_id, profile.key))
                blocks = session.get(PageRevisionRow, (page_id, page.current_revision)).blocks
                initial = DesiredInput(page.current_revision, text_hash(page.title), state.lifecycle_seq if state else 1,
                    profile.config_fingerprint, input_fingerprint(page.title, blocks))
                receipt = IndexStore(session).rebuild(owner_id, Scope(workspace_id, page_id, profile.key),
                                                       expected, initial)
                response.status_code = 200 if receipt.replayed else 202
                return {"job_id": receipt.job_id, "status": receipt.status, "replayed": receipt.replayed}
            except RetrievalConfigError as error:
                raise HTTPException(status_code=503, detail={"code": error.code}) from error
            except IndexConflict as error:
                code = "index_job_conflict" if error.args and error.args[0] in (
                    "index_intent_changed", "index_in_progress", "index_input_changed") else "resource_unavailable"
                raise HTTPException(status_code=409 if code == "index_job_conflict" else 404,
                                    detail={"code": code}) from error

    @router.post("/retrieval/index-jobs/{job_id}/retry")
    def retry(workspace_id: UUID, job_id: UUID, owner_id: Owner, response: Response):
        with Session(engine) as session, session.begin():
            if session.scalar(select(WorkspaceRow.id).where(
                WorkspaceRow.id == workspace_id, WorkspaceRow.owner_id == owner_id,
            )) is None:
                raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
            if engine.dialect.name != "postgresql":
                raise HTTPException(status_code=501, detail={"code": "retrieval_unsupported"})
            try:
                profile = profile_from_environment(engine.dialect.name)
                job = session.scalar(select(IndexJob).where(IndexJob.id == job_id,
                    IndexJob.workspace_id == workspace_id, IndexJob.profile_key == profile.key))
                if job is None:
                    raise HTTPException(status_code=404, detail={"code": "resource_unavailable"})
                receipt = IndexStore(session).retry(owner_id, Scope(workspace_id, job.page_id, profile.key), job_id)
                response.status_code = 200 if receipt.replayed else 202
                return {"job_id": receipt.job_id, "status": receipt.status, "replayed": receipt.replayed}
            except RetrievalConfigError as error:
                raise HTTPException(status_code=503, detail={"code": error.code}) from error
            except IndexConflict as error:
                raise HTTPException(status_code=409, detail={"code": "index_job_conflict"}) from error

    return router
