from collections.abc import Iterable, Iterator
from heapq import nsmallest
import re
from typing import Any
from unicodedata import normalize
from uuid import UUID

from pydantic import BaseModel

from .page_links import PAGE_LINK_TYPE, MalformedPageLink, page_link_props


class PageSearchResult(BaseModel):
    page_id: UUID
    title: str
    excerpt: str
    path: list[str]


SearchRow = tuple[UUID, UUID | None, str, list[dict[str, Any]] | None]
SearchMatch = tuple[int, str, UUID, str, str]
RESULT_LIMIT = 50
EXCERPT_LENGTH = 120


def _visible_text(content: Any, page_titles: dict[UUID, str]) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_visible_text(item, page_titles) for item in content)
    if not isinstance(content, dict):
        return ""
    kind = content.get("type")
    if kind == PAGE_LINK_TYPE:
        try:
            page_id, title = page_link_props(content)
        except MalformedPageLink:
            return ""
        return page_titles.get(page_id, title)
    if kind == "text":
        value = content.get("text")
        return value if isinstance(value, str) else ""
    if kind == "folioCitation":
        props = content.get("props")
        label = props.get("displayLabel") if isinstance(props, dict) else None
        return label if isinstance(label, str) else ""
    if kind == "math":
        return _visible_text(content.get("content"), page_titles)
    if kind in ("link", "tableCell"):
        return _visible_text(content.get("content"), page_titles)
    if kind == "tableContent":
        rows = content.get("rows")
        if isinstance(rows, list):
            return " ".join(
                _visible_text(cell, page_titles)
                for row in rows if isinstance(row, dict) and isinstance(row.get("cells"), list)
                for cell in row["cells"]
            )
    return ""


def _block_text(blocks: list[dict[str, Any]], page_titles: dict[UUID, str]) -> Iterator[str]:
    for block in blocks:
        yield _visible_text(block.get("content"), page_titles)
        props = block.get("props")
        if isinstance(props, dict) and block.get("type") == "folioMermaid":
            label = props.get("label")
            if isinstance(label, str):
                yield label
        if isinstance(props, dict) and block.get("type") in ("image", "video", "audio", "file"):
            caption = props.get("caption")
            if isinstance(caption, str):
                yield caption
            if block.get("type") == "file" and isinstance(props.get("name"), str):
                yield props["name"]
        yield from _block_text(block.get("children", []), page_titles)


def _search_text(value: str) -> str:
    return " ".join(normalize("NFC", value).split())


def _excerpt(text: str, match: re.Match[str] | None) -> str:
    start = 0
    if match is not None:
        margin = min(32, max(0, EXCERPT_LENGTH - len(match[0])))
        start = max(0, match.start() - margin)
    end = start + EXCERPT_LENGTH
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def directory_path(page_id: UUID, nodes: dict[UUID, tuple[UUID | None, str]]) -> list[str]:
    parent_id = nodes[page_id][0]
    titles = []
    seen = {page_id}
    while parent_id is not None and parent_id in nodes and parent_id not in seen:
        seen.add(parent_id)
        parent_id, title = nodes[parent_id]
        titles.append(title)
    return list(reversed(titles))


def find_page_matches(
    rows: Iterable[SearchRow], keyword: str, page_titles: dict[UUID, str] | None = None,
) -> list[PageSearchResult]:
    pattern = re.compile(re.escape(_search_text(keyword)), re.IGNORECASE) if keyword else None
    nodes: dict[UUID, tuple[UUID | None, str]] = {}
    titles = page_titles if page_titles is not None else {}

    def matches() -> Iterator[SearchMatch]:
        for node_id, parent_id, title, blocks in rows:
            nodes[node_id] = (parent_id, title)
            if blocks is None:
                continue
            in_title = pattern.search(_search_text(title)) if pattern else None
            body = _search_text(" ".join(_block_text(blocks, titles)))
            in_body = pattern.search(body) if pattern else None
            if not pattern or in_title or in_body:
                yield (0 if not pattern or in_title else 1, title.casefold(), node_id, title, _excerpt(body or title, in_body))

    selected = nsmallest(RESULT_LIMIT, matches(), key=lambda item: item[:3])
    return [
        PageSearchResult(page_id=node_id, title=title, excerpt=excerpt, path=directory_path(node_id, nodes))
        for _, _, node_id, title, excerpt in selected
    ]
