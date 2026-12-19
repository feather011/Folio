from uuid import uuid4
from pathlib import Path

import pytest

from folio.agent_runtime.document_markdown import (
    GeneratedMarkdownRejected,
    citation_marker_labels,
    convert_markdown_to_blocks,
)


def flatten(blocks):
    def walk(value):
        if isinstance(value, list):
            for item in value:
                yield from walk(item)
        elif isinstance(value, dict):
            if "id" in value or value.get("type") == "folioCitation":
                yield value
            for key in ("children", "content"):
                yield from walk(value.get(key, []))
    yield from walk(blocks)


def inline_text(value):
    if isinstance(value, list):
        return "".join(inline_text(item) for item in value)
    if isinstance(value, dict):
        return str(value.get("text", "")) + inline_text(value.get("content", []))
    return ""


def test_converts_supported_rich_markdown_to_canonical_blocknote_nodes():
    citation_id = uuid4()
    markdown = (Path(__file__).parents[2] / "fixtures" / "editing-generation-rich.md").read_text(encoding="utf-8")

    blocks = convert_markdown_to_blocks(markdown, citation_ids={"folio-source": citation_id})
    nodes = list(flatten(blocks))

    assert [item["type"] for item in blocks if item["type"] == "heading"] == ["heading"]
    assert any(item["type"] == "bulletListItem" for item in nodes)
    assert any(item["type"] == "checkListItem" and item["props"]["checked"] for item in nodes)
    assert any(item["type"] == "quote" for item in nodes)
    table = next(item for item in nodes if item["type"] == "table")
    assert table["content"]["type"] == "tableContent"
    assert next(item for item in nodes if item["type"] == "codeBlock")["props"]["language"] == "python"
    assert any(item["type"] == "folioMermaid" for item in nodes)
    assert any(item["type"] == "mathBlock" for item in nodes)
    paragraph_text = " ".join(inline_text(item.get("content", [])) for item in nodes)
    assert "inline math" in paragraph_text
    citation = next(item for item in nodes if item["type"] == "folioCitation")
    assert citation["props"]["documentCitationId"] == str(citation_id)
    blocks_with_ids = [item for item in nodes if "id" in item]
    assert len({item["id"] for item in blocks_with_ids}) == len(blocks_with_ids)
    assert convert_markdown_to_blocks(markdown, citation_ids={"folio-source": citation_id}) == blocks


def test_repeated_marker_reuses_same_server_identity_and_code_is_not_parsed_as_citation():
    citation_id = uuid4()
    blocks = convert_markdown_to_blocks(
        "Text [[cite:one]] and [[cite:one]]. `[[cite:literal]]`\n\n```text\n[[cite:also-literal]]\n```",
        citation_ids={"one": citation_id},
    )
    nodes = list(flatten(blocks))
    citations = [item for item in nodes if item["type"] == "folioCitation"]
    assert len(citations) == 2
    assert {item["props"]["documentCitationId"] for item in citations} == {str(citation_id)}
    assert "[[cite:literal]]" in " ".join(inline_text(item.get("content", [])) for item in nodes)
    assert citation_marker_labels("[[cite:one]] `[[cite:literal]]`\n\n```\n[[cite:code]]\n```") == ("one",)


def test_inline_code_nested_in_bold_uses_a_blocknote_compatible_mark_combination():
    blocks = convert_markdown_to_blocks(
        "**Use `retry()` now** [[cite:source]]",
        citation_ids={"source": uuid4()},
    )

    content = blocks[0]["content"]
    code = next(item for item in content if item.get("text") == "retry()")
    assert code["styles"] == {"code": True}
    assert all(not (item.get("styles", {}).get("bold") and item.get("styles", {}).get("code")) for item in content)


@pytest.mark.parametrize("markdown", [
    "Text [[cite:unknown]].",
    "Text [[cite:bad marker]].",
    "<script>alert(1)</script>",
    "[bad](javascript:alert(1))",
])
def test_rejects_unbound_citations_html_and_unsafe_links(markdown):
    with pytest.raises(GeneratedMarkdownRejected):
        convert_markdown_to_blocks(markdown, citation_ids={})


def test_rejects_unused_manifest_entries_and_bounded_input_violations():
    with pytest.raises(GeneratedMarkdownRejected, match="unused"):
        convert_markdown_to_blocks("No citations.", citation_ids={"unused": uuid4()})
    with pytest.raises(GeneratedMarkdownRejected, match="size"):
        convert_markdown_to_blocks("x" * 100, citation_ids={}, max_bytes=32)


@pytest.mark.parametrize("source", [
    'graph TD\nA-->B\n%%{init: {"theme":"dark"}}%%',
    "graph TD\nA-->B\nclick A callMe()",
    "graph TD\n" + "\n".join(f"A{i}-->B{i}" for i in range(251)),
])
def test_rejects_mermaid_directives_callbacks_and_complexity_above_frontend_limits(source):
    with pytest.raises(GeneratedMarkdownRejected):
        convert_markdown_to_blocks(f"```mermaid\n{source}\n```", citation_ids={})


def test_unlabeled_fenced_code_is_preserved_as_plain_text_code_block():
    blocks = convert_markdown_to_blocks('```\nalpha = 1\n```', citation_ids={})
    assert len(blocks) == 1 and blocks[0]['type'] == 'codeBlock'
    assert blocks[0]['props']['language'] == 'text'
    assert blocks[0]['content'][0]['text'] == 'alpha = 1'
