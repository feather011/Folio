"""Restartable keyset backfill for the PostgreSQL Retrieval projection."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .knowledge import build_engine
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow
from .retrieval_intent import record_page_intent
from .retrieval_store import IndexConflict


@dataclass(frozen=True)
class BackfillResult:
    pages_seen: int
    intents_created_or_pending: int
    skipped_changed: int
    next_after_page_id: UUID | None


def backfill_page_indexes(
    engine: Engine,
    *,
    batch_size: int = 100,
    after_page_id: UUID | None = None,
    workspace_id: UUID | None = None,
) -> BackfillResult:
    """Record current active Page intents, committing one bounded batch at a time.

    Re-running from the beginning is safe: ``record_intent`` deduplicates an
    unchanged input fingerprint, and concurrent normal writes already record
    their own intent in the business transaction. A page that changes between
    enumeration and its locked read is counted as skipped and encountered by
    a subsequent complete sweep.
    """
    if engine.dialect.name != "postgresql":
        raise ValueError("retrieval_unsupported")
    if not 1 <= batch_size <= 1000:
        raise ValueError("invalid_batch_size")

    with Session(engine) as session:
        statement = select(WorkspaceNodeRow.id).where(
            WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.trash_entry_id.is_(None),
        )
        if workspace_id is not None:
            statement = statement.where(WorkspaceNodeRow.workspace_id == workspace_id)
        if after_page_id is not None:
            statement = statement.where(WorkspaceNodeRow.id > after_page_id)
        ids = list(session.scalars(statement.order_by(WorkspaceNodeRow.id).limit(batch_size)))

    created = changed = 0
    for page_id in ids:
        with Session(engine) as session, session.begin():
            page = session.scalar(select(WorkspaceNodeRow).where(
                WorkspaceNodeRow.id == page_id,
                WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.trash_entry_id.is_(None),
            ).with_for_update())
            if page is None:
                changed += 1
                continue
            revision = page.current_revision
            snapshot = session.get(PageRevisionRow, (page.id, revision))
            if snapshot is None:
                raise RuntimeError("backfill_revision_missing")
            try:
                record_page_intent(
                    session,
                    page.workspace_id,
                    page.id,
                    title=page.title,
                    revision=revision,
                    blocks=snapshot.blocks,
                )
                created += 1
            except IndexConflict as error:
                # A concurrent normal write may have advanced this page. Its
                # own transaction records the latest intent; the next sweep
                # reconciles anything that raced this snapshot.
                if error.args and error.args[0] == "index_input_changed":
                    changed += 1
                    continue
                raise

    return BackfillResult(len(ids), created, changed, ids[-1] if ids else after_page_id)


def main() -> None:
    from argparse import ArgumentParser
    from os import getenv

    parser = ArgumentParser(description="Backfill current Page indexing intents in PostgreSQL")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--after-page-id", type=UUID)
    parser.add_argument("--workspace-id", type=UUID)
    args = parser.parse_args()
    database_url = getenv("FOLIO_DATABASE_URL")
    if not database_url:
        parser.error("FOLIO_DATABASE_URL must point to the PostgreSQL business database")
    engine = build_engine(database_url)
    try:
        result = backfill_page_indexes(
            engine,
            batch_size=args.batch_size,
            after_page_id=args.after_page_id,
            workspace_id=args.workspace_id,
        )
        print(
            f"pages_seen={result.pages_seen} intents_created_or_pending={result.intents_created_or_pending} "
            f"skipped_changed={result.skipped_changed} next_after_page_id={result.next_after_page_id}"
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
