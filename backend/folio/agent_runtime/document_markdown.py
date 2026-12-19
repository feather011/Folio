"""Bounded Markdown-to-BlockNote conversion for model-generated documents.

The model speaks a small, familiar Markdown dialect. Folio owns node identity,
Citation identity, and the final schema check; this module never renders HTML.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid5

import mistune

from .editing_operations import EditOperationRejected, validate_generated_document


class GeneratedMarkdownRejected(ValueError):
    """Generated Markdown is outside the explicitly supported safe subset."""


_CITATION_MARKER = re.compile(r"\[\[cite:([A-Za-z0-9_-]{1,64})\]\]")
_CITATION_PREFIX = "[[cite"
_LANGUAGE = re.compile(r"^[A-Za-z0-9_+.#-]{1,40}$")
_MAX_MARKDOWN_BYTES = 2_000_000
_MAX_AST_NODES = 4_000
_MAX_DEPTH = 32
_MAX_TABLE_CELLS = 400
_MAX_MERMAID_CHARS = 12_000
_MAX_MERMAID_LINES = 250
_MAX_MERMAID_EDGES = 250
_DEFAULT_NAMESPACE = UUID("ab2087cf-4dfe-4e2f-90b3-b874ff820ce7")
_MARKDOWN = mistune.create_markdown(
    renderer="ast", plugins=["table", "task_lists", "math", "strikethrough"],
)


def citation_marker_labels(markdown: str, *, max_bytes: int = _MAX_MARKDOWN_BYTES,
                           unique: bool = True) -> tuple[str, ...]:
    """Read visible Citation marker labels, excluding inline/fenced code content."""
    if not isinstance(markdown, str) or len(markdown.encode("utf-8")) > max_bytes:
        raise GeneratedMarkdownRejected("Generated Markdown exceeds the size limit.")
    try:
        ast = _MARKDOWN(markdown)
    except Exception:
        raise GeneratedMarkdownRejected("Markdown could not be parsed safely.") from None
    labels: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, dict):
            if value.get("type") == "text":
                raw = str(value.get("raw", ""))
                cursor = 0
                for match in _CITATION_MARKER.finditer(raw):
                    if raw.find(_CITATION_PREFIX, cursor, match.start()) >= 0:
                        raise GeneratedMarkdownRejected("Malformed Citation marker.")
                    label = match.group(1)
                    if not unique or label not in labels:
                        labels.append(label)
                    cursor = match.end()
                if raw.find(_CITATION_PREFIX, cursor) >= 0:
                    raise GeneratedMarkdownRejected("Malformed Citation marker.")
            walk(value.get("children", []))

    walk(ast)
    return tuple(labels)


@dataclass
class _Conversion:
    citation_ids: Mapping[str, UUID]
    identity_namespace: UUID
    used_markers: list[str]
    nodes_seen: int = 0

    def count_node(self) -> int:
        self.nodes_seen += 1
        if self.nodes_seen > _MAX_AST_NODES:
            raise GeneratedMarkdownRejected("Markdown contains too many nodes.")
        return self.nodes_seen

    def block(self, kind: str, *, props=None, content=None, children=None) -> dict[str, Any]:
        node_number = self.count_node()
        return {
            "id": str(uuid5(self.identity_namespace, f"block:{node_number}")),
            "type": kind, "props": props or {},
            **({"content": content} if content is not None else {}),
            "children": children or [],
        }

    def inline(self, tokens: list[dict], depth: int = 0) -> list[dict[str, Any]]:
        if depth > _MAX_DEPTH:
            raise GeneratedMarkdownRejected("Markdown nesting exceeds the supported depth.")
        output: list[dict[str, Any]] = []
        for token in tokens:
            self.count_node()
            kind = token.get("type")
            raw = token.get("raw", "")
            if kind == "text":
                output.extend(self._text(str(raw)))
            elif kind in {"strong", "emphasis", "strikethrough"}:
                style = {"strong": "bold", "emphasis": "italic", "strikethrough": "strike"}[kind]
                for item in self.inline(token.get("children", []), depth + 1):
                    # BlockNote treats inline code as a distinct mark that cannot
                    # be combined with emphasis marks. Markdown allows **`code`**,
                    # so preserve the code span while dropping only the outer
                    # style on that span instead of emitting an invalid document.
                    if item["type"] == "text" and not item.get("styles", {}).get("code"):
                        item["styles"][style] = True
                    output.append(item)
            elif kind == "codespan":
                output.append({"type": "text", "text": str(raw), "styles": {"code": True}})
            elif kind == "link":
                href = token.get("attrs", {}).get("url")
                if not _safe_link(href):
                    raise GeneratedMarkdownRejected("Markdown contains an unsafe link target.")
                output.append({"type": "link", "href": href,
                               "content": self.inline(token.get("children", []), depth + 1)})
            elif kind == "inline_math":
                output.append({"type": "math", "props": {}, "content": str(raw)})
            elif kind in {"softbreak", "linebreak"}:
                output.append({"type": "text", "text": "\n" if kind == "linebreak" else " ", "styles": {}})
            elif kind in {"image", "inline_html", "block_html"}:
                raise GeneratedMarkdownRejected("Images and raw HTML are not accepted in generated Markdown.")
            else:
                raise GeneratedMarkdownRejected(f"Unsupported Markdown inline node: {kind or 'unknown'}.")
        return output

    def _text(self, value: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        cursor = 0
        for match in _CITATION_MARKER.finditer(value):
            prefix = value.find(_CITATION_PREFIX, cursor, match.start())
            if prefix >= 0:
                raise GeneratedMarkdownRejected("Malformed Citation marker.")
            if match.start() > cursor:
                result.append({"type": "text", "text": value[cursor:match.start()], "styles": {}})
            label = match.group(1)
            citation_id = self.citation_ids.get(label)
            if citation_id is None:
                raise GeneratedMarkdownRejected("Markdown contains a Citation marker absent from its manifest.")
            if label not in self.used_markers:
                self.used_markers.append(label)
            result.append({"type": "folioCitation", "props": {
                "documentCitationId": str(citation_id),
                "displayLabel": str(self.used_markers.index(label) + 1),
            }})
            cursor = match.end()
        if value.find(_CITATION_PREFIX, cursor) >= 0:
            raise GeneratedMarkdownRejected("Malformed Citation marker.")
        if cursor < len(value):
            result.append({"type": "text", "text": value[cursor:], "styles": {}})
        return result

    def blocks(self, tokens: list[dict], depth: int = 0) -> list[dict[str, Any]]:
        if depth > _MAX_DEPTH:
            raise GeneratedMarkdownRejected("Markdown nesting exceeds the supported depth.")
        output: list[dict[str, Any]] = []
        for token in tokens:
            kind = token.get("type")
            children = token.get("children", [])
            if kind in {"blank_line", "block_text"}:
                if kind == "block_text":
                    output.append(self.block("paragraph", content=self.inline(children, depth + 1)))
                continue
            if kind in {"paragraph"}:
                output.append(self.block("paragraph", content=self.inline(children, depth + 1)))
            elif kind == "heading":
                level = int(token.get("attrs", {}).get("level", 1))
                output.append(self.block("heading", props={"level": min(max(level, 1), 3)},
                                         content=self.inline(children, depth + 1)))
            elif kind == "block_quote":
                quote_content: list[dict[str, Any]] = []
                for child in children:
                    if child.get("type") in {"paragraph", "block_text"}:
                        quote_content.extend(self.inline(child.get("children", []), depth + 1))
                    elif child.get("type") == "block_quote":
                        raise GeneratedMarkdownRejected("Nested block quotes are not supported.")
                    else:
                        raise GeneratedMarkdownRejected("Block quotes may contain text paragraphs only.")
                output.append(self.block("quote", content=quote_content))
            elif kind == "list":
                output.extend(self._list(token, depth + 1))
            elif kind == "table":
                output.append(self._table(token, depth + 1))
            elif kind == "block_code":
                info_parts = str(token.get("attrs", {}).get("info") or "").strip().split(maxsplit=1)
                # 未标注语言是合法 Markdown，按已有 text 代码块契约保存。
                info = info_parts[0] if info_parts else ""
                code = str(token.get("raw", "")).removesuffix("\n")
                if info.lower() == "mermaid":
                    _validate_mermaid(code)
                    output.append(self.block("folioMermaid", props={"label": ""}, content=[self._plain(code)]))
                elif info.lower() in {"math", "folio-math", "latex"}:
                    output.append(self.block("mathBlock", content=[self._plain(code)]))
                else:
                    if info and not _LANGUAGE.fullmatch(info):
                        raise GeneratedMarkdownRejected("Code language tag is invalid.")
                    output.append(self.block("codeBlock", props={"language": info or "text"},
                                             content=[self._plain(code)]))
            elif kind == "block_math":
                output.append(self.block("mathBlock", content=[self._plain(str(token.get("raw", "")))]))
            elif kind == "thematic_break":
                output.append(self.block("paragraph", content=[{"type": "text", "text": "---", "styles": {}}]))
            elif kind in {"block_html", "inline_html"}:
                raise GeneratedMarkdownRejected("Raw HTML is not accepted in generated Markdown.")
            else:
                raise GeneratedMarkdownRejected(f"Unsupported Markdown block node: {kind or 'unknown'}.")
        return output

    def _list(self, token: dict, depth: int) -> list[dict[str, Any]]:
        if depth > _MAX_DEPTH:
            raise GeneratedMarkdownRejected("List nesting exceeds the supported depth.")
        ordered = bool(token.get("attrs", {}).get("ordered", False))
        result = []
        for item in token.get("children", []):
            item_type = item.get("type")
            if item_type not in {"list_item", "task_list_item"}:
                raise GeneratedMarkdownRejected("Malformed Markdown list item.")
            block_type = ("checkListItem" if item_type == "task_list_item" else
                          "numberedListItem" if ordered else "bulletListItem")
            props = {"checked": bool(item.get("attrs", {}).get("checked", False))} if block_type == "checkListItem" else {}
            content: list[dict[str, Any]] = []
            nested: list[dict[str, Any]] = []
            for child in item.get("children", []):
                if child.get("type") in {"block_text", "paragraph"}:
                    content.extend(self.inline(child.get("children", []), depth + 1))
                elif child.get("type") == "list":
                    nested.extend(self._list(child, depth + 1))
                else:
                    raise GeneratedMarkdownRejected("List items may contain text and nested lists only.")
            if not content:
                content = [{"type": "text", "text": "", "styles": {}}]
            result.append(self.block(block_type, props=props, content=content, children=nested))
        return result

    def _table(self, token: dict, depth: int) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        source_rows = []
        for group in token.get("children", []):
            if group.get("type") == "table_head":
                source_rows.append(group)
            elif group.get("type") == "table_body":
                source_rows.extend(group.get("children", []))
            else:
                raise GeneratedMarkdownRejected("Malformed Markdown table.")
        cell_count = 0
        for row in source_rows:
            cells = []
            for cell in row.get("children", []):
                cell_count += 1
                if cell_count > _MAX_TABLE_CELLS:
                    raise GeneratedMarkdownRejected("Markdown table exceeds the supported cell limit.")
                cells.append({"type": "tableCell", "props": {},
                              "content": self.inline(cell.get("children", []), depth + 1)})
            rows.append({"cells": cells})
        if not rows or not rows[0].get("cells"):
            raise GeneratedMarkdownRejected("Markdown table must contain at least one cell.")
        width = len(rows[0]["cells"])
        if any(len(row["cells"]) != width for row in rows):
            raise GeneratedMarkdownRejected("Markdown table rows must have the same number of cells.")
        return self.block("table", content={"type": "tableContent", "headerRows": 1, "rows": rows})

    @staticmethod
    def _plain(value: str) -> dict[str, Any]:
        return {"type": "text", "text": value, "styles": {}}


def _safe_link(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip() or any(ord(char) < 32 for char in value):
        return False
    parsed = urlsplit(value.strip())
    if parsed.scheme.lower() in {"http", "https", "mailto"}:
        return bool(parsed.netloc) if parsed.scheme.lower() in {"http", "https"} else bool(parsed.path)
    return not parsed.scheme and not value.strip().startswith("//")


def _validate_mermaid(source: str) -> None:
    """Mirror the frontend's inert Mermaid limits before generated content is staged."""
    if len(source) > _MAX_MERMAID_CHARS or len(source.splitlines()) > _MAX_MERMAID_LINES:
        raise GeneratedMarkdownRejected("Mermaid source exceeds the safe rendering limits.")
    if len(re.findall(r"-->|---|==>|~~~|-.->", source)) > _MAX_MERMAID_EDGES:
        raise GeneratedMarkdownRejected("Mermaid source exceeds the safe relationship limit.")
    if re.search(r"%%\s*\{|^\s*click\s+\S+", source, re.IGNORECASE | re.MULTILINE):
        raise GeneratedMarkdownRejected("Mermaid configuration directives and click callbacks are not supported.")


