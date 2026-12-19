from unicodedata import category, normalize
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base


class WorkspaceTagRow(Base):
    __tablename__ = "workspace_tags"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_workspace_tags_workspace_id_id"),
        UniqueConstraint("workspace_id", "name_key", name="uq_workspace_tags_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(64))
    name_key: Mapped[str] = mapped_column(String(192))


class PageTagRow(Base):
    __tablename__ = "page_tags"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "page_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            ondelete="CASCADE", name="fk_page_tags_page",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "tag_id"], ["workspace_tags.workspace_id", "workspace_tags.id"],
            ondelete="CASCADE", name="fk_page_tags_tag",
        ),
        Index("ix_page_tags_by_tag", "workspace_id", "tag_id", "page_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)


class TagName(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name: str) -> str:
        name = " ".join(normalize("NFC", name).split())
        if not 1 <= len(name) <= 64 or any(category(char) in {"Cc", "Cs"} for char in name):
            raise ValueError("标签名称需要 1 至 64 个有效字符。")
        return name

    @property
    def key(self) -> str:
        return normalize("NFC", self.name.casefold())


class WorkspaceTag(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class TagNameConflict(Exception):
    pass
