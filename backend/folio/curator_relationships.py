"""Read-only, bounded view of persisted Knowledge relationships."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .page_links import PageLinkRow
from .page_search import directory_path
from .workspaces import WorkspaceRow, select_owned_workspace
from .workspace_tags import PageTagRow, WorkspaceTagRow


class RelationshipPage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    title: str
    path: tuple[str, ...] = Field(max_length=32)
    tags: tuple[str, ...] = Field(max_length=100)


class StoredPageLink(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_page_id: UUID
    target_page_id: UUID
    relation: str = "stored_page_link"


class SharedTagGroup(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tag_id: UUID
    tag_name: str
    page_ids: tuple[UUID, ...] = Field(min_length=2, max_length=500)


class UnavailableStoredLinks(BaseModel):
    """Aggregate broken targets without retaining or disclosing their identity."""

    source_page_id: UUID
    count: int = Field(ge=1)


class RelationshipMap(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pages: tuple[RelationshipPage, ...] = Field(max_length=500)
    stored_links: tuple[StoredPageLink, ...] = Field(max_length=1000)
    unavailable_links: tuple[UnavailableStoredLinks, ...] = Field(max_length=500)
    shared_tags: tuple[SharedTagGroup, ...] = Field(max_length=500)
    page_limit: int = 500
    link_limit: int = 1000
    partial: bool


class CuratorRelationshipService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def read(self, owner_id: UUID, workspace_id: UUID) -> RelationshipMap:
        with Session(self.engine) as db:
            if db.scalar(select(WorkspaceRow.id).where(
                WorkspaceRow.owner_id == owner_id, WorkspaceRow.id == workspace_id,
            )) is None:
                raise HTTPException(status_code=404, detail="找不到工作空间。")

            # The map deliberately reads only current active metadata, never page bodies.
            page_rows = db.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
                PageRevisionRow.revision_id,
            ).join(PageRevisionRow, and_(
                PageRevisionRow.page_id == WorkspaceNodeRow.id,
                PageRevisionRow.revision == WorkspaceNodeRow.current_revision,
            )).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
            ).order_by(WorkspaceNodeRow.title, WorkspaceNodeRow.id).limit(501)).all()
            partial = len(page_rows) > 500
            page_rows = page_rows[:500]
            page_ids = {row.id for row in page_rows}

            # Resolve only ancestors of the bounded Page set instead of loading the
            # whole Workspace tree into memory just to render 500 paths.
            tree = {row.id: (row.parent_id, row.title) for row in page_rows}
            frontier = {row.parent_id for row in page_rows if row.parent_id is not None}
            visited = set(tree)
            for _depth in range(64):
                frontier -= visited
                if not frontier:
                    break
                ancestors = db.execute(select(
                    WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
                ).where(active_nodes(workspace_id), WorkspaceNodeRow.id.in_(frontier))).all()
                for ancestor in ancestors:
                    tree[ancestor.id] = (ancestor.parent_id, ancestor.title)
                    visited.add(ancestor.id)
                frontier = {ancestor.parent_id for ancestor in ancestors if ancestor.parent_id is not None}
            else:
                partial = partial or bool(frontier)

            page_tag_rows = db.execute(select(
                PageTagRow.page_id, WorkspaceTagRow.id, WorkspaceTagRow.name,
            ).join(WorkspaceTagRow, and_(
                WorkspaceTagRow.id == PageTagRow.tag_id,
                WorkspaceTagRow.workspace_id == PageTagRow.workspace_id,
            )).where(PageTagRow.workspace_id == workspace_id,
                     PageTagRow.page_id.in_(page_ids) if page_ids else False)
                .order_by(WorkspaceTagRow.name, PageTagRow.page_id).limit(5001)).all()
            partial = partial or len(page_tag_rows) > 5000
            page_tag_rows = page_tag_rows[:5000]
            tags_by_page: dict[UUID, list[str]] = {}
            pages_by_tag: dict[UUID, tuple[str, list[UUID]]] = {}
            for row in page_tag_rows:
                tags_by_page.setdefault(row.page_id, []).append(row.name)
                group = pages_by_tag.setdefault(row.id, (row.name, []))
                group[1].append(row.page_id)

            if any(len(values) > 100 for values in tags_by_page.values()):
                partial = True
                tags_by_page = {page_id: values[:100] for page_id, values in tags_by_page.items()}
            page_paths = {row.id: directory_path(row.id, tree) for row in page_rows}
            if any(len(path) > 32 for path in page_paths.values()):
                partial = True
            pages = tuple(RelationshipPage(
                page_id=row.id, revision_id=row.revision_id, title=row.title,
                path=tuple(page_paths[row.id][:32]),
                tags=tuple(tags_by_page.get(row.id, ())),
            ) for row in page_rows)

            link_rows = db.execute(select(
                PageLinkRow.source_page_id, PageLinkRow.target_page_id,
            ).where(PageLinkRow.workspace_id == workspace_id,
                    PageLinkRow.source_page_id.in_(page_ids) if page_ids else False)
                .order_by(PageLinkRow.source_page_id, PageLinkRow.target_page_id).limit(1001)).all()
            partial = partial or len(link_rows) > 1000
            bounded_link_rows = link_rows[:1000]
            target_ids = {row.target_page_id for row in bounded_link_rows}
            active_target_ids = set(db.scalars(select(WorkspaceNodeRow.id).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(target_ids) if target_ids else False,
            )).all())
            links = tuple(StoredPageLink(source_page_id=row.source_page_id,
                                         target_page_id=row.target_page_id)
                          for row in bounded_link_rows
                          if row.target_page_id in page_ids)
            unavailable_counts: dict[UUID, int] = {}
            for row in bounded_link_rows:
                # A live target omitted only because the page cap was reached is
                # not a broken relationship; unavailable targets expose no identity.
                if row.source_page_id in page_ids and row.target_page_id not in active_target_ids:
                    unavailable_counts[row.source_page_id] = unavailable_counts.get(row.source_page_id, 0) + 1
            unavailable_links = tuple(UnavailableStoredLinks(source_page_id=source_id, count=count)
                                      for source_id, count in sorted(unavailable_counts.items(), key=lambda item: str(item[0])))
            all_groups = [SharedTagGroup(tag_id=tag_id, tag_name=name,
                                         page_ids=tuple(sorted(set(ids), key=str)))
                          for tag_id, (name, ids) in pages_by_tag.items()
                          if len(set(ids)) >= 2]
            partial = partial or len(all_groups) > 500
            groups = tuple(all_groups[:500])
            return RelationshipMap(pages=pages, stored_links=links, unavailable_links=unavailable_links,
                                   shared_tags=groups, partial=partial)


def curator_relationship_router(engine: Engine, local_auth: LocalWorkspaceAuth | None) -> APIRouter:
    require_owner = workspace_owner_dependency(local_auth)
    Owner = Annotated[UUID, Depends(require_owner)]
    router = APIRouter(prefix="/api/workspaces")
    service = CuratorRelationshipService(engine)

    @router.get("/{workspace_id}/curator/relationships", response_model=RelationshipMap)
    def relationships(workspace_id: UUID, owner_id: Owner) -> RelationshipMap:
        return service.read(owner_id, workspace_id)

    return router
