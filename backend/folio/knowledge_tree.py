from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Integer, String, UniqueConstraint, Uuid, and_, delete, func, select, text, update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge import Base, NoteEdit
from .page_links import (
    Backlink, BacklinkList, MalformedPageLink, PageLinkRow, PageTarget, PageTargetRequest,
    UnavailablePageTarget, page_link_counts,
)
from .page_search import PageSearchResult, directory_path, find_page_matches
from .workspaces import select_owned_workspace
from .workspace_tags import PageTagRow, TagName, TagNameConflict, WorkspaceTag, WorkspaceTagRow

NodeKind = Literal["folder", "page"]
NodeTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")]
TrashMode = Literal["keep-children", "subtree"]
Confirmation = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class TrashEntryRow(Base):
    __tablename__ = "trash_entries"
    __table_args__ = (Index("ix_trash_entries_workspace", "workspace_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("workspaces.id"))
    root_node_id: Mapped[UUID] = mapped_column(Uuid)
    original_parent_id: Mapped[UUID | None] = mapped_column(Uuid)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkspaceNodeRow(Base):
    __tablename__ = "workspace_nodes"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_workspace_nodes_workspace_id_id"),
        ForeignKeyConstraint(
            ["workspace_id", "parent_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            name="fk_workspace_nodes_parent_in_workspace",
        ),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_workspace_nodes_parent_not_self"),
        CheckConstraint(
            "(kind = 'folder' AND current_revision IS NULL) OR "
            "(kind = 'page' AND current_revision IS NOT NULL AND current_revision >= 1)",
            name="ck_workspace_nodes_kind_revision",
        ),
        Index("ix_workspace_nodes_parent", "workspace_id", "parent_id"),
        Index("ix_workspace_nodes_trash", "workspace_id", "trash_entry_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("workspaces.id"))
    parent_id: Mapped[UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(6))
    title: Mapped[str] = mapped_column(String(120))
    current_revision: Mapped[int | None] = mapped_column(Integer)
    trash_entry_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey(
        "trash_entries.id", name="fk_workspace_nodes_trash_entry",
    ))


class PageRevisionRow(Base):
    __tablename__ = "page_revisions"

    page_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("workspace_nodes.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, default=uuid4, nullable=False, unique=True)
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: NodeKind
    title: NodeTitle
    parent_id: UUID | None = None


class NodePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: NodeTitle | None = None
    parent_id: UUID | None = None

    @model_validator(mode="after")
    def validate_patch(self):
        if len(self.model_fields_set) != 1 or ("title" in self.model_fields_set and self.title is None):
            raise ValueError("Provide either a title or parent_id. A supplied title must be a string.")
        return self


class WorkspaceNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    parent_id: UUID | None
    kind: NodeKind
    title: str


class PageDocument(BaseModel):
    id: UUID
    title: str
    blocks: list[dict[str, Any]]
    version: int


class PageEdit(NoteEdit):
    model_config = ConfigDict(extra="forbid")


class PageRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, strict=True)


class PageRevisionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int = Field(validation_alias="revision")
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def add_utc_to_naive_timestamp(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class PageRevisionDocument(PageRevisionSummary):
    page_id: UUID
    blocks: list[dict[str, Any]]


class ExactPageRevision(BaseModel):
    """Stable internal revision identity while preserving the public integer history API."""

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    blocks: list[dict[str, Any]]


class TrashPreview(BaseModel):
    confirmation: str
    node_count: int
    page_count: int
    promoted_count: int = 0
    destination_title: str | None = None


class TrashEntry(BaseModel):
    id: UUID
    node_id: UUID
    title: str
    kind: NodeKind
    deleted_at: datetime
    node_count: int

    @field_validator("deleted_at")
    @classmethod
    def add_utc_to_naive_timestamp(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class EmptyTrash(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Confirmation


@dataclass
class NodeTrashScope:
    archived_ids: list[UUID]
    preview: TrashPreview


class KnowledgeItemNotFound(Exception):
    pass


class InvalidParentKind(Exception):
    pass


class CyclicParent(Exception):
    pass


class NodeHasChildren(Exception):
    pass


class TrashScopeChanged(Exception):
    pass


class PageVersionConflict(Exception):
    pass


def active_nodes(workspace_id: UUID):
    return and_(WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.trash_entry_id.is_(None))


def confirm_scope(*values: Any) -> str:
    return sha256(json.dumps(values, default=str, separators=(",", ":")).encode()).hexdigest()


class KnowledgeTreeService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _require_workspace(self, session: Session, owner_id: UUID, workspace_id: UUID, *, lock: bool = False):
        statement = select_owned_workspace(owner_id, workspace_id)
        if lock:
            if self.engine.dialect.name == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            else:
                statement = statement.with_for_update()
        workspace = session.scalars(statement).one_or_none()
        if workspace is None:
            raise KnowledgeItemNotFound
        return workspace

    @staticmethod
    def _require_node(session: Session, workspace_id: UUID, node_id: UUID) -> WorkspaceNodeRow:
        node = session.scalars(select(WorkspaceNodeRow).where(
            active_nodes(workspace_id), WorkspaceNodeRow.id == node_id,
        )).one_or_none()
        if node is None:
            raise KnowledgeItemNotFound
        return node

    def _require_page(self, session: Session, workspace_id: UUID, page_id: UUID) -> WorkspaceNodeRow:
        node = self._require_node(session, workspace_id, page_id)
        if node.kind != "page":
            raise KnowledgeItemNotFound
        return node

    def _require_parent(self, session: Session, workspace_id: UUID, parent_id: UUID, kind: str) -> WorkspaceNodeRow:
        parent = self._require_node(session, workspace_id, parent_id)
        if parent.kind == "page" and kind == "folder":
            raise InvalidParentKind
        return parent

    def list_nodes(self, owner_id: UUID, workspace_id: UUID) -> list[WorkspaceNode]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            nodes = session.scalars(select(WorkspaceNodeRow).where(
                active_nodes(workspace_id),
            ).order_by(WorkspaceNodeRow.title, WorkspaceNodeRow.id))
            return [WorkspaceNode.model_validate(node) for node in nodes]

    @staticmethod
    def _require_tag(session: Session, workspace_id: UUID, tag_id: UUID) -> WorkspaceTagRow:
        tag = session.scalar(select(WorkspaceTagRow).where(
            WorkspaceTagRow.workspace_id == workspace_id, WorkspaceTagRow.id == tag_id,
        ))
        if tag is None:
            raise KnowledgeItemNotFound
        return tag

    def list_tags(self, owner_id: UUID, workspace_id: UUID, page_id: UUID | None = None) -> list[WorkspaceTag]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            query = select(WorkspaceTagRow).where(WorkspaceTagRow.workspace_id == workspace_id)
            if page_id is not None:
                self._require_page(session, workspace_id, page_id)
                query = query.join(PageTagRow, and_(
                    PageTagRow.workspace_id == WorkspaceTagRow.workspace_id,
                    PageTagRow.tag_id == WorkspaceTagRow.id,
                )).where(PageTagRow.page_id == page_id)
            return [WorkspaceTag.model_validate(row) for row in session.scalars(
                query.order_by(WorkspaceTagRow.name_key, WorkspaceTagRow.id),
            )]

    def write_tag(
        self, owner_id: UUID, workspace_id: UUID, data: TagName, tag_id: UUID | None = None,
    ) -> WorkspaceTag:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            return self.write_tag_in_uow(session, owner_id, workspace_id, data, tag_id,
                                         workspace_locked=True)

    def write_tag_in_uow(self, session: Session, owner_id: UUID, workspace_id: UUID, data: TagName,
                         tag_id: UUID | None = None, *, workspace_locked: bool = False) -> WorkspaceTag:
        if not workspace_locked:
            self._require_workspace(session, owner_id, workspace_id, lock=True)
        else:
            self._require_workspace(session, owner_id, workspace_id)
        if tag_id is None:
            tag = WorkspaceTagRow(id=uuid4(), workspace_id=workspace_id)
            session.add(tag)
        else:
            tag = self._require_tag(session, workspace_id, tag_id)
        with session.no_autoflush:
            duplicate = session.scalar(select(WorkspaceTagRow.id).where(
                WorkspaceTagRow.workspace_id == workspace_id,
                WorkspaceTagRow.name_key == data.key, WorkspaceTagRow.id != tag.id,
            ))
        if duplicate is not None:
            raise TagNameConflict
        tag.name, tag.name_key = data.name, data.key
        return WorkspaceTag.model_validate(tag)

    def delete_tag(self, owner_id: UUID, workspace_id: UUID, tag_id: UUID) -> None:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            session.delete(self._require_tag(session, workspace_id, tag_id))

    def set_page_tag(self, owner_id: UUID, workspace_id: UUID, page_id: UUID, tag_id: UUID, present: bool) -> None:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            self.set_page_tag_in_uow(session, owner_id, workspace_id, page_id, tag_id, present,
                                     workspace_locked=True)

    def set_page_tag_in_uow(self, session: Session, owner_id: UUID, workspace_id: UUID, page_id: UUID,
                            tag_id: UUID, present: bool, *, workspace_locked: bool = False) -> None:
        if not workspace_locked:
            self._require_workspace(session, owner_id, workspace_id, lock=True)
        else:
            self._require_workspace(session, owner_id, workspace_id)
        self._require_page(session, workspace_id, page_id)
        self._require_tag(session, workspace_id, tag_id)
        assignment = session.get(PageTagRow, (workspace_id, page_id, tag_id))
        if present and assignment is None:
            session.add(PageTagRow(workspace_id=workspace_id, page_id=page_id, tag_id=tag_id))
        elif not present and assignment is not None:
            session.delete(assignment)

    def search_pages(
        self, owner_id: UUID, workspace_id: UUID, keyword: str, tag_id: UUID | None = None,
    ) -> list[PageSearchResult]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            current_revision = and_(
                WorkspaceNodeRow.id == PageRevisionRow.page_id,
                WorkspaceNodeRow.current_revision == PageRevisionRow.revision,
            )
            if tag_id is not None:
                self._require_tag(session, workspace_id, tag_id)
                tagged_pages = select(PageTagRow.page_id).where(
                    PageTagRow.workspace_id == workspace_id, PageTagRow.tag_id == tag_id,
                )
                current_revision = and_(current_revision, WorkspaceNodeRow.id.in_(tagged_pages))
            titles = {page_id: title for page_id, title in session.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.title,
            ).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
            ))}
            rows = session.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title, PageRevisionRow.blocks,
            ).outerjoin(PageRevisionRow, current_revision).where(active_nodes(workspace_id)).execution_options(yield_per=100))
            return find_page_matches(rows, keyword, titles)

    def resolve_links(self, owner_id: UUID, workspace_id: UUID, ids: list[UUID]) -> list[PageTarget]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            nodes = session.scalars(select(WorkspaceNodeRow).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(ids),
            ))
            targets = {
                node.id: PageTarget(page_id=node.id, status="trash") if node.trash_entry_id is not None
                else PageTarget(page_id=node.id, status="active", title=node.title)
                for node in nodes
            }
            return [targets.get(page_id) or PageTarget(page_id=page_id, status="missing") for page_id in dict.fromkeys(ids)]

    def list_backlinks(self, owner_id: UUID, workspace_id: UUID, page_id: UUID) -> BacklinkList:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            self._require_page(session, workspace_id, page_id)
            sources = session.scalars(select(WorkspaceNodeRow.id).join(
                PageLinkRow, and_(
                    PageLinkRow.source_page_id == WorkspaceNodeRow.id,
                    PageLinkRow.workspace_id == WorkspaceNodeRow.workspace_id,
                ),
            ).where(active_nodes(workspace_id), WorkspaceNodeRow.kind == "page", PageLinkRow.target_page_id == page_id)
                .order_by(WorkspaceNodeRow.title, WorkspaceNodeRow.id)).all()
            if not sources:
                return BacklinkList(source_count=0, sources=[])
            nodes = {node_id: (parent_id, title) for node_id, parent_id, title in session.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
            ).where(active_nodes(workspace_id)))}
            backlinks = [
                Backlink(page_id=source_id, title=nodes[source_id][1], path=directory_path(source_id, nodes))
                for source_id in sources if source_id in nodes
            ]
            return BacklinkList(source_count=len(backlinks), sources=backlinks)

    def create_node(self, owner_id: UUID, workspace_id: UUID, data: NodeCreate) -> WorkspaceNode:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            if data.parent_id is not None:
                self._require_parent(session, workspace_id, data.parent_id, data.kind)

            revision = 1 if data.kind == "page" else None
            node = WorkspaceNodeRow(id=uuid4(), workspace_id=workspace_id, current_revision=revision, **data.model_dump())
            session.add(node)
            if revision is not None:
                session.flush()
                blocks = [{
                    "id": str(uuid4()), "type": "paragraph", "props": {}, "content": [], "children": [],
                }]
                session.add(PageRevisionRow(page_id=node.id, revision=revision, blocks=blocks))
                session.flush()
                from .retrieval_intent import record_page_intent
                record_page_intent(session, workspace_id, node.id, title=node.title,
                                   revision=revision, blocks=blocks)
            return WorkspaceNode.model_validate(node)

    def create_page_in_uow(
        self, session: Session, workspace_id: UUID, *, title: str,
        blocks: list[dict[str, Any]], parent_id: UUID | None,
    ) -> WorkspaceNode:
        """Create a fully indexed Page inside a caller-owned, locked Workspace UoW.

        Research report saves use this primitive so the request binding, new Page,
        first immutable Revision, links and Retrieval intent share one transaction.
        The caller must already hold the Workspace write lock.
        """
        if parent_id is not None:
            parent = self._require_parent(session, workspace_id, parent_id, "page")
            if parent.kind != "folder":
                raise InvalidParentKind
        target_counts = page_link_counts(blocks)
        if target_counts:
            active_targets = set(session.scalars(select(WorkspaceNodeRow.id).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(target_counts),
            )))
            if active_targets != set(target_counts):
                raise UnavailablePageTarget
        page_id = uuid4()
        node = WorkspaceNodeRow(id=page_id, workspace_id=workspace_id, parent_id=parent_id,
                                 kind="page", title=title, current_revision=1)
        session.add(node)
        session.flush()
        session.add(PageRevisionRow(page_id=page_id, revision=1, blocks=blocks))
        session.add_all(PageLinkRow(workspace_id=workspace_id, source_page_id=page_id,
                                    target_page_id=target_id) for target_id in target_counts)
        session.flush()
        from .retrieval_intent import record_page_intent
        record_page_intent(session, workspace_id, page_id, title=title, revision=1, blocks=blocks)
        return WorkspaceNode.model_validate(node)

    def patch_node(self, owner_id: UUID, workspace_id: UUID, node_id: UUID, data: NodePatch) -> WorkspaceNode:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            return self.patch_node_in_uow(session, owner_id, workspace_id, node_id, data,
                                          workspace_locked=True)

    def patch_node_in_uow(self, session: Session, owner_id: UUID, workspace_id: UUID, node_id: UUID,
                          data: NodePatch, *, workspace_locked: bool = False) -> WorkspaceNode:
        if not workspace_locked:
            self._require_workspace(session, owner_id, workspace_id, lock=True)
        else:
            self._require_workspace(session, owner_id, workspace_id)
        node = self._require_node(session, workspace_id, node_id)
        if "parent_id" in data.model_fields_set:
            if data.parent_id is not None:
                ancestor = self._require_parent(session, workspace_id, data.parent_id, node.kind)
                visited = {node.id}
                while True:
                    if ancestor.id in visited:
                        raise CyclicParent
                    if ancestor.parent_id is None:
                        break
                    visited.add(ancestor.id)
                    ancestor = self._require_node(session, workspace_id, ancestor.parent_id)
            node.parent_id = data.parent_id
        title_changed = data.title is not None and data.title != node.title
        if data.title is not None:
            node.title = data.title
        if title_changed and node.kind == "page":
            snapshot = self._require_revision(session, node.id, node.current_revision)
            from .retrieval_intent import record_page_intent
            record_page_intent(session, workspace_id, node.id, title=node.title,
                               revision=snapshot.revision, blocks=snapshot.blocks)
        return WorkspaceNode.model_validate(node)

    def _trash_scope(
        self, session: Session, workspace_id: UUID, node: WorkspaceNodeRow, mode: TrashMode,
    ) -> NodeTrashScope:
        children = session.scalars(select(WorkspaceNodeRow.id).where(
            active_nodes(workspace_id), WorkspaceNodeRow.parent_id == node.id,
        ).order_by(WorkspaceNodeRow.id)).all()
        archived = [(node.id, node.kind)]
        promoted = children if mode == "keep-children" else []
        if mode == "subtree" and children:
            tree = select(WorkspaceNodeRow.id, WorkspaceNodeRow.kind).where(
                active_nodes(workspace_id), WorkspaceNodeRow.id == node.id,
            ).cte("active_subtree", recursive=True)
            tree = tree.union_all(select(WorkspaceNodeRow.id, WorkspaceNodeRow.kind).join(
                tree, WorkspaceNodeRow.parent_id == tree.c.id,
            ).where(active_nodes(workspace_id)))
            archived = session.execute(select(tree.c.id, tree.c.kind).order_by(tree.c.id)).all()
        destination = self._require_node(session, workspace_id, node.parent_id).title if promoted and node.parent_id else None
        archived_ids = [node_id for node_id, _ in archived]
        preview = TrashPreview(
            confirmation=confirm_scope("delete", workspace_id, node.id, mode, node.parent_id, archived_ids, list(promoted)),
            node_count=len(archived_ids),
            page_count=sum(kind == "page" for _, kind in archived),
            promoted_count=len(promoted),
            destination_title=destination,
        )
        return NodeTrashScope(archived_ids, preview)

    def preview_delete(self, owner_id: UUID, workspace_id: UUID, node_id: UUID, mode: TrashMode) -> TrashPreview:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            return self._trash_scope(session, workspace_id, self._require_node(session, workspace_id, node_id), mode).preview

    def delete_node(
        self, owner_id: UUID, workspace_id: UUID, node_id: UUID,
        mode: TrashMode = "keep-children", confirmation: str | None = None,
    ) -> None:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            node = self._require_node(session, workspace_id, node_id)
            scope = self._trash_scope(session, workspace_id, node, mode)
            if confirmation is None and (scope.preview.promoted_count or mode == "subtree"):
                raise NodeHasChildren
            if confirmation is not None and confirmation != scope.preview.confirmation:
                raise TrashScopeChanged
            entry = TrashEntryRow(
                id=uuid4(), workspace_id=workspace_id, root_node_id=node.id, original_parent_id=node.parent_id,
            )
            session.add(entry)
            session.flush()
            page_ids = session.scalars(select(WorkspaceNodeRow.id).where(
                active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(scope.archived_ids),
            )).all()
            from .retrieval_intent import revoke_page_intent
            for page_id in page_ids:
                revoke_page_intent(session, workspace_id, page_id)
            if scope.preview.promoted_count:
                session.execute(update(WorkspaceNodeRow).where(
                    active_nodes(workspace_id), WorkspaceNodeRow.parent_id == node.id,
                ).values(parent_id=node.parent_id))
            node.parent_id = None
            session.flush()
            session.execute(update(WorkspaceNodeRow).where(
                active_nodes(workspace_id), WorkspaceNodeRow.id.in_(scope.archived_ids),
            ).values(trash_entry_id=entry.id))

    def list_trash(self, owner_id: UUID, workspace_id: UUID) -> list[TrashEntry]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            counts = select(
                WorkspaceNodeRow.trash_entry_id, func.count().label("node_count"),
            ).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.trash_entry_id.is_not(None),
            ).group_by(WorkspaceNodeRow.trash_entry_id).subquery()
            entries = session.execute(select(
                TrashEntryRow.id, TrashEntryRow.root_node_id.label("node_id"), TrashEntryRow.deleted_at,
                WorkspaceNodeRow.title, WorkspaceNodeRow.kind, counts.c.node_count,
            ).select_from(TrashEntryRow).join(WorkspaceNodeRow, and_(
                WorkspaceNodeRow.id == TrashEntryRow.root_node_id, WorkspaceNodeRow.trash_entry_id == TrashEntryRow.id,
                WorkspaceNodeRow.workspace_id == workspace_id,
            )).join(counts, counts.c.trash_entry_id == TrashEntryRow.id).where(
                TrashEntryRow.workspace_id == workspace_id,
            ).order_by(TrashEntryRow.deleted_at.desc(), TrashEntryRow.id)).mappings()
            return [TrashEntry.model_validate(entry) for entry in entries]

    def restore_trash(self, owner_id: UUID, workspace_id: UUID, entry_id: UUID) -> WorkspaceNode:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            entry = session.scalar(select(TrashEntryRow).where(
                TrashEntryRow.id == entry_id, TrashEntryRow.workspace_id == workspace_id,
            ))
            if entry is None:
                raise KnowledgeItemNotFound
            root = session.scalars(select(WorkspaceNodeRow).where(
                WorkspaceNodeRow.id == entry.root_node_id, WorkspaceNodeRow.workspace_id == workspace_id,
                WorkspaceNodeRow.trash_entry_id == entry.id,
            )).one()
            if entry.original_parent_id is not None:
                try:
                    root.parent_id = self._require_parent(session, workspace_id, entry.original_parent_id, root.kind).id
                except (KnowledgeItemNotFound, InvalidParentKind):
                    root.parent_id = None
            session.flush()
            page_rows = session.scalars(select(WorkspaceNodeRow).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.trash_entry_id == entry.id,
                WorkspaceNodeRow.kind == "page",
            )).all()
            session.execute(update(WorkspaceNodeRow).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.trash_entry_id == entry.id,
            ).values(trash_entry_id=None))
            from .retrieval_intent import record_page_intent
            for page in page_rows:
                snapshot = self._require_revision(session, page.id, page.current_revision)
                record_page_intent(session, workspace_id, page.id, title=page.title,
                                   revision=snapshot.revision, blocks=snapshot.blocks, lifecycle_change=True)
            session.delete(entry)
            return WorkspaceNode.model_validate(root)

    @staticmethod
    def _empty_preview(session: Session, workspace_id: UUID) -> TrashPreview:
        entries = session.execute(select(
            TrashEntryRow.id, func.count(WorkspaceNodeRow.id),
            func.count().filter(WorkspaceNodeRow.kind == "page"),
        ).join(WorkspaceNodeRow, and_(
            WorkspaceNodeRow.trash_entry_id == TrashEntryRow.id, WorkspaceNodeRow.workspace_id == workspace_id,
        )).where(TrashEntryRow.workspace_id == workspace_id).group_by(TrashEntryRow.id).order_by(TrashEntryRow.id)).all()
        return TrashPreview(
            confirmation=confirm_scope("empty", workspace_id, [entry.id for entry in entries]),
            node_count=sum(entry[1] for entry in entries),
            page_count=sum(entry[2] for entry in entries),
        )

    def preview_empty_trash(self, owner_id: UUID, workspace_id: UUID) -> TrashPreview:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            return self._empty_preview(session, workspace_id)

    def empty_trash(self, owner_id: UUID, workspace_id: UUID, confirmation: str) -> None:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            if self._empty_preview(session, workspace_id).confirmation != confirmation:
                raise TrashScopeChanged
            entries = select(TrashEntryRow.id).where(TrashEntryRow.workspace_id == workspace_id)
            page_ids = session.scalars(select(WorkspaceNodeRow.id).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.trash_entry_id.in_(entries),
            )).all()
            from .proposal_service import clear_proposal_copies_for_pages
            clear_proposal_copies_for_pages(session, workspace_id, set(page_ids))
            from .retrieval_store import IndexStore, Scope
            if session.get_bind().dialect.name == "postgresql":
                store = IndexStore(session)
                for page_id in page_ids:
                    store.prepare_permanent_delete(workspace_id, page_id)
            session.execute(delete(WorkspaceNodeRow).where(
                WorkspaceNodeRow.workspace_id == workspace_id, WorkspaceNodeRow.trash_entry_id.in_(entries),
            ))
            session.execute(delete(TrashEntryRow).where(TrashEntryRow.workspace_id == workspace_id))

    def read_page(self, owner_id: UUID, workspace_id: UUID, page_id: UUID) -> PageDocument:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            node = self._require_page(session, workspace_id, page_id)
            snapshot = session.get(PageRevisionRow, (node.id, node.current_revision))
            if snapshot is None:
                raise KnowledgeItemNotFound
            return PageDocument(id=node.id, title=node.title, version=snapshot.revision, blocks=snapshot.blocks)

    def save_page(self, owner_id: UUID, workspace_id: UUID, page_id: UUID, edit: PageEdit) -> PageDocument:
        blocks = edit.model_dump(mode="json", exclude_unset=True)["blocks"]
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            page = self._require_page(session, workspace_id, page_id)
            if page.current_revision != edit.version:
                raise PageVersionConflict
            target_counts = page_link_counts(blocks)
            current = self._require_revision(session, page_id, edit.version)
            added = set(target_counts - page_link_counts(current.blocks))
            if added:
                active = set(session.scalars(select(WorkspaceNodeRow.id).where(
                    active_nodes(workspace_id), WorkspaceNodeRow.kind == "page", WorkspaceNodeRow.id.in_(added),
                )))
                if added != active:
                    raise UnavailablePageTarget
            return self._append_page_revision(session, workspace_id, page_id, edit.version, blocks, set(target_counts))

    def _append_page_revision(
        self, session: Session, workspace_id: UUID, page_id: UUID, version: int, blocks: list[dict[str, Any]],
        target_ids: set[UUID], *, citation_source_revision: int | None = None,
        new_citation_ids: set[UUID] | None = None,
    ) -> PageDocument:
        updated = session.execute(update(WorkspaceNodeRow).where(
            active_nodes(workspace_id),
            WorkspaceNodeRow.id == page_id,
            WorkspaceNodeRow.kind == "page",
            WorkspaceNodeRow.current_revision == version,
        ).values(current_revision=version + 1).returning(WorkspaceNodeRow.title)).one_or_none()
        if updated is None:
            self._require_page(session, workspace_id, page_id)
            raise PageVersionConflict

        session.add(PageRevisionRow(page_id=page_id, revision=version + 1, blocks=blocks))
        from .document_citation_service import copy_revision_citations
        copy_revision_citations(
            session, page_id=page_id,
            from_revision=version if citation_source_revision is None else citation_source_revision,
            to_revision=version + 1, blocks=blocks, allowed_new_citation_ids=new_citation_ids,
        )
        session.execute(delete(PageLinkRow).where(
            PageLinkRow.workspace_id == workspace_id, PageLinkRow.source_page_id == page_id,
        ))
        session.add_all(PageLinkRow(workspace_id=workspace_id, source_page_id=page_id, target_page_id=target_id)
                        for target_id in target_ids)
        session.flush()
        from .retrieval_intent import record_page_intent
        record_page_intent(session, workspace_id, page_id, title=updated.title,
                           revision=version + 1, blocks=blocks)
        return PageDocument(id=page_id, title=updated.title, version=version + 1, blocks=blocks)

    def restore_page(
        self, owner_id: UUID, workspace_id: UUID, page_id: UUID, revision: int, version: int,
    ) -> PageDocument:
        with Session(self.engine) as session, session.begin():
            self._require_workspace(session, owner_id, workspace_id, lock=True)
            self._require_page(session, workspace_id, page_id)
            snapshot = self._require_revision(session, page_id, revision)
            return self._append_page_revision(
                session, workspace_id, page_id, version, snapshot.blocks, set(page_link_counts(snapshot.blocks)),
                citation_source_revision=revision,
            )

    def list_revisions(self, owner_id: UUID, workspace_id: UUID, page_id: UUID) -> list[PageRevisionSummary]:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            self._require_page(session, workspace_id, page_id)
            summaries = session.execute(select(PageRevisionRow.revision, PageRevisionRow.created_at).where(
                PageRevisionRow.page_id == page_id,
            ).order_by(PageRevisionRow.revision.desc())).all()
            if not summaries:
                raise KnowledgeItemNotFound
            return [PageRevisionSummary.model_validate(row) for row in summaries]

    def read_revision(
        self, owner_id: UUID, workspace_id: UUID, page_id: UUID, revision: int,
    ) -> PageRevisionDocument:
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            self._require_page(session, workspace_id, page_id)
            return PageRevisionDocument.model_validate(self._require_revision(session, page_id, revision))

    def read_exact_revision(
        self, owner_id: UUID, workspace_id: UUID, page_id: UUID, revision_id: UUID,
    ) -> ExactPageRevision:
        """Read an exact immutable revision by its stable UUID after current authorization checks."""
        with Session(self.engine) as session:
            self._require_workspace(session, owner_id, workspace_id)
            self._require_page(session, workspace_id, page_id)
            row = session.scalar(select(PageRevisionRow).where(
                PageRevisionRow.page_id == page_id,
                PageRevisionRow.revision_id == revision_id,
            ))
            if row is None:
                raise KnowledgeItemNotFound
            return ExactPageRevision(
                page_id=page_id,
                revision_id=row.revision_id,
                revision_number=row.revision,
                blocks=row.blocks,
            )

    @staticmethod
    def _require_revision(session: Session, page_id: UUID, revision: int) -> PageRevisionRow:
        snapshot = session.get(PageRevisionRow, (page_id, revision))
        if snapshot is None:
            raise KnowledgeItemNotFound
        return snapshot


