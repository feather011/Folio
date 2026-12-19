import json
import stat
import struct
import warnings
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from folio import markdown_sources
from folio.markdown_paths import MANIFEST, TransferError
from folio.markdown_sources import parse_files, parse_zip


def make_zip(entries):
    stream = BytesIO()
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Duplicate name", UserWarning)
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            for path, body in entries:
                archive.writestr(path, body)
    return stream.getvalue()


def test_parse_markdown_metadata_and_implicit_directories():
    package = parse_zip(make_zip([
        ("资料/会议.md", "\ufeff---\r\ntitle: 项目会议\r\ntags: [计划, 计划, '01']\r\nid: external-id\r\n---\r\n\r\n# 内容"),
        ("空层/空目录/", ""), ("资料/附件.txt", "ignore"),
    ]))
    entries = {entry.node.path: entry for entry in package.entries}
    assert set(entries) == {"资料", "资料/会议.md", "空层", "空层/空目录"}
    page = entries["资料/会议.md"]
    assert (page.node.title, page.node.parent, page.body) == ("项目会议", "资料", "\n# 内容")
    assert [tag.name for tag in page.tags] == ["计划", "01"]
    assert any("id" in issue for issue in package.warnings)
    assert any("附件.txt" in issue for issue in package.warnings)
    batch = parse_files(json.dumps({"files": [{"name": "根页.markdown", "content": "---\n\n正文"}]}).encode())
    assert batch.entries[0].body == "---\n\n正文"
    assert batch.entries[0].node.title == "根页"


def test_manifest_preserves_page_parent_and_rejects_mismatches():
    nodes = [
        {"kind": "folder", "path": "资料", "parent": None, "title": "资料"},
        {"kind": "page", "path": "资料/甲.md", "parent": "资料", "title": "甲"},
        {"kind": "page", "path": "资料/甲/乙.md", "parent": "资料/甲.md", "title": "乙"},
    ]
    files = [("资料/", ""), ("资料/甲.md", "甲"), ("资料/甲/乙.md", "乙")]
    pack = lambda: parse_zip(make_zip([*files, (MANIFEST, json.dumps({"version": 1, "nodes": nodes}))]))
    assert pack().entries[-1].node.parent == "资料/甲.md"
    nodes[-1]["parent"] = "资料/甲/乙.md"
    with pytest.raises(TransferError, match="父节点"):
        pack()
    nodes[-1]["parent"] = "资料"
    with pytest.raises(TransferError, match="父节点"):
        pack()


@pytest.mark.parametrize("paths", [
    ["../越界.md"], ["/绝对.md"], ["C:/盘符.md"],
    ["a.md", "a.md"], ["A.md", "a.md"], ["é.md", "e\u0301.md"], ["目录", "目录/文件.md"],
    ["A/一.md", "a/二.md"], ["保留/CON.md"],
])
def test_zip_rejects_unsafe_or_duplicate_paths(paths):
    with pytest.raises(TransferError) as error:
        parse_zip(make_zip([(path, "样例") for path in paths]))
    assert error.value.status == 422


def test_zip_rejects_special_entries_and_encryption():
    for special in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR):
        item = ZipInfo("ignored.txt")
        item.create_system = 3
        item.external_attr = (special | 0o600) << 16
        with pytest.raises(TransferError, match="特殊条目"):
            parse_zip(make_zip([(item, "ignored"), ("notes.md", "文本")]))
    encrypted = bytearray(make_zip([("notes.md", "文字")]))
    central = encrypted.index(b"PK\x01\x02")
    flags, = struct.unpack_from("<H", encrypted, central + 8)
    struct.pack_into("<H", encrypted, central + 8, flags | 1)
    with pytest.raises(TransferError, match="加密"):
        parse_zip(bytes(encrypted))


def test_zip_rejects_raw_backslash_even_when_the_host_normalizes_it():
    archive = make_zip([("folder/note.md", "sample")])
    # ZIP writers on Windows normalize their own separators, so test the name on the wire.
    assert archive.count(b"folder/note.md") == 2
    with pytest.raises(TransferError, match="路径"):
        parse_zip(archive.replace(b"folder/note.md", b"folder\\note.md"))


def test_zip_limits_entry_count_and_streamed_expanded_bytes(monkeypatch):
    monkeypatch.setattr(markdown_sources, "ENTRY_COUNT", 2)
    with pytest.raises(TransferError) as entries:
        parse_zip(make_zip([(f"{index}.md", str(index)) for index in range(3)]))
    assert entries.value.status == 413
    monkeypatch.setattr(markdown_sources, "TOTAL_LIMIT", 50)
    with pytest.raises(TransferError) as expanded:
        parse_zip(make_zip([("notes.md", "x" * 20), ("ignored.dat", "y" * 31)]))
    assert expanded.value.status == 413
    archive = bytearray(make_zip([("notes.md", "a" * 64)]))
    central = archive.index(b"PK\x01\x02")
    struct.pack_into("<I", archive, central + 24, 10)
    with pytest.raises(TransferError, match="解压量|损坏|长度"):
        parse_zip(bytes(archive))


@pytest.mark.parametrize("value", [
    b"\xff",
    b"binary\x00byte",
    b"---\ntags: [a]\ntags: [b]\n---\ntext",
    b"---\ntags: &tag [plan]\nother: *tag\n---\ntext",
    b"---\ntags: [[nested]]\n---\ntext",
])
def test_markdown_rejects_invalid_text_or_metadata(value):
    with pytest.raises(TransferError):
        parse_zip(make_zip([("note.md", value)]))
