"""Deterministic BlockNote structure-aware chunking with verifiable source spans."""

from dataclasses import dataclass
from unicodedata import normalize

from .retrieval_store import Source, text_hash
from .retrieval_tokenizer import token_count

TARGET_MIN = 300
TARGET_MAX = 500
HARD_MAX = 700


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    body: str
    input_text: str
    input_hash: str
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class _Unit:
    occurrence: int
    block_path: tuple[int | str, ...]
    kind: str
    text: str
    heading_path: tuple[str, ...]
    sources: tuple[Source, ...]
    table_header: tuple[str, ...] = ()
    table_header_sources: tuple[Source, ...] = ()
    table_cells: tuple[str, ...] = ()
    table_cell_sources: tuple[Source, ...] = ()


def embedding_input(title: str, heading_path: tuple[str, ...], body: str) -> str:
    heading = normalize("NFC", " / ".join(heading_path))
    title = normalize("NFC", title)
    body = normalize("NFC", body)
    return f"Page: {title}\nSection: {heading}\n\n{body}" if heading else f"Page: {title}\n\n{body}"


def _slots(value, path=()):
    if isinstance(value, str):
        if value:
            yield path, value
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from _slots(item, (*path, index))
        return
    if not isinstance(value, dict):
        return
    kind = value.get("type")
    if kind == "text" and isinstance(value.get("text"), str):
        if value["text"]:
            yield (*path, "text"), value["text"]
    elif kind == "folioPageLink":
        snapshot = value.get("props", {}).get("titleSnapshot") if isinstance(value.get("props"), dict) else None
        if isinstance(snapshot, str) and snapshot:
            yield (*path, "props", "titleSnapshot"), snapshot
    elif kind == "folioCitation":
        label = value.get("props", {}).get("displayLabel") if isinstance(value.get("props"), dict) else None
        if isinstance(label, str) and label:
            yield (*path, "props", "displayLabel"), label
    elif kind == "tableContent":
        rows = value.get("rows")
        if isinstance(rows, list):
            for row_index, row in enumerate(rows):
                if isinstance(row, dict) and isinstance(row.get("cells"), list):
                    for cell_index, cell in enumerate(row["cells"]):
                        yield from _slots(cell, (*path, "rows", row_index, "cells", cell_index))
    elif kind == "tableCell":
        yield from _slots(value.get("content"), (*path, "content"))
    elif "content" in value:
        yield from _slots(value["content"], (*path, "content"))


def _units(blocks):
    heading_stack = []
    occurrence = 0

    def visit(items, parent_path=()):
        nonlocal occurrence, heading_stack
        for index, block in enumerate(items):
            if not isinstance(block, dict):
                continue
            path = (*parent_path, index)
            kind = block.get("type", "paragraph")
            content = block.get("content")
            if kind == "table" and isinstance(content, dict) and content.get("type") == "tableContent":
                raw_rows = content.get("rows")
                if isinstance(raw_rows, list) and raw_rows:
                    table_rows = []
                    source_span = 0
                    for row_index, row in enumerate(raw_rows):
                        cells, cell_sources = [], []
                        for cell_index, cell in enumerate(row.get("cells", []) if isinstance(row, dict) else []):
                            slots = list(_slots(cell, ("content", "rows", row_index, "cells", cell_index)))
                            cell_text = "".join(value for _, value in slots)
                            cells.append(cell_text)
                            sources = []
                            for text_path, raw in slots:
                                if raw.strip():
                                    sources.append(Source(occurrence, source_span, str(block.get("id", "")), path,
                                                          tuple(text_path), 0, len(raw), text_hash(raw)))
                                    source_span += 1
                            cell_sources.append(tuple(sources))
                        table_rows.append((tuple(cells), tuple(cell_sources)))
                    header_cells, header_cell_sources = table_rows[0]
                    header_sources = tuple(source for group in header_cell_sources for source in group)
                    data_rows = table_rows[1:] or table_rows
                    for row_cells, row_cell_sources in data_rows:
                        body_text = " | ".join(row_cells)
                        text = (" | ".join(header_cells) + "\n" + body_text) if len(table_rows) > 1 else body_text
                        row_sources = tuple(source for group in row_cell_sources for source in group)
                        sources = ((*header_sources, *row_sources) if len(table_rows) > 1 else row_sources)
                        yield _Unit(occurrence, path, kind, text, tuple(heading_stack), tuple(sources),
                                    tuple(header_cells) if len(table_rows) > 1 else (),
                                    tuple(header_sources) if len(table_rows) > 1 else (), row_cells, row_cell_sources)
                    occurrence += 1
                    yield from visit(block.get("children", []), path + ("children",))
                    continue
            raw_slots = list(_slots(content, ("content",)))
            props = block.get("props")
            if kind == "folioMermaid" and isinstance(props, dict) and isinstance(props.get("label"), str):
                label = props["label"]
                if label.strip():
                    raw_slots.insert(0, (("props", "label"), label))
            texts = [text for _, text in raw_slots]
            text = " | ".join(texts) if kind == "table" else "".join(texts)
            if kind == "heading" and text.strip():
                level = block.get("props", {}).get("level", 1)
                level = level if type(level) is int and 1 <= level <= 6 else 1
                heading_stack = heading_stack[:level - 1] + [text.strip()]
            elif text.strip():
                sources = tuple(
                    Source(occurrence, span, str(block.get("id", "")), path, tuple(text_path),
                           0, len(raw), text_hash(raw))
                    for span, (text_path, raw) in enumerate(raw_slots) if raw.strip()
                )
                yield _Unit(occurrence, path, kind, text, tuple(heading_stack), sources)
            occurrence += 1
            yield from visit(block.get("children", []), path + ("children",))

    yield from visit(blocks)


