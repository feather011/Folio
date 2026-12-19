"""Deterministic, Run-bound text operations over immutable BlockNote Revisions."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..knowledge import BlockPayload


class EditOperationRejected(ValueError):
    """A specific operation cannot be applied to the captured base document."""


def _path_key(path):
    return tuple((0, item) if isinstance(item, int) else (1, item) for item in path)


class TextAnchorSegment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    block_path: tuple[int | str, ...] = Field(min_length=1, max_length=64)
    block_id: str = Field(min_length=1, max_length=256)
    text_path: tuple[int | str, ...] = Field(min_length=3, max_length=16)
    start_cp: int = Field(ge=0)
    end_cp: int = Field(ge=0)
    expected_text: str = Field(max_length=20_000)
    expected_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def exact_range(self):
        if self.end_cp < self.start_cp or self.end_cp - self.start_cp != len(self.expected_text):
            raise ValueError("Anchor range must exactly match its code-point text length.")
        if sha256(self.expected_text.encode("utf-8")).hexdigest() != self.expected_hash:
            raise ValueError("Anchor hash must match the captured text.")
        return self


class TextAnchor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    kind: Literal["selection", "cursor"]
    segments: tuple[TextAnchorSegment, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def ordered_unique_segments(self):
        if self.kind == "cursor" and (len(self.segments) != 1 or self.segments[0].start_cp != self.segments[0].end_cp):
            raise ValueError("A cursor anchor must contain exactly one zero-width segment.")
        if self.kind == "selection" and any(item.start_cp == item.end_cp for item in self.segments):
            raise ValueError("A text selection must contain non-empty segments.")
        # A path, rather than Block ID alone, disambiguates duplicate legacy IDs.
        identities = [(item.block_path, item.text_path, item.start_cp, item.end_cp) for item in self.segments]
        if len(identities) != len(set(identities)):
            raise ValueError("Anchor segments must be unique.")
        if tuple(sorted(self.segments, key=lambda item: (
                _path_key(item.block_path), _path_key(item.text_path), item.start_cp,
        ))) != self.segments:
            raise ValueError("Anchor segments must follow document order.")
        return self


class ClientEditableAnchor(BaseModel):
    """Client anchor is versioned by the public Revision number, then bound to UUID server-side."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_number: int = Field(ge=1)
    kind: Literal["selection", "cursor"]
    segments: tuple[TextAnchorSegment, ...] = Field(min_length=1, max_length=64)

    def bind(self, revision_id: UUID) -> TextAnchor:
        return TextAnchor(page_id=self.page_id, revision_id=revision_id, kind=self.kind, segments=self.segments)


class EditOperation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    anchor: TextAnchor
    kind: Literal["replace_text", "insert_blocks"] = "replace_text"
    replacement_text: str | None = Field(default=None, max_length=20_000)
    replacement_blocks: tuple[dict[str, Any], ...] | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def operation_payload_matches_kind(self):
        if self.kind == "replace_text":
            if self.replacement_text is None or self.replacement_blocks is not None:
                raise ValueError("Text replacement requires only replacement_text.")
        elif (self.anchor.kind != "cursor" or len(self.anchor.segments) != 1
              or self.replacement_blocks is None or self.replacement_text is not None
              or not self.replacement_blocks):
            raise ValueError("Block insertion requires one cursor anchor and replacement_blocks.")
        return self


def _walk(value: Any, path: tuple[int | str, ...]) -> Any:
    for segment in path:
        if isinstance(segment, int):
            if not isinstance(value, (list, tuple)):
                raise EditOperationRejected("Anchor path does not resolve in the frozen Revision.")
        elif not isinstance(value, dict):
            raise EditOperationRejected("Anchor path does not resolve in the frozen Revision.")
        try:
            value = value[segment]
        except (IndexError, KeyError, TypeError):
            raise EditOperationRejected("Anchor path does not resolve in the frozen Revision.") from None
    return value


def _overlap(left: TextAnchorSegment, right: TextAnchorSegment) -> bool:
    if (left.block_path, left.text_path) != (right.block_path, right.text_path):
        return False
    # Two inserts at one cursor, or an insert inside replaced text, have no
    # stable application order. Reject them before constructing the candidate.
    if left.start_cp == left.end_cp:
        return right.start_cp <= left.start_cp < right.end_cp or (
            right.start_cp == right.end_cp == left.start_cp
        )
    if right.start_cp == right.end_cp:
        return left.start_cp <= right.start_cp < left.end_cp
    return max(left.start_cp, right.start_cp) < min(left.end_cp, right.end_cp)