def knowledge_tree_router(engine: Engine, local_auth: LocalWorkspaceAuth | None) -> APIRouter:
    service = KnowledgeTreeService(engine)
    Owner = Annotated[UUID, Depends(workspace_owner_dependency(local_auth))]
    router = APIRouter(prefix="/api/workspaces/{workspace_id}")

    @router.get("/tags")
    def list_tags(workspace_id: UUID, owner_id: Owner) -> list[WorkspaceTag]:
        try:
            return service.list_tags(owner_id, workspace_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    def write_tag(workspace_id: UUID, owner_id: UUID, data: TagName, tag_id: UUID | None = None) -> WorkspaceTag:
        try:
            return service.write_tag(owner_id, workspace_id, data, tag_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except TagNameConflict as error:
            raise HTTPException(status_code=409, detail="此工作空间已有同名标签。") from error

    @router.post("/tags", status_code=201)
    def create_tag(workspace_id: UUID, owner_id: Owner, data: TagName) -> WorkspaceTag:
        return write_tag(workspace_id, owner_id, data)

    @router.patch("/tags/{tag_id}")
    def rename_tag(workspace_id: UUID, tag_id: UUID, owner_id: Owner, data: TagName) -> WorkspaceTag:
        return write_tag(workspace_id, owner_id, data, tag_id)

    @router.delete("/tags/{tag_id}", status_code=204)
    def delete_tag(workspace_id: UUID, tag_id: UUID, owner_id: Owner) -> Response:
        try:
            service.delete_tag(owner_id, workspace_id, tag_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        return Response(status_code=204)

    @router.get("/pages/{page_id}/tags")
    def list_page_tags(workspace_id: UUID, page_id: UUID, owner_id: Owner) -> list[WorkspaceTag]:
        try:
            return service.list_tags(owner_id, workspace_id, page_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    def update_page_tag(workspace_id: UUID, page_id: UUID, tag_id: UUID, owner_id: UUID, present: bool) -> Response:
        try:
            service.set_page_tag(owner_id, workspace_id, page_id, tag_id, present)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        return Response(status_code=204)

    @router.put("/pages/{page_id}/tags/{tag_id}", status_code=204)
    def add_tag(workspace_id: UUID, page_id: UUID, tag_id: UUID, owner_id: Owner) -> Response:
        return update_page_tag(workspace_id, page_id, tag_id, owner_id, True)

    @router.delete("/pages/{page_id}/tags/{tag_id}", status_code=204)
    def remove_tag(workspace_id: UUID, page_id: UUID, tag_id: UUID, owner_id: Owner) -> Response:
        return update_page_tag(workspace_id, page_id, tag_id, owner_id, False)

    @router.get("/search")
    def search_pages(
        workspace_id: UUID, owner_id: Owner, q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
        tag_id: UUID | None = None,
    ) -> list[PageSearchResult]:
        keyword = q.strip() if q else ""
        if not keyword and tag_id is None:
            raise HTTPException(status_code=422, detail="请输入搜索关键词。")
        try:
            return service.search_pages(owner_id, workspace_id, keyword, tag_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.get("/nodes")
    def list_nodes(workspace_id: UUID, owner_id: Owner) -> list[WorkspaceNode]:
        try:
            return service.list_nodes(owner_id, workspace_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.post("/nodes", status_code=201)
    def create_node(workspace_id: UUID, owner_id: Owner, data: NodeCreate) -> WorkspaceNode:
        try:
            return service.create_node(owner_id, workspace_id, data)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except InvalidParentKind as error:
            raise HTTPException(status_code=409, detail="页面下只能创建子页面。") from error

    @router.patch("/nodes/{node_id}")
    def patch_node(workspace_id: UUID, node_id: UUID, owner_id: Owner, data: NodePatch) -> WorkspaceNode:
        try:
            return service.patch_node(owner_id, workspace_id, node_id, data)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except InvalidParentKind as error:
            raise HTTPException(status_code=409, detail="文件夹不能移动到页面下。") from error
        except CyclicParent as error:
            raise HTTPException(status_code=409, detail="不能将节点移动到自身或其子项下。") from error

    @router.get("/nodes/{node_id}/trash-preview")
    def preview_delete(
        workspace_id: UUID, node_id: UUID, owner_id: Owner, mode: TrashMode = "keep-children",
    ) -> TrashPreview:
        try:
            return service.preview_delete(owner_id, workspace_id, node_id, mode)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.delete("/nodes/{node_id}", status_code=204)
    def delete_node(
        workspace_id: UUID, node_id: UUID, owner_id: Owner,
        mode: TrashMode | None = None, confirmation: Confirmation | None = None,
    ) -> Response:
        if (mode is None) != (confirmation is None):
            raise HTTPException(status_code=422, detail="请选择删除方式并确认影响范围。")
        try:
            service.delete_node(owner_id, workspace_id, node_id, mode or "keep-children", confirmation)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except NodeHasChildren as error:
            raise HTTPException(status_code=409, detail="此节点包含子项。请先预览并确认删除范围。") from error
        except TrashScopeChanged as error:
            raise HTTPException(status_code=409, detail="删除范围已变化，请重新确认。") from error
        return Response(status_code=204)

    @router.get("/trash")
    def list_trash(workspace_id: UUID, owner_id: Owner) -> list[TrashEntry]:
        try:
            return service.list_trash(owner_id, workspace_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.post("/trash/{entry_id}/restore")
    def restore_trash(workspace_id: UUID, entry_id: UUID, owner_id: Owner) -> WorkspaceNode:
        try:
            return service.restore_trash(owner_id, workspace_id, entry_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.get("/trash/empty-preview")
    def preview_empty_trash(workspace_id: UUID, owner_id: Owner) -> TrashPreview:
        try:
            return service.preview_empty_trash(owner_id, workspace_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.post("/trash/empty", status_code=204)
    def empty_trash(workspace_id: UUID, owner_id: Owner, data: EmptyTrash) -> Response:
        try:
            service.empty_trash(owner_id, workspace_id, data.confirmation)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except TrashScopeChanged as error:
            raise HTTPException(status_code=409, detail="回收站范围已变化，请重新确认。") from error
        return Response(status_code=204)

    @router.get("/pages/{page_id}")
    def read_page(workspace_id: UUID, page_id: UUID, owner_id: Owner) -> PageDocument:
        try:
            return service.read_page(owner_id, workspace_id, page_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.post("/link-targets/resolve")
    def resolve_links(workspace_id: UUID, owner_id: Owner, data: PageTargetRequest) -> list[PageTarget]:
        try:
            return service.resolve_links(owner_id, workspace_id, data.ids)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.get("/pages/{page_id}/backlinks")
    def list_backlinks(workspace_id: UUID, page_id: UUID, owner_id: Owner) -> BacklinkList:
        try:
            return service.list_backlinks(owner_id, workspace_id, page_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.get("/pages/{page_id}/revisions/{revision}/citations/{citation_id}")
    def resolve_document_citation(workspace_id: UUID, page_id: UUID,
                                  revision: Annotated[int, Path(ge=1)], citation_id: UUID,
                                  owner_id: Owner):
        from sqlalchemy.orm import Session as OrmSession
        from .document_citation_service import resolve_document_citation as resolve
        try:
            with OrmSession(service.engine) as db:
                # Share the existing Workspace lock boundary so source lifecycle
                # changes cannot pass between authorization and exact Revision read.
                service._require_workspace(db, owner_id, workspace_id, lock=True)
                return resolve(db, owner_id=owner_id, workspace_id=workspace_id,
                               page_id=page_id, revision=revision, citation_id=citation_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.delete("/pages/{page_id}/revisions/{revision}/citations/{citation_id}/sources/{source_id}",
                   status_code=204)
    def delete_document_citation_source(workspace_id: UUID, page_id: UUID,
                                        revision: Annotated[int, Path(ge=1)], citation_id: UUID,
                                        source_id: UUID, owner_id: Owner) -> Response:
        from sqlalchemy.orm import Session as OrmSession
        from .document_citation_service import delete_external_document_citation_source
        try:
            with OrmSession(service.engine) as db, db.begin():
                service._require_workspace(db, owner_id, workspace_id, lock=True)
                deleted = delete_external_document_citation_source(
                    db, owner_id=owner_id, workspace_id=workspace_id, page_id=page_id,
                    revision=revision, citation_id=citation_id, source_id=source_id,
                )
                if not deleted:
                    raise KnowledgeItemNotFound
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        return Response(status_code=204)

    @router.put("/pages/{page_id}")
    def save_page(workspace_id: UUID, page_id: UUID, owner_id: Owner, data: PageEdit) -> PageDocument:
        try:
            return service.save_page(owner_id, workspace_id, page_id, data)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except PageVersionConflict as error:
            raise HTTPException(status_code=409, detail="已有更新的正文版本。") from error
        except UnavailablePageTarget as error:
            raise HTTPException(status_code=404, detail="新增页面链接的目标已不可用。") from error
        except ValueError as error:
            from .document_citation_service import DocumentCitationUnavailable
            if isinstance(error, DocumentCitationUnavailable):
                raise HTTPException(status_code=422, detail="文档引用来源不完整或已不可用。") from None
            raise
        except MalformedPageLink as error:
            raise HTTPException(status_code=422, detail="页面链接的目标或标题格式无效。") from error

    @router.get("/pages/{page_id}/revisions")
    def list_revisions(workspace_id: UUID, page_id: UUID, owner_id: Owner) -> list[PageRevisionSummary]:
        try:
            return service.list_revisions(owner_id, workspace_id, page_id)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.get("/pages/{page_id}/revisions/{revision}")
    def read_revision(
        workspace_id: UUID, page_id: UUID, revision: Annotated[int, Path(ge=1)], owner_id: Owner,
    ) -> PageRevisionDocument:
        try:
            return service.read_revision(owner_id, workspace_id, page_id, revision)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error

    @router.post("/pages/{page_id}/revisions/{revision}/restore")
    def restore_page(
        workspace_id: UUID, page_id: UUID, revision: Annotated[int, Path(ge=1)], owner_id: Owner, data: PageRestore,
    ) -> PageDocument:
        try:
            return service.restore_page(owner_id, workspace_id, page_id, revision, data.version)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except PageVersionConflict as error:
            raise HTTPException(status_code=409, detail="当前正文版本已变化，请刷新后重试。") from error
        except MalformedPageLink as error:
            raise HTTPException(status_code=422, detail="此历史版本含有格式无效的页面链接。") from error
        except ValueError as error:
            from .document_citation_service import DocumentCitationUnavailable
            if isinstance(error, DocumentCitationUnavailable):
                raise HTTPException(status_code=422, detail="此历史版本的文档引用来源不完整。") from None
            raise

    return router