def _split_unit(unit: _Unit, title: str):
    """Split an oversized single source on exact tokenizer boundaries."""
    if token_count(embedding_input(title, unit.heading_path, unit.text)) <= HARD_MAX:
        return [unit]
    if unit.kind == "table" and unit.table_cells:
        # Split an oversized table row at cell boundaries, retaining the column
        # header and mapping every emitted data fragment to its exact source.
        if not unit.table_header:
            raise ValueError("retrieval_unsplittable_table_header")
        parts = []
        header = " | ".join(unit.table_header)
        for cell, cell_sources in zip(unit.table_cells, unit.table_cell_sources, strict=True):
            if token_count(embedding_input(title, unit.heading_path, header + "\n" + cell)) <= HARD_MAX:
                parts.append(_Unit(unit.occurrence, unit.block_path, "table", header + "\n" + cell,
                                   unit.heading_path, (*unit.table_header_sources, *cell_sources)))
                continue
            if len(cell_sources) != 1:
                raise ValueError("retrieval_unsplittable_table_cell")
            source = cell_sources[0]
            offset = 0
            while offset < len(cell):
                low, high, best = 1, len(cell) - offset, 0
                while low <= high:
                    mid = (low + high) // 2
                    fragment = cell[offset:offset + mid]
                    candidate = header + "\n" + fragment
                    if token_count(embedding_input(title, unit.heading_path, candidate)) <= HARD_MAX:
                        best, low = mid, mid + 1
                    else:
                        high = mid - 1
                if best == 0:
                    raise ValueError("retrieval_unsplittable_table_cell")
                end = offset + best
                fragment_source = Source(source.occurrence_ordinal, source.span_ordinal, source.block_id,
                    source.block_path, source.text_path, source.start_cp + offset, source.start_cp + end,
                    text_hash(cell[offset:end]))
                parts.append(_Unit(unit.occurrence, unit.block_path, "table",
                    header + "\n" + cell[offset:end], unit.heading_path,
                    (*unit.table_header_sources, fragment_source)))
                offset = end
        return parts
    if unit.kind == "table":
        raise ValueError("retrieval_unsplittable_table_row")
    if len(unit.sources) != 1:
        raise ValueError("retrieval_unsplittable_block")
    source = unit.sources[0]
    original = unit.text
    chunks, offset = [], 0
    while offset < len(original):
        low, high, best = 1, len(original) - offset, 0
        while low <= high:
            mid = (low + high) // 2
            fragment = original[offset:offset + mid]
            if token_count(embedding_input(title, unit.heading_path, fragment)) <= HARD_MAX:
                best, low = mid, mid + 1
            else:
                high = mid - 1
        if best == 0:
            raise ValueError("retrieval_unsplittable_block")
        end = offset + best
        raw_source = Source(source.occurrence_ordinal, len(chunks), source.block_id, source.block_path,
                            source.text_path, offset, end, text_hash(original[offset:end]))
        chunks.append(_Unit(unit.occurrence, unit.block_path, unit.kind, original[offset:end],
                            unit.heading_path, (raw_source,)))
        offset = end
    return chunks


def chunk_page(title: str, blocks: list[dict]) -> tuple[ChunkDraft, ...]:
    units = [part for unit in _units(blocks) for part in _split_unit(unit, title)]
    pending: list[_Unit] = []
    result = []

    def flush():
        if not pending:
            return
        headings = pending[-1].heading_path
        body = "\n\n".join(unit.text for unit in pending)
        input_text = embedding_input(title, headings, body)
        # 同一表格的多行可能在一个 Chunk 中复用同一表头；只合并完全相同的
        # 来源范围，保留每个不同单元格及其精确坐标。不同来源键冲突仍交由校验拒绝。
        sources = tuple(dict.fromkeys(source for unit in pending for source in unit.sources))
        result.append(ChunkDraft(len(result), body, input_text, text_hash(input_text), sources))
        pending.clear()

    for unit in units:
        if pending and (unit.heading_path != pending[-1].heading_path
                        or token_count(embedding_input(title, unit.heading_path,
                                                       "\n\n".join(row.text for row in pending) + "\n\n" + unit.text)) > TARGET_MAX):
            flush()
        pending.append(unit)
        if token_count(embedding_input(title, unit.heading_path, "\n\n".join(row.text for row in pending))) > HARD_MAX:
            last = pending.pop()
            flush()
            pending.append(last)
    flush()
    return tuple(result)
