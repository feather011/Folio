from alembic import context

from folio.knowledge import build_engine, database_url
from folio.knowledge_tree import WorkspaceNodeRow
from folio import context_models, markdown_import, retrieval_models, session_models, evidence_models, proposal_models, run_models, research_report_models, editing_draft_models, document_citation_models, curation_models  # Register shared tables.

url = context.config.attributes.get("database_url") or database_url()
projection_models = (
    retrieval_models.PageIndexState, retrieval_models.IndexJob, retrieval_models.IndexGeneration,
    retrieval_models.IndexChunk, retrieval_models.IndexChunkSource,
)
projection_tables = {model.__tablename__ for model in projection_models}


def include_object(object_, name, type_, reflected, compare_to):
    if context.get_context().dialect.name == "sqlite":
        table_name = name if type_ == "table" else getattr(getattr(object_, "table", None), "name", None)
        return table_name not in projection_tables
    return True

if context.is_offline_mode():
    context.configure(url=url, target_metadata=WorkspaceNodeRow.metadata, literal_binds=True,
                      include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = build_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=WorkspaceNodeRow.metadata,
                              include_object=include_object)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
