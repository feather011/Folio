"""Authorized reads of exact Knowledge revisions for Runtime and citations."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent_runtime.contracts import ActorIdentity
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes


class FrozenPageContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    page_id: UUID
    revision_id: UUID
    revision_number: int
    title_snapshot: str
    blocks: tuple[dict[str, Any], ...]


class SourceUnavailable(Exception):
    """The requested exact revision is no longer available to this actor."""


def read_exact_revisions_in_uow(
    session: Session, actor: ActorIdentity, refs: tuple[tuple[UUID, UUID], ...],
) -> tuple[FrozenPageContent, ...]:
    """Read an authorized Page/Revision batch under the caller's Workspace UoW.

    The caller owns the Workspace consistency lock. Checking the active Page
    and selecting its exact immutable Revision in the same transaction avoids
    a Context-specific service dependency and closes check-then-read races.
    """
    if len({page_id for page_id, _ in refs}) != len(refs):
        raise SourceUnavailable
    found: dict[tuple[UUID, UUID], FrozenPageContent] = {}
    for page_id, revision_id in refs:
        row = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
            PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
        ).where(
            active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.id == page_id, PageRevisionRow.revision_id == revision_id,
        )).one_or_none()
        if row is None:
            raise SourceUnavailable
        page, revision = row
        found[(page_id, revision_id)] = FrozenPageContent(
            page_id=page_id, revision_id=revision_id, revision_number=revision.revision,
            title_snapshot=page.title, blocks=tuple(revision.blocks),
        )
    return tuple(found[(page_id, revision_id)] for page_id, revision_id in refs)
