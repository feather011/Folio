import os
from pathlib import Path

import pytest

from folio.retrieval_chunker import HARD_MAX, _slots, _units, chunk_page
from folio.retrieval_tokenizer import token_count


@pytest.fixture
def pinned_tokenizer(monkeypatch):
    path = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON")
    if not path or not Path(path).is_file():
        pytest.skip("Qwen tokenizer fixture not configured")
    monkeypatch.setenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", path)


def test_chunking_is_deterministic_and_maps_raw_unicode_source(pinned_tokenizer):
    raw = "e\u0301 with emoji 😀 and Folio retrieval"
    blocks = [
        {"id": "h", "type": "heading", "props": {"level": 1},
         "content": [{"type": "text", "text": "Search"}], "children": []},
        {"id": "p", "type": "paragraph", "props": {},
         "content": [{"type": "text", "text": raw}], "children": []},
    ]
    first = chunk_page("Title", blocks)
    second = chunk_page("Title", blocks)
    assert first == second
    assert len(first) == 1
    source = first[0].sources[0]
    assert source.block_path == (1,)
    assert source.text_path == ("content", 0, "text")
    assert blocks[1]["content"][0]["text"][source.start_cp:source.end_cp] == raw
    assert token_count(first[0].input_text) <= HARD_MAX


def test_rich_content_extraction_indexes_source_and_visible_labels_only():
    blocks = [
        {"type": "paragraph", "content": [
            {"type": "math", "content": "x^2"},
            {"type": "folioCitation", "props": {"displayLabel": "[source 2]"}},
        ]},
        {"type": "folioMermaid", "props": {"label": "Flow"},
         "content": [{"type": "text", "text": "graph TD", "styles": {}}]},
    ]
    units = list(_units(blocks))
    assert units[0].text == "x^2[source 2]"
    assert [source.text_path for source in units[0].sources] == [
        ("content", 0, "content"), ("content", 1, "props", "displayLabel"),
    ]
    assert units[1].text == "Flowgraph TD"
    assert [source.text_path for source in units[1].sources] == [
        ("props", "label"), ("content", 0, "text"),
    ]


def test_empty_body_and_heading_only_create_no_body_chunk(pinned_tokenizer):
    assert chunk_page("Empty", []) == ()
    blocks = [{"id": "h", "type": "heading", "props": {"level": 1},
               "content": [{"type": "text", "text": "Only a heading"}], "children": []}]
    assert chunk_page("Heading", blocks) == ()


def test_adjacent_blocks_pack_to_target_without_crossing_heading_boundaries(pinned_tokenizer):
    blocks = []
    for heading, text in (("Alpha", "alpha evidence " * 170), ("Beta", "beta evidence " * 170)):
        blocks.extend([
            {"id": f"h-{heading}", "type": "heading", "props": {"level": 1},
             "content": [{"type": "text", "text": heading}], "children": []},
            {"id": f"p-{heading}", "type": "paragraph", "props": {},
             "content": [{"type": "text", "text": text}], "children": []},
        ])
    chunks = chunk_page("Target packing", blocks)
    assert len(chunks) == 2
    assert all(300 <= token_count(chunk.input_text) <= 500 for chunk in chunks)
    assert "Alpha" in chunks[0].input_text and "Beta" not in chunks[0].input_text
    assert "Beta" in chunks[1].input_text and "Alpha" not in chunks[1].input_text