_BLOCK_TYPES = {
    "paragraph", "heading", "quote", "bulletListItem", "numberedListItem", "checkListItem", "table",
    "image", "video", "audio", "file", "codeBlock", "folioCallout", "folioMermaid", "mathBlock",
}
_INLINE_TYPES = {"text", "link", "math", "folioCitation", "folioPageLink"}


def _validate_generated_inline(value: Any) -> None:
    if not isinstance(value, list):
        raise EditOperationRejected("Generated inline content must be a BlockNote content list.")
    for item in value:
        if not isinstance(item, dict) or item.get("type") not in _INLINE_TYPES:
            raise EditOperationRejected("Generated document contains an unsupported inline node.")
        kind = item["type"]
        if kind == "text":
            if not isinstance(item.get("text"), str) or not isinstance(item.get("styles", {}), dict):
                raise EditOperationRejected("Generated text node has an invalid shape.")
        elif kind == "link":
            if not isinstance(item.get("href"), str) or not item["href"].strip():
                raise EditOperationRejected("Generated link is missing its target.")
            _validate_generated_inline(item.get("content"))
        elif not isinstance(item.get("props"), dict):
            raise EditOperationRejected("Generated inline node props must be an object.")


def _validate_generated_table(content: Any) -> None:
    if not isinstance(content, dict) or content.get("type") != "tableContent" or not isinstance(content.get("rows"), list):
        # 只反馈结构元信息，绝不把候选正文原文放进重试提示。
        received_shape = {
            "content_type": type(content).__name__,
            "keys": sorted(content.keys())[:12] if isinstance(content, dict) else [],
            "rows_type": type(content.get("rows")).__name__ if isinstance(content, dict) else None,
        }
        raise EditOperationRejected(
            "A table Block content must be an object shaped as "
            "{type:'tableContent',rows:[{cells:[{type:'tableCell',props:{},content:[inline nodes]}]}]}. "
            f"Received structural shape: {received_shape}."
        )
    for row in content["rows"]:
        # BlockNote 的真实 TableContent 行只有 cells 字段，没有 tableRow type；
        # 兼容可选的旧导入标记，但不能把规范行结构误判成非法。
        if (not isinstance(row, dict) or row.get("type") not in (None, "tableRow")
                or not isinstance(row.get("cells"), list)):
            raise EditOperationRejected("Each BlockNote table row must contain a cells array.")
        for cell in row["cells"]:
            if not isinstance(cell, dict) or cell.get("type") != "tableCell":
                raise EditOperationRejected("Each table cell must have type 'tableCell' and inline content.")
            _validate_generated_inline(cell.get("content"))


def validate_generated_document(blocks: list[dict[str, Any]], *, max_bytes: int = 2_000_000) -> list[dict[str, Any]]:
    """Validate the candidate against Folio's V1 BlockNote node contract, without rewriting it."""
    if not isinstance(blocks, list) or not blocks or len(blocks) > 500:
        raise EditOperationRejected("Generated document must contain 1 to 500 Blocks.")
    try:
        parsed = [BlockPayload.model_validate(block) for block in blocks]
    except ValidationError as error:
        # 只向模型返回字段路径和错误类型，帮助修复 JSON 形状；不回显正文、输入值或敏感材料。
        issues = error.errors(include_input=False, include_context=False, include_url=False)
        details = "; ".join(
            f"{'.'.join(str(part) for part in issue.get('loc', ())) or 'document'}: {issue['type']}"
            for issue in issues[:4]
        )
        raise EditOperationRejected(
            "Generated document does not match the BlockNote block structure"
            + (f" ({details})." if details else ".")
        ) from None

    def validate_block(block: dict[str, Any]) -> None:
        if block.get("type") not in _BLOCK_TYPES or not isinstance(block.get("props"), dict):
            raise EditOperationRejected("Generated document contains an unsupported or malformed Block.")
        content = block.get("content")
        if content is not None:
            if block["type"] == "table":
                _validate_generated_table(content)
            elif not isinstance(content, list):
                raise EditOperationRejected("Generated Block content must use the BlockNote content shape.")
            elif block["type"] not in {"codeBlock", "folioMermaid", "mathBlock"}:
                _validate_generated_inline(content)
            else:
                if any(not isinstance(item, dict) or item.get("type") != "text"
                       or not isinstance(item.get("text"), str) for item in content):
                    raise EditOperationRejected("Generated plain-text Block has an invalid content shape.")
        children = block.get("children")
        if not isinstance(children, list):
            raise EditOperationRejected("Generated Block children must be an array.")
        for child in children:
            validate_block(child)

    normalized = [item.model_dump(mode="json", exclude_unset=True) for item in parsed]
    for block in normalized:
        validate_block(block)
    packed = json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(packed) > max_bytes:
        raise EditOperationRejected("Generated document exceeds the 2 MB limit.")
    return normalized


