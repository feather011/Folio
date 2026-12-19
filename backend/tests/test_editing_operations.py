from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

import pytest

from folio.agent_runtime.editing_operations import (
    EditOperation,
    EditOperationRejected,
    TextAnchor,
    TextAnchorSegment,
    apply_edit_operations,
    validate_generated_document,
)


def _segment(blocks, path, text_path, start, end):
    value = blocks
    for part in path + text_path:
        value = value[part]
    selected = value[start:end]
    return TextAnchorSegment(
        block_path=path,
        block_id=blocks[path[0]]["id"],
        text_path=text_path,
        start_cp=start,
        end_cp=end,
        expected_text=selected,
        expected_hash=sha256(selected.encode()).hexdigest(),
    )


def test_replaces_cross_block_unicode_selection_and_preserves_other_runs():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [
        {"id": "same", "type": "paragraph", "props": {}, "content": [
            {"type": "text", "text": "前🙂选", "styles": {"bold": True}},
        ], "children": []},
        {"id": "same", "type": "paragraph", "props": {}, "content": [
            {"type": "text", "text": "中́后", "styles": {"italic": True}},
        ], "children": []},
        {"id": "tail", "type": "paragraph", "props": {}, "content": [
            {"type": "text", "text": "不动", "styles": {}},
        ], "children": []},
    ]
    original = deepcopy(blocks)
    anchor = TextAnchor(
        page_id=page_id, revision_id=revision_id, kind="selection",
        segments=(
            _segment(blocks, (0,), ("content", 0, "text"), 2, 3),
            _segment(blocks, (1,), ("content", 0, "text"), 0, 2),
        ),
    )
    result = apply_edit_operations(
        blocks, page_id=page_id, revision_id=revision_id,
        operations=(EditOperation(anchor=anchor, replacement_text="新🙂"),),
    )

    assert blocks == original
    assert result[0]["content"][0] == {"type": "text", "text": "前🙂新🙂", "styles": {"bold": True}}
    assert result[1]["content"][0] == {"type": "text", "text": "后", "styles": {"italic": True}}
    assert result[2] == original[2]


def test_duplicate_block_ids_are_disambiguated_by_path_and_stale_text_is_rejected():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [
        {"id": "dup", "type": "paragraph", "props": {}, "content": [{"type": "text", "text": "one", "styles": {}}], "children": []},
        {"id": "dup", "type": "paragraph", "props": {}, "content": [{"type": "text", "text": "two", "styles": {}}], "children": []},
    ]
    selected = _segment(blocks, (1,), ("content", 0, "text"), 0, 3)
    anchor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(selected,))
    result = apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                                   operations=(EditOperation(anchor=anchor, replacement_text="TWO"),))
    assert result[0]["content"][0]["text"] == "one"
    assert result[1]["content"][0]["text"] == "TWO"

    stale = anchor.model_copy(update={"segments": (selected.model_copy(update={"expected_text": "bad"}),)})
    with pytest.raises(ValueError, match="captured text"):
        apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                              operations=(EditOperation(anchor=stale, replacement_text="TWO"),))


def test_rejects_cross_page_or_revision_and_overlapping_operations():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{"id": "p", "type": "paragraph", "content": [{"type": "text", "text": "abcdef", "styles": {}}], "children": []}]
    one = _segment(blocks, (0,), ("content", 0, "text"), 0, 3)
    two = _segment(blocks, (0,), ("content", 0, "text"), 2, 5)
    a = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(one,))
    b = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(two,))
    with pytest.raises(ValueError, match="different Page or Revision"):
        apply_edit_operations(blocks, page_id=uuid4(), revision_id=revision_id,
                              operations=(EditOperation(anchor=a, replacement_text="x"),))
    with pytest.raises(ValueError, match="overlap"):
        apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                              operations=(EditOperation(anchor=a, replacement_text="x"),
                                          EditOperation(anchor=b, replacement_text="y")))


def test_cursor_continuation_inserts_at_exact_codepoint_anchor():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{"id": "p", "type": "paragraph", "props": {}, "content": [{"type": "text", "text": "A🙂B", "styles": {}}], "children": []}]
    cursor = TextAnchorSegment(block_path=(0,), block_id="p", text_path=("content", 0, "text"),
                               start_cp=2, end_cp=2, expected_text="",
                               expected_hash=sha256(b"").hexdigest())
    anchor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(cursor,))
    result = apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                                   operations=(EditOperation(anchor=anchor, replacement_text="续"),))
    assert result[0]["content"][0]["text"] == "A🙂续B"


def test_rejects_ambiguous_insertions_at_same_cursor_or_inside_replaced_text():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{"id": "p", "type": "paragraph", "content": [{"type": "text", "text": "abcdef", "styles": {}}], "children": []}]
    selection = TextAnchor(page_id=page_id, revision_id=revision_id, kind="selection", segments=(
        _segment(blocks, (0,), ("content", 0, "text"), 1, 4),
    ))
    cursor_segment = _segment(blocks, (0,), ("content", 0, "text"), 2, 2)
    cursor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(cursor_segment,))
    same_cursor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(cursor_segment,))
    with pytest.raises(ValueError, match="overlapping"):
        apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                              operations=(EditOperation(anchor=selection, replacement_text="x"),
                                           EditOperation(anchor=cursor, replacement_text="y")))
    with pytest.raises(ValueError, match="overlapping"):
        apply_edit_operations(blocks, page_id=page_id, revision_id=revision_id,
                              operations=(EditOperation(anchor=cursor, replacement_text="x"),
                                           EditOperation(anchor=same_cursor, replacement_text="y")))


