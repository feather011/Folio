"""Measure CTX snapshot size and latency on isolated synthetic 1,000-Page stores."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from folio.context_domain import ContextCreate
from folio.context_models import ContextSnapshotPageRow, ContextSnapshotRow
from folio.context_service import ContextApplicationService
from folio.knowledge import build_engine
from folio.knowledge_tree import PageRevisionRow, WorkspaceNodeRow
from folio.workspaces import WorkspaceRow
from tests.db import migrate


def _database_size(engine, path: Path | None) -> int:
    if engine.dialect.name == "sqlite":
        assert path is not None
        return path.stat().st_size
    with engine.connect() as connection:
        return int(connection.scalar(text("""
            SELECT COALESCE(SUM(pg_total_relation_size(format('%I.%I', schemaname, tablename))), 0)
            FROM pg_tables WHERE schemaname = current_schema()
        """)))


def _measure(database_url: str, page_count: int, database_path: Path | None = None) -> dict[str, float | int]:
    migrate(database_url)
    engine = build_engine(database_url)
    try:
        owner_id, workspace_id = uuid4(), uuid4()
        with Session(engine) as session, session.begin():
            session.add(WorkspaceRow(
                id=workspace_id, owner_id=owner_id, name="Synthetic scale test", is_default=True,
            ))
            session.flush()
            nodes = [WorkspaceNodeRow(
                id=uuid4(), workspace_id=workspace_id, parent_id=None, kind="page",
                title=f"Synthetic page {index:04d}", current_revision=1,
            ) for index in range(page_count)]
            node_ids = [node.id for node in nodes]
            session.add_all(nodes)
            session.flush()
            session.add_all(PageRevisionRow(
                page_id=node.id, revision=1,
                blocks=[{"id": "p-1", "type": "paragraph", "props": {},
                         "content": [{"type": "text", "text": f"Synthetic content for page {index:04d}."}],
                         "children": []}],
            ) for index, node in enumerate(nodes))

        service = ContextApplicationService(engine)
        context = service.create_context(owner_id, workspace_id, ContextCreate(name="Scale"))
        started = perf_counter()
        preview = service.preview_refresh(owner_id, workspace_id, context.id)
        preview_ms = (perf_counter() - started) * 1000
        before_refresh = _database_size(engine, database_path)
        started = perf_counter()
        snapshot = service.refresh(owner_id, workspace_id, context.id,
                                   preview.expected_config_version, preview.fingerprint or "")
        create_ms = (perf_counter() - started) * 1000
        after_create = _database_size(engine, database_path)

        with Session(engine) as session, session.begin():
            target = session.get(WorkspaceNodeRow, node_ids[0])
            session.add(PageRevisionRow(
                page_id=target.id, revision=2,
                blocks=[{"id": "p-2", "type": "paragraph", "props": {},
                         "content": [{"type": "text", "text": "Changed synthetic content."}], "children": []}],
            ))
            target.current_revision = 2
        started = perf_counter()
        next_preview = service.preview_refresh(owner_id, workspace_id, context.id)
        next_preview_ms = (perf_counter() - started) * 1000
        started = perf_counter()
        refreshed = service.refresh(owner_id, workspace_id, context.id,
                                    next_preview.expected_config_version, next_preview.fingerprint or "")
        refresh_ms = (perf_counter() - started) * 1000
        after_refresh = _database_size(engine, database_path)
        with Session(engine) as session:
            snapshot_count = len(session.scalars(select(ContextSnapshotRow.id).where(
                ContextSnapshotRow.context_id == context.id,
            )).all())
            manifest_count = len(session.scalars(select(ContextSnapshotPageRow.page_id).where(
                ContextSnapshotPageRow.snapshot_id == refreshed.id,
            )).all())
        return {
            "dialect": engine.dialect.name, "pages": page_count,
            "first_preview_ms": round(preview_ms, 2), "first_refresh_ms": round(create_ms, 2),
            "changed_preview_ms": round(next_preview_ms, 2), "changed_refresh_ms": round(refresh_ms, 2),
            "first_manifest_rows": len(snapshot.pages), "new_snapshot_rows": manifest_count,
            "snapshot_records": snapshot_count, "db_bytes_before_publish": before_refresh,
            "db_bytes_after_first": after_create, "db_bytes_after_refresh": after_refresh,
            "first_publish_growth_bytes": after_create - before_refresh,
            "refresh_growth_bytes": after_refresh - after_create,
        }
    finally:
        engine.dispose()


def measure_sqlite(page_count: int = 1000) -> dict[str, float | int]:
    with TemporaryDirectory(prefix="folio-ctx-scale-") as directory:
        database_path = Path(directory) / "ctx-scale.sqlite3"
        database_url = f"sqlite:///{database_path.as_posix()}"
        return _measure(database_url, page_count, database_path)


def measure_postgres(dsn: str, page_count: int = 1000) -> dict[str, float | int]:
    root_engine = build_engine(dsn)
    schema = f"ctx_scale_{uuid4().hex}"
    try:
        with root_engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        isolated_url = make_url(dsn).update_query_dict({"options": f"-csearch_path={schema},public"})
        return _measure(isolated_url.render_as_string(hide_password=False), page_count)
    finally:
        with root_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        root_engine.dispose()


if __name__ == "__main__":
    postgres_url = os.getenv("CTX_SCALE_POSTGRES_URL")
    print(measure_postgres(postgres_url) if postgres_url else measure_sqlite())