def test_long_paragraph_splits_on_tokenizer_boundaries(pinned_tokenizer):
    text = "semantic evidence " * 900
    blocks = [{"id": "p", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": text}], "children": []}]
    chunks = chunk_page("Long", blocks)
    assert len(chunks) > 1
    assert all(token_count(chunk.input_text) <= HARD_MAX for chunk in chunks)
    assert "".join(chunk.body for chunk in chunks) == text
    assert all(text[chunk.sources[0].start_cp:chunk.sources[0].end_cp] == chunk.body for chunk in chunks)


def test_oversized_table_splits_by_cell_and_repeats_header_with_verified_sources(pinned_tokenizer):
    long_cell = "alpha evidence " * 1100
    block = {
        "id": "table", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [
            {"cells": [[{"type": "text", "text": "Topic"}], [{"type": "text", "text": "Evidence"}]]},
            {"cells": [[{"type": "text", "text": "RAGFlow"}], [{"type": "text", "text": long_cell}]]},
        ]},
    }
    chunks = chunk_page("Table", [block])
    assert len(chunks) > 1
    assert all(token_count(chunk.input_text) <= HARD_MAX for chunk in chunks)
    assert all("Topic | Evidence" in chunk.body for chunk in chunks)
    text_path = ("content", "rows", 1, "cells", 1, 0, "text")
    data_sources = [source for chunk in chunks for source in chunk.sources if source.text_path == text_path]
    fragments = [long_cell[source.start_cp:source.end_cp] for source in data_sources]
    assert "".join(fragments) == long_cell
    for chunk in chunks:
        keys = [(source.occurrence_ordinal, source.span_ordinal) for source in chunk.sources]
        assert len(keys) == len(set(keys))
        header_sources = [source for source in chunk.sources
                          if source.text_path[:3] == ("content", "rows", 0)]
        assert len(header_sources) == 2
        assert [block[source.start_cp:source.end_cp]
                for source, block in ((source, "Topic" if source.text_path[4] == 0 else "Evidence")
                                      for source in header_sources)] == ["Topic", "Evidence"]


def test_multiline_table_keeps_all_cell_sources_once_per_chunk(pinned_tokenizer):
    block = {
        "id": "schedule", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [
            {"cells": [[{"type": "text", "text": "方案"}], [{"type": "text", "text": "时间"}]]},
            {"cells": [[{"type": "text", "text": "甲"}], [{"type": "text", "text": "上午"}]]},
            {"cells": [[{"type": "text", "text": "乙"}], [{"type": "text", "text": "下午"}]]},
        ]},
    }
    chunk, = chunk_page("计划", [block])
    assert "方案 | 时间" in chunk.body
    assert "甲 | 上午" in chunk.body and "乙 | 下午" in chunk.body
    keys = [(source.occurrence_ordinal, source.span_ordinal) for source in chunk.sources]
    assert len(keys) == len(set(keys))
    fragments = {block['content']['rows'][s.text_path[2]]['cells'][s.text_path[4]][0]['text'][s.start_cp:s.end_cp]
                 for s in chunk.sources}
    assert fragments == {"方案", "时间", "甲", "上午", "乙", "下午"}


def test_nested_list_blocks_keep_occurrence_order_and_source_identity(pinned_tokenizer):
    blocks = [{
        "id": "outer", "type": "bulletListItem", "props": {},
        "content": [{"type": "text", "text": "Parent point"}],
        "children": [{"id": "inner", "type": "bulletListItem", "props": {},
                      "content": [{"type": "text", "text": "Nested point"}], "children": []}],
    }]
    chunk = chunk_page("List", blocks)[0]
    assert [source.block_id for source in chunk.sources] == ["outer", "inner"]
    assert [source.block_path for source in chunk.sources] == [(0,), (0, "children", 0)]


def test_repeated_block_ids_and_duplicate_body_keep_distinct_occurrences(pinned_tokenizer):
    repeated = "duplicate evidence"
    blocks = [{"id": "same", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": repeated}], "children": []} for _ in range(2)]
    chunk = chunk_page("Duplicates", blocks)[0]
    assert len(chunk.sources) == 2
    assert [source.block_id for source in chunk.sources] == ["same", "same"]
    assert [source.block_path for source in chunk.sources] == [(0,), (1,)]
    assert [source.occurrence_ordinal for source in chunk.sources] == [0, 1]


def test_long_code_block_is_split_without_losing_source_ranges(pinned_tokenizer):
    code = "def process_item(value): return value + 1\n" * 700
    blocks = [{"id": "code", "type": "codeBlock", "props": {"language": "python"},
               "content": [{"type": "text", "text": code}], "children": []}]
    chunks = chunk_page("Code", blocks)
    assert len(chunks) > 1
    assert all(token_count(chunk.input_text) <= HARD_MAX for chunk in chunks)
    spans = [source for chunk in chunks for source in chunk.sources]
    assert "".join(code[source.start_cp:source.end_cp] for source in spans) == code