def test_inserts_generated_blocks_at_cursor_and_preserves_base_and_tail_formatting():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{"id": "p", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": "A🙂B", "styles": {"bold": True}}], "children": []}]
    cursor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(
        _segment(blocks, (0,), ("content", 0, "text"), 2, 2),
    ))
    generated = {"id": "generated", "type": "heading", "props": {"level": 2},
                 "content": [{"type": "text", "text": "新段落", "styles": {}}], "children": []}

    result = apply_edit_operations(
        blocks, page_id=page_id, revision_id=revision_id,
        operations=(EditOperation(anchor=cursor, kind="insert_blocks", replacement_blocks=(generated,)),),
    )

    assert blocks[0]["content"][0]["text"] == "A🙂B"
    assert [block["type"] for block in result] == ["paragraph", "heading", "paragraph"]
    assert result[0]["content"][0] == {"type": "text", "text": "A🙂", "styles": {"bold": True}}
    assert result[1]["id"] != generated["id"]
    assert {key: value for key, value in result[1].items() if key != "id"} == {
        key: value for key, value in generated.items() if key != "id"
    }
    assert result[1]["id"] not in {blocks[0]["id"], result[0]["id"], result[2]["id"]}
    assert result[2]["content"][0] == {"type": "text", "text": "B", "styles": {"bold": True}}
    assert result[2]["id"] != "p"


@pytest.mark.parametrize("offset", [0, 1, 2])
def test_cursor_split_preserves_sibling_link_citation_and_styles(offset):
    page_id, revision_id = uuid4(), uuid4()
    left = {"type": "link", "href": "https://example.org", "content": [
        {"type": "text", "text": "L", "styles": {"bold": True}},
    ]}
    leaf = {"type": "text", "text": "🙂B", "styles": {"italic": True}}
    right = {"type": "folioCitation", "props": {"documentCitationId": str(uuid4())}}
    blocks = [{"id": "p", "type": "paragraph", "props": {"textAlignment": "center"},
               "content": [left, leaf, right], "children": []}]
    original = deepcopy(blocks)
    cursor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(
        _segment(blocks, (0,), ("content", 1, "text"), offset, offset),
    ))
    inserted = {"id": "new", "type": "paragraph", "props": {}, "children": [],
                "content": [{"type": "text", "text": "+", "styles": {}}]}
    result = apply_edit_operations(
        blocks, page_id=page_id, revision_id=revision_id,
        operations=(EditOperation(anchor=cursor, kind="insert_blocks", replacement_blocks=(inserted,)),),
    )
    assert blocks == original
    assert len(result) == 3 and len({block["id"] for block in result}) == 3
    assert result[0]["id"] == "p"
    assert result[0]["props"] == result[2]["props"] == original[0]["props"]
    assert result[0]["content"] == [left] + ([{**leaf, "text": leaf["text"][:offset]}] if offset else [])
    assert result[1]["content"] == inserted["content"]
    assert result[2]["content"] == ([{**leaf, "text": leaf["text"][offset:]}] if offset < 2 else []) + [right]


def test_rejects_unknown_generated_block_types():
    page_id, revision_id = uuid4(), uuid4()
    blocks = [{"id": "p", "type": "paragraph", "props": {},
               "content": [{"type": "text", "text": "x", "styles": {}}], "children": []}]
    cursor = TextAnchor(page_id=page_id, revision_id=revision_id, kind="cursor", segments=(
        _segment(blocks, (0,), ("content", 0, "text"), 1, 1),
    ))
    unsupported = {"id": "bad", "type": "unknownPlugin", "props": {}, "content": [], "children": []}
    with pytest.raises(EditOperationRejected, match="unsupported or malformed Block"):
        apply_edit_operations(
            blocks, page_id=page_id, revision_id=revision_id,
            operations=(EditOperation(anchor=cursor, kind="insert_blocks", replacement_blocks=(unsupported,)),),
        )


def test_malformed_generated_table_returns_the_exact_blocknote_shape_contract():
    malformed = [{
        "id": "table", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "rows": [{"cells": ["header"]}]},
    }]

    with pytest.raises(EditOperationRejected, match="tableCell.*inline content"):
        validate_generated_document(malformed)

    wrong_content = [{
        "id": "table", "type": "table", "props": {}, "children": [],
        "content": ["table body must be tableContent"],
    }]
    with pytest.raises(EditOperationRejected, match="Received structural shape") as error:
        validate_generated_document(wrong_content)
    assert "table body must be tableContent" not in str(error.value)


def test_generated_table_accepts_native_blocknote_table_row_and_cell_shape():
    valid = [{
        "id": "table", "type": "table", "props": {}, "children": [],
        "content": {"type": "tableContent", "headerRows": 1, "rows": [{"cells": [
            {"type": "tableCell", "props": {}, "content": [
                {"type": "text", "text": "设计项", "styles": {}}
            ]},
            {"type": "tableCell", "props": {}, "content": [
                {"type": "text", "text": "说明", "styles": {}}
            ]},
        ]}]},
    }]

    assert validate_generated_document(valid) == valid
