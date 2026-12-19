"""PostgreSQL-only persistence for the Retrieval V1 projection."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Integer, BigInteger, String, Text, UniqueConstraint, Uuid, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from .knowledge import Base


class Vector1024(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **_):
        return "vector(1024)"

    def bind_processor(self, dialect):
        return lambda values: "[" + ",".join(map(str, values)) + "]"

    def result_processor(self, dialect, coltype):
        return lambda value: tuple(map(float, value[1:-1].split(",")))


NONTERMINAL = ("queued", "running", "retry_wait")
INDEX_SCOPE = ("workspace_id", "page_id", "profile_key")


class PageIndexState(Base):
    __tablename__ = "page_index_states"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "page_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
                             ondelete="CASCADE", name="fk_index_state_page"),
        ForeignKeyConstraint(
            [*INDEX_SCOPE, "active_generation_id"],
            [f"index_generations.{field}" for field in (*INDEX_SCOPE, "id")],
            name="fk_index_state_active_generation",
        ),
        CheckConstraint("intent_seq > 0 AND lifecycle_seq > 0 AND desired_revision > 0", name="ck_index_state_versions"),
    )
    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    profile_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    lifecycle_seq: Mapped[int] = mapped_column(BigInteger)
    intent_seq: Mapped[int] = mapped_column(BigInteger)
    desired_revision: Mapped[int]
    desired_title_hash: Mapped[str] = mapped_column(String(64))
    config_fingerprint: Mapped[str] = mapped_column(String(64))
    desired_input_fingerprint: Mapped[str] = mapped_column(String(64))
    active_generation_id: Mapped[UUID | None]


class IndexJob(Base):
    __tablename__ = "index_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','retry_wait','succeeded','failed','superseded')",
                        name="ck_index_job_status"),
        CheckConstraint("(status = 'running' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL) OR "
                        "(status <> 'running' AND lease_owner IS NULL AND lease_until IS NULL)", name="ck_index_job_lease"),
        CheckConstraint("(finished_at IS NOT NULL) = (status IN ('succeeded','failed','superseded'))",
                        name="ck_index_job_finish"),
        CheckConstraint("attempt BETWEEN 0 AND 4 AND fence >= attempt AND (attempt > 0 OR status <> 'running')",
                        name="ck_index_job_attempt"),
        CheckConstraint(
            "(kind = 'index' AND profile_key IS NOT NULL AND cleanup_generation_id IS NULL AND "
            "revision IS NOT NULL AND revision > 0 AND lifecycle_seq IS NOT NULL AND lifecycle_seq > 0 AND "
            "intent_seq IS NOT NULL AND intent_seq > 0 AND title_hash IS NOT NULL AND config_fingerprint IS NOT NULL "
            "AND input_fingerprint IS NOT NULL AND (rebuild_from_intent_seq IS NULL OR "
            "(rebuild_from_intent_seq >= 0 AND rebuild_from_intent_seq = intent_seq - 1 AND retry_of_job_id IS NULL))) OR "
            "(kind = 'cleanup' AND ((profile_key IS NULL) = (cleanup_generation_id IS NULL)) AND "
            "revision IS NULL AND lifecycle_seq IS NULL AND intent_seq IS NULL AND title_hash IS NULL AND "
            "config_fingerprint IS NULL AND input_fingerprint IS NULL AND rebuild_from_intent_seq IS NULL "
            "AND retry_of_job_id IS NULL)",
            name="ck_index_job_kind",
        ),
        Index("uq_index_job_current", *INDEX_SCOPE, unique=True,
              postgresql_where=text("kind = 'index' AND status IN ('queued','running','retry_wait')")),
        Index("uq_index_job_rebuild", *INDEX_SCOPE, "rebuild_from_intent_seq", unique=True,
              postgresql_where=text("rebuild_from_intent_seq IS NOT NULL")),
        Index("uq_index_job_retry", "retry_of_job_id", unique=True,
              postgresql_where=text("retry_of_job_id IS NOT NULL")),
        Index("uq_index_job_cleanup_generation", *INDEX_SCOPE, "cleanup_generation_id", unique=True,
              postgresql_where=text("kind = 'cleanup' AND cleanup_generation_id IS NOT NULL")),
        Index("uq_index_job_cleanup_page", "workspace_id", "page_id", unique=True,
              postgresql_where=text("kind = 'cleanup' AND profile_key IS NULL")),
        Index("ix_index_job_ready", "status", "not_before", "lease_until"),
        Index("ix_index_job_scope", *INDEX_SCOPE),
        CheckConstraint("retry_of_job_id IS NULL OR retry_of_job_id <> id", name="ck_index_job_retry_parent"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    page_id: Mapped[UUID]
    profile_key: Mapped[str | None] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(12))
    cause: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int | None]
    lifecycle_seq: Mapped[int | None] = mapped_column(BigInteger)
    intent_seq: Mapped[int | None] = mapped_column(BigInteger)
    title_hash: Mapped[str | None] = mapped_column(String(64))
    config_fingerprint: Mapped[str | None] = mapped_column(String(64))
    input_fingerprint: Mapped[str | None] = mapped_column(String(64))
    rebuild_from_intent_seq: Mapped[int | None] = mapped_column(BigInteger)
    retry_of_job_id: Mapped[UUID | None]
    cleanup_generation_id: Mapped[UUID | None]
    not_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[int]
    fence: Mapped[int] = mapped_column(BigInteger)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(48))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IndexGeneration(Base):
    __tablename__ = "index_generations"
    __table_args__ = (
        UniqueConstraint(*INDEX_SCOPE, "id", name="uq_index_generation_scope_id"),
        UniqueConstraint("job_id", "claim_fence", name="uq_index_generation_claim"),
        CheckConstraint("status IN ('building','ready','active','retired','failed','superseded')",
                        name="ck_index_generation_status"),
        CheckConstraint("chunk_count >= 0 AND claim_fence > 0 AND revision > 0 AND lifecycle_seq > 0 AND intent_seq > 0",
                        name="ck_index_generation_versions"),
        CheckConstraint("(finished_at IS NOT NULL) = (status IN ('retired','failed','superseded')) "
                        "AND (purged_at IS NULL OR finished_at IS NOT NULL)", name="ck_index_generation_retention"),
        Index("uq_index_generation_active", *INDEX_SCOPE, unique=True, postgresql_where=text("status = 'active'")),
        Index("ix_index_generation_scope_status", *INDEX_SCOPE, "status"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    page_id: Mapped[UUID]
    profile_key: Mapped[str] = mapped_column(String(128))
    job_id: Mapped[UUID]
    claim_fence: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int]
    lifecycle_seq: Mapped[int] = mapped_column(BigInteger)
    intent_seq: Mapped[int] = mapped_column(BigInteger)
    title_hash: Mapped[str] = mapped_column(String(64))
    config_fingerprint: Mapped[str] = mapped_column(String(64))
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    chunk_count: Mapped[int]
    manifest_digest: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IndexChunk(Base):
    __tablename__ = "index_chunks"
    __table_args__ = (
        UniqueConstraint("generation_id", "ordinal", name="uq_index_chunk_ordinal"),
        CheckConstraint("ordinal >= 0", name="ck_index_chunk_ordinal"),
        Index("ix_index_chunk_trgm", "body", postgresql_using="gin", postgresql_ops={"body": "gin_trgm_ops"}),
        Index("ix_index_chunk_vector", "embedding", postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"}),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    generation_id: Mapped[UUID] = mapped_column(ForeignKey("index_generations.id", ondelete="CASCADE"))
    ordinal: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    embedding: Mapped[tuple[float, ...]] = mapped_column(Vector1024())
    content_hash: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))


class IndexChunkSource(Base):
    __tablename__ = "index_chunk_sources"
    __table_args__ = (
        CheckConstraint("occurrence_ordinal >= 0 AND span_ordinal >= 0 AND start_cp >= 0 AND end_cp > start_cp",
                        name="ck_index_source_range"),
        CheckConstraint("jsonb_typeof(block_path) = 'array' AND jsonb_typeof(text_path) = 'array'",
                        name="ck_index_source_paths"),
    )
    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("index_chunks.id", ondelete="CASCADE"), primary_key=True)
    occurrence_ordinal: Mapped[int] = mapped_column(primary_key=True)
    span_ordinal: Mapped[int] = mapped_column(primary_key=True)
    block_id: Mapped[str] = mapped_column(Text)
    block_path: Mapped[list[int | str]] = mapped_column(JSONB)
    text_path: Mapped[list[int | str]] = mapped_column(JSONB)
    start_cp: Mapped[int]
    end_cp: Mapped[int]
    fragment_hash: Mapped[str] = mapped_column(String(64))
