"""Add the PostgreSQL retrieval projection. SQLite keeps only its business schema."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# Version-owned DDL. Changes to the live ORM metadata do not alter this revision.
DDL = (
    """CREATE TABLE index_jobs (
    id UUID NOT NULL,
    workspace_id UUID NOT NULL,
    page_id UUID NOT NULL,
    profile_key VARCHAR(128),
    kind VARCHAR(12) NOT NULL,
    cause VARCHAR(24) NOT NULL,
    status VARCHAR(16) NOT NULL,
    revision INTEGER,
    lifecycle_seq BIGINT,
    intent_seq BIGINT,
    title_hash VARCHAR(64),
    config_fingerprint VARCHAR(64),
    input_fingerprint VARCHAR(64),
    rebuild_from_intent_seq BIGINT,
    retry_of_job_id UUID,
    cleanup_generation_id UUID,
    not_before TIMESTAMP WITH TIME ZONE NOT NULL,
    attempt INTEGER NOT NULL,
    fence BIGINT NOT NULL,
    lease_owner VARCHAR(128),
    lease_until TIMESTAMP WITH TIME ZONE,
    error_code VARCHAR(48),
    finished_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT ck_index_job_status CHECK (status IN ('queued','running','retry_wait','succeeded','failed','superseded')),
    CONSTRAINT ck_index_job_lease CHECK ((status = 'running' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'running' AND lease_owner IS NULL AND lease_until IS NULL)),
    CONSTRAINT ck_index_job_finish CHECK ((finished_at IS NOT NULL) = (status IN ('succeeded','failed','superseded'))),
    CONSTRAINT ck_index_job_attempt CHECK (attempt BETWEEN 0 AND 4 AND fence >= attempt AND (attempt > 0 OR status <> 'running')),
    CONSTRAINT ck_index_job_kind CHECK ((kind = 'index' AND profile_key IS NOT NULL AND cleanup_generation_id IS NULL AND revision IS NOT NULL AND revision > 0 AND lifecycle_seq IS NOT NULL AND lifecycle_seq > 0 AND intent_seq IS NOT NULL AND intent_seq > 0 AND title_hash IS NOT NULL AND config_fingerprint IS NOT NULL AND input_fingerprint IS NOT NULL AND (rebuild_from_intent_seq IS NULL OR (rebuild_from_intent_seq >= 0 AND rebuild_from_intent_seq = intent_seq - 1 AND retry_of_job_id IS NULL))) OR (kind = 'cleanup' AND ((profile_key IS NULL) = (cleanup_generation_id IS NULL)) AND revision IS NULL AND lifecycle_seq IS NULL AND intent_seq IS NULL AND title_hash IS NULL AND config_fingerprint IS NULL AND input_fingerprint IS NULL AND rebuild_from_intent_seq IS NULL AND retry_of_job_id IS NULL)),
    CONSTRAINT ck_index_job_retry_parent CHECK (retry_of_job_id IS NULL OR retry_of_job_id <> id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
)""",
    """CREATE INDEX ix_index_job_ready ON index_jobs (status, not_before, lease_until)""",
    """CREATE INDEX ix_index_job_scope ON index_jobs (workspace_id, page_id, profile_key)""",
    """CREATE UNIQUE INDEX uq_index_job_cleanup_generation ON index_jobs (workspace_id, page_id, profile_key, cleanup_generation_id) WHERE kind = 'cleanup' AND cleanup_generation_id IS NOT NULL""",
    """CREATE UNIQUE INDEX uq_index_job_cleanup_page ON index_jobs (workspace_id, page_id) WHERE kind = 'cleanup' AND profile_key IS NULL""",
    """CREATE UNIQUE INDEX uq_index_job_current ON index_jobs (workspace_id, page_id, profile_key) WHERE kind = 'index' AND status IN ('queued','running','retry_wait')""",
    """CREATE UNIQUE INDEX uq_index_job_rebuild ON index_jobs (workspace_id, page_id, profile_key, rebuild_from_intent_seq) WHERE rebuild_from_intent_seq IS NOT NULL""",
    """CREATE UNIQUE INDEX uq_index_job_retry ON index_jobs (retry_of_job_id) WHERE retry_of_job_id IS NOT NULL""",
    """CREATE TABLE index_generations (
    id UUID NOT NULL,
    workspace_id UUID NOT NULL,
    page_id UUID NOT NULL,
    profile_key VARCHAR(128) NOT NULL,
    job_id UUID NOT NULL,
    claim_fence BIGINT NOT NULL,
    revision INTEGER NOT NULL,
    lifecycle_seq BIGINT NOT NULL,
    intent_seq BIGINT NOT NULL,
    title_hash VARCHAR(64) NOT NULL,
    config_fingerprint VARCHAR(64) NOT NULL,
    input_fingerprint VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL,
    chunk_count INTEGER NOT NULL,
    manifest_digest VARCHAR(64) NOT NULL,
    finished_at TIMESTAMP WITH TIME ZONE,
    purged_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT uq_index_generation_scope_id UNIQUE (workspace_id, page_id, profile_key, id),
    CONSTRAINT uq_index_generation_claim UNIQUE (job_id, claim_fence),
    CONSTRAINT ck_index_generation_status CHECK (status IN ('building','ready','active','retired','failed','superseded')),
    CONSTRAINT ck_index_generation_versions CHECK (chunk_count >= 0 AND claim_fence > 0 AND revision > 0 AND lifecycle_seq > 0 AND intent_seq > 0),
    CONSTRAINT ck_index_generation_retention CHECK ((finished_at IS NOT NULL) = (status IN ('retired','failed','superseded')) AND (purged_at IS NULL OR finished_at IS NOT NULL)),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
)""",
    """CREATE INDEX ix_index_generation_scope_status ON index_generations (workspace_id, page_id, profile_key, status)""",
    """CREATE UNIQUE INDEX uq_index_generation_active ON index_generations (workspace_id, page_id, profile_key) WHERE status = 'active'""",
    """CREATE TABLE page_index_states (
    workspace_id UUID NOT NULL,
    page_id UUID NOT NULL,
    profile_key VARCHAR(128) NOT NULL,
    lifecycle_seq BIGINT NOT NULL,
    intent_seq BIGINT NOT NULL,
    desired_revision INTEGER NOT NULL,
    desired_title_hash VARCHAR(64) NOT NULL,
    config_fingerprint VARCHAR(64) NOT NULL,
    desired_input_fingerprint VARCHAR(64) NOT NULL,
    active_generation_id UUID,
    PRIMARY KEY (workspace_id, page_id, profile_key),
    CONSTRAINT fk_index_state_page FOREIGN KEY(workspace_id, page_id) REFERENCES workspace_nodes (workspace_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_index_state_active_generation FOREIGN KEY(workspace_id, page_id, profile_key, active_generation_id) REFERENCES index_generations (workspace_id, page_id, profile_key, id),
    CONSTRAINT ck_index_state_versions CHECK (intent_seq > 0 AND lifecycle_seq > 0 AND desired_revision > 0)
)""",
    """CREATE TABLE index_chunks (
    id UUID NOT NULL,
    generation_id UUID NOT NULL,
    ordinal INTEGER NOT NULL,
    body TEXT NOT NULL,
    embedding vector(1024) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    input_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_index_chunk_ordinal UNIQUE (generation_id, ordinal),
    CONSTRAINT ck_index_chunk_ordinal CHECK (ordinal >= 0),
    FOREIGN KEY(generation_id) REFERENCES index_generations (id) ON DELETE CASCADE
)""",
    """CREATE INDEX ix_index_chunk_trgm ON index_chunks USING gin (body gin_trgm_ops)""",
    """CREATE INDEX ix_index_chunk_vector ON index_chunks USING hnsw (embedding vector_cosine_ops)""",
    """CREATE TABLE index_chunk_sources (
    chunk_id UUID NOT NULL,
    occurrence_ordinal INTEGER NOT NULL,
    span_ordinal INTEGER NOT NULL,
    block_id TEXT NOT NULL,
    block_path JSONB NOT NULL,
    text_path JSONB NOT NULL,
    start_cp INTEGER NOT NULL,
    end_cp INTEGER NOT NULL,
    fragment_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (chunk_id, occurrence_ordinal, span_ordinal),
    CONSTRAINT ck_index_source_range CHECK (occurrence_ordinal >= 0 AND span_ordinal >= 0 AND start_cp >= 0 AND end_cp > start_cp),
    CONSTRAINT ck_index_source_paths CHECK (jsonb_typeof(block_path) = 'array' AND jsonb_typeof(text_path) = 'array'),
    FOREIGN KEY(chunk_id) REFERENCES index_chunks (id) ON DELETE CASCADE
)""",
)


def upgrade():
    context = op.get_context()
    if context.dialect.name != "postgresql":
        return
    # Extensions are provisioned by the operator. Use their actual schemas, preserving the
    # selected business schema first even in a schema-isolated test environment.
    op.execute("""
        DO $folio$
        DECLARE
            extension_path text;
        BEGIN
            SELECT string_agg(quote_ident(n.nspname), ', ' ORDER BY e.extname)
              INTO extension_path
              FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
             WHERE e.extname IN ('vector', 'pg_trgm')
            HAVING count(*) = 2;
            IF extension_path IS NULL THEN
                RAISE EXCEPTION 'Folio Retrieval requires preinstalled vector and pg_trgm extensions';
            END IF;
            PERFORM set_config('search_path', current_setting('search_path') || ', ' || extension_path, true);
        END
        $folio$
    """)
    for statement in DDL:
        op.execute(statement)


def downgrade():
    if op.get_context().dialect.name == "postgresql":
        for table in ("index_chunk_sources", "index_chunks", "page_index_states", "index_generations", "index_jobs"):
            op.drop_table(table)
