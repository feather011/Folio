from collections import Counter
from collections.abc import Iterator
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKeyConstraint, Index, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

PAGE_LINK_TYPE = "folioPageLink"


class PageLinkRow(Base):
    __tablename__ = "page_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "source_page_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            ondelete="CASCADE", name="fk_page_links_source",
        ),
        Index("ix_page_links_by_target", "workspace_id", "target_page_id", "source_page_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    target_page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)


class PageTargetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[UUID] = Field(min_length=1, max_length=100)


class PageTarget(BaseModel):
    page_id: UUID
    status: Literal["active", "trash", "missing"]
    title: str | None = None


class Backlink(BaseModel):
    page_id: UUID
    title: str
    path: list[str]


class BacklinkList(BaseModel):
    source_count: int
    sources: list[Backlink]


class MalformedPageLink(Exception):
    pass


class UnavailablePageTarget(Exception):
    pass


def page_link_props(value: dict[str, Any]) -> tuple[UUID, str]:
    props = value.get("props")
    if not isinstance(props, dict):
        raise MalformedPageLink
    target_id, title = props.get("pageId"), props.get("titleSnapshot")
    if not isinstance(target_id, str) or not isinstance(title, str) or not 1 <= len(title) <= 120 or not title.strip():
        raise MalformedPageLink
    if any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in title):
        raise MalformedPageLink
    try:
        page_id = UUID(target_id)
    except ValueError as error:
        raise MalformedPageLink from error
    if str(page_id) != target_id:
        raise MalformedPageLink
    return page_id, title


def inline_links(content: Any) -> Iterator[dict[str, Any]]:
    if isinstance(content, list):
        for item in content:
            yield from inline_links(item)
    elif isinstance(content, dict):
        kind = content.get("type")
        if kind == PAGE_LINK_TYPE:
            yield content
        elif kind == "tableContent" and isinstance(content.get("rows"), list):
            for row in content["rows"]:
                if isinstance(row, dict) and isinstance(row.get("cells"), list):
                    yield from inline_links(row["cells"])
        elif kind == "tableCell":
            yield from inline_links(content.get("content"))


def page_link_counts(blocks: list[dict[str, Any]]) -> Counter[UUID]:
    counts: Counter[UUID] = Counter()
    pending = list(blocks)
    while pending:
        block = pending.pop()
        counts.update(page_link_props(link)[0] for link in inline_links(block.get("content")))
        pending.extend(block.get("children", []))
    return counts