EditScope = Literal["selection", "cursor", "page_local", "whole", "create"]


def validate_anchor_segments(base_blocks: list[dict[str, Any]], anchor: TextAnchor) -> None:
    # 模型看到选区之前和候选构建时，均由同一份冻结正文验证，不信任客户端自报的文本和哈希。
    for segment in anchor.segments:
        if (any(type(step) is not int or step < 0 for step in segment.block_path[::2])
                or any(step != "children" for step in segment.block_path[1::2])
                or segment.text_path[0] != "content" or segment.text_path[-1] != "text"
                or any(step not in {"content", "rows", "cells"} and not (type(step) is int and step >= 0)
                       for step in segment.text_path[:-1])):
            raise EditOperationRejected("Anchor is not a document text path.")
        block = _walk(base_blocks, segment.block_path)
        if not isinstance(block, dict) or block.get("id") != segment.block_id:
            raise EditOperationRejected("Anchor Block identity does not match the frozen Revision.")
        text = _walk(block, segment.text_path)
        if not isinstance(text, str) or segment.end_cp > len(text):
            raise EditOperationRejected("Anchor range is outside the frozen Revision.")
        selected = text[segment.start_cp:segment.end_cp]
        if selected != segment.expected_text or sha256(selected.encode("utf-8")).hexdigest() != segment.expected_hash:
            raise EditOperationRejected("Anchor captured text no longer matches the frozen Revision.")
        leaf = _walk(block, segment.text_path[:-1])
        if not isinstance(leaf, dict) or leaf.get("type") != "text":
            raise EditOperationRejected("Only inline text can be selected.")