def convert_markdown_to_blocks(
    markdown: str,
    *,
    citation_ids: Mapping[str, UUID],
    identity_namespace: UUID = _DEFAULT_NAMESPACE,
    max_bytes: int = _MAX_MARKDOWN_BYTES,
) -> list[dict[str, Any]]:
    """Convert the supported Markdown subset to canonical, validated Folio blocks.

    Citation IDs are supplied by the trusted caller only after it verifies the
    manifest against SourceLedger. Markers in code are intentionally ordinary code.
    """
    if not isinstance(markdown, str) or not markdown.strip():
        raise GeneratedMarkdownRejected("Generated Markdown is empty.")
    if len(markdown.encode("utf-8")) > max_bytes:
        raise GeneratedMarkdownRejected("Generated Markdown exceeds the size limit.")
    try:
        ast = _MARKDOWN(markdown)
    except Exception:
        # Parser errors may contain raw model text; return a fixed safe failure.
        raise GeneratedMarkdownRejected("Markdown could not be parsed safely.") from None
    conversion = _Conversion(citation_ids=citation_ids, identity_namespace=identity_namespace,
                             used_markers=[])
    blocks = conversion.blocks(ast)
    if set(conversion.used_markers) != set(citation_ids):
        raise GeneratedMarkdownRejected("Citation manifest contains an unused marker.")
    if not blocks:
        raise GeneratedMarkdownRejected("Generated Markdown did not contain a supported document block.")
    try:
        return validate_generated_document(blocks, max_bytes=max_bytes)
    except EditOperationRejected as error:
        raise GeneratedMarkdownRejected(str(error)) from None
