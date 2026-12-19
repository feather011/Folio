from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Boolean, Index, String, Uuid, false, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge import Base


class WorkspaceRow(Base):
    __tablename__ = "workspaces"
    __table_args__ = (Index("uq_workspaces_owner_id", "owner_id", "id", unique=True),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(120))
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=false())


default_workspace = WorkspaceRow.is_default.is_(True)
Index(
    "uq_workspaces_default_owner", WorkspaceRow.owner_id, unique=True,
    sqlite_where=default_workspace, postgresql_where=default_workspace,
)


class Workspace(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    owner_id: UUID


def select_owned_workspace(owner_id: UUID, workspace_id: UUID):
    return select(WorkspaceRow).where(WorkspaceRow.owner_id == owner_id, WorkspaceRow.id == workspace_id)


class WorkspaceService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def ensure_default(self, owner_id: UUID) -> Workspace:
        owned_default = select(WorkspaceRow).where(WorkspaceRow.owner_id == owner_id, default_workspace)
        with Session(self.engine, expire_on_commit=False) as session:
            row = session.scalars(owned_default).one_or_none()
            if row is None:
                row = WorkspaceRow(owner_id=owner_id, name="个人工作空间", is_default=True)
                session.add(row)
                try:
                    session.commit()
                except IntegrityError:
                    # The unique index arbitrates concurrent first visits for the same owner.
                    session.rollback()
                    row = session.scalars(owned_default).one_or_none()
                    if row is None:
                        raise

            return Workspace.model_validate(row)

    def read_owned(self, owner_id: UUID, workspace_id: UUID) -> Workspace | None:
        with Session(self.engine) as session:
            row = session.scalars(select_owned_workspace(owner_id, workspace_id)).one_or_none()
            return Workspace.model_validate(row) if row is not None else None


def workspace_router(engine: Engine, local_auth: LocalWorkspaceAuth | None) -> APIRouter:
    service = WorkspaceService(engine)
    require_owner = workspace_owner_dependency(local_auth)
    Owner = Annotated[UUID, Depends(require_owner)]
    router = APIRouter(prefix="/api/workspaces")

    @router.post("/default")
    def ensure_default(owner_id: Owner) -> Workspace:
        return service.ensure_default(owner_id)

    @router.get("/{workspace_id}")
    def read_workspace(workspace_id: UUID, owner_id: Owner) -> Workspace:
        workspace = service.read_owned(owner_id, workspace_id)
        if workspace is None:
            raise HTTPException(status_code=404, detail="找不到工作空间。")
        return workspace

    return router