def apply_edit_operations(
    base_blocks: list[dict[str, Any]], *, page_id: UUID, revision_id: UUID,
    operations: tuple[EditOperation, ...], max_bytes: int = 2_000_000,
) -> list[dict[str, Any]]:
    """Validate every precondition against one base, then edit only a deep copy.

    Offsets are Python Unicode code points (not JavaScript UTF-16 units). The
    frontend must convert DOM offsets before submitting; this boundary rechecks
    both the exact selected text and its digest against the immutable Revision.
    """
    if not operations or len(operations) > 32:
        raise EditOperationRejected("An edit operation set must contain 1 to 32 operations.")

    flattened: list[tuple[TextAnchorSegment, str, tuple[dict[str, Any], ...] | None]] = []
    spans: list[TextAnchorSegment] = []
    for operation in operations:
        anchor = operation.anchor
        if anchor.page_id != page_id or anchor.revision_id != revision_id:
            raise EditOperationRejected("Edit anchor belongs to a different Page or Revision.")
        if operation.kind == "insert_blocks" and (anchor.kind != "cursor" or len(anchor.segments) != 1):
            raise EditOperationRejected("Block insertion requires a single cursor anchor.")
        inserted_blocks = None
        if operation.kind == "insert_blocks":
            inserted_blocks = tuple(validate_generated_document(list(operation.replacement_blocks or ())))
        validate_anchor_segments(base_blocks, anchor)
        for index, segment in enumerate(anchor.segments):
            spans.append(segment)
            flattened.append((segment, operation.replacement_text or "" if index == 0 else "", inserted_blocks))

    for index, left in enumerate(spans):
        if any(_overlap(left, right) for right in spans[index + 1:]):
            raise EditOperationRejected("Edit operations contain overlapping ranges.")

    result = deepcopy(base_blocks)
    # Apply from the end of the document backward so earlier code-point ranges
    # remain stable when a later segment changes length.
    flattened.sort(key=lambda pair: (
        _path_key(pair[0].block_path), _path_key(pair[0].text_path), pair[0].start_cp,
    ), reverse=True)
    for segment, replacement, inserted_blocks in flattened:
        run = _walk(_walk(result, segment.block_path), segment.text_path[:-1])
        key = segment.text_path[-1]
        original = run[key]
        run[key] = original[:segment.start_cp] + replacement + original[segment.end_cp:]

        if inserted_blocks is not None:
            original_block = _walk(result, segment.block_path)
            if original_block.get("children"):
                raise EditOperationRejected("Cannot split a Block with nested children at this cursor.")
            if (len(segment.text_path) != 3 or segment.text_path[0] != "content"
                    or segment.text_path[2] != "text"):
                raise EditOperationRejected("Block insertion is supported only at a top-level text cursor.")
            content_path = segment.text_path[:-2]
            inline_nodes = _walk(original_block, content_path)
            if not isinstance(inline_nodes, list):
                raise EditOperationRejected("Block insertion requires inline BlockNote content.")
            leaf_index = segment.text_path[-2]
            if not isinstance(leaf_index, int) or not (0 <= leaf_index < len(inline_nodes)):
                raise EditOperationRejected("Cursor does not resolve to a top-level inline node.")
            leaf = inline_nodes[leaf_index]
            if not isinstance(leaf, dict) or leaf.get("type") != "text":
                raise EditOperationRejected("Block insertion is supported only at a plain text cursor.")
            prefix, suffix = original[:segment.start_cp], original[segment.end_cp:]
            before = deepcopy(inline_nodes[:leaf_index])
            after = deepcopy(inline_nodes[leaf_index + 1:])
            if prefix:
                before.append({**deepcopy(leaf), "text": prefix})
            if suffix:
                after.insert(0, {**deepcopy(leaf), "text": suffix})
            original_block["content"] = before
            siblings = _walk(result, segment.block_path[:-1]) if len(segment.block_path) > 1 else result
            insert_at = segment.block_path[-1] + 1
            # 文本节点边界不一定是段落边界，链接、引用和其他样式节点也要保留。
            if before and after:
                tail = deepcopy(original_block)
                tail["content"] = after
                tail["id"] = f"folio-tail-{sha256(json.dumps([str(revision_id), segment.block_path, segment.text_path, segment.start_cp]).encode()).hexdigest()[:24]}"
                while any(isinstance(item, dict) and item.get("id") == tail["id"] for item in _flatten_blocks(result)):
                    tail["id"] += "x"
                siblings.insert(insert_at, tail)
            elif not before and after:
                original_block["content"] = after
                insert_at = segment.block_path[-1]
            siblings[insert_at:insert_at] = _assign_inserted_block_ids(
                list(inserted_blocks), result,
                seed=f"{page_id}:{revision_id}:{segment.block_path}:{segment.text_path}:{segment.start_cp}",
            )

    return validate_generated_document(result, max_bytes=max_bytes)


def _flatten_blocks(blocks: list[dict[str, Any]]):
    for block in blocks:
        if isinstance(block, dict):
            yield block
            children = block.get("children")
            if isinstance(children, list):
                yield from _flatten_blocks(children)


def _assign_inserted_block_ids(blocks: list[dict[str, Any]], base: list[dict[str, Any]], *, seed: str):
    """Give generated blocks deterministic identities that cannot collide with the base document."""
    reserved = {item.get("id") for item in _flatten_blocks(base) if isinstance(item.get("id"), str)}

    def assign(block: dict[str, Any], path: tuple[int, ...]) -> None:
        identity = json.dumps({key: value for key, value in block.items() if key != "id"},
                              ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = sha256(f"{seed}:{path}:{identity}".encode("utf-8")).hexdigest()[:24]
        generated = f"folio-edit-{digest}"
        while generated in reserved:
            digest = sha256(f"{digest}:collision".encode("utf-8")).hexdigest()[:24]
            generated = f"folio-edit-{digest}"
        block["id"] = generated
        reserved.add(generated)
        for index, child in enumerate(block.get("children", [])):
            assign(child, (*path, index))

    cloned = deepcopy(blocks)
    for index, block in enumerate(cloned):
        assign(block, (index,))
    return cloned
