import json
import stat
import zlib
from copy import copy
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from posixpath import dirname
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from threading import Lock
from time import monotonic
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

from .markdown_paths import (
    ENTRY_COUNT, FILE_COUNT, FILE_LIMIT, MANIFEST, MANIFEST_LIMIT, MARKDOWN_SUFFIXES, MIB, TOTAL_LIMIT,
    ManifestNode, TransferError, path_key, portable_path,
)
from .workspace_tags import TagName


@dataclass(frozen=True)
class Source:
    node: ManifestNode
    body: str | None = None
    tags: tuple[TagName, ...] = ()
    digest: str = ""


@dataclass(frozen=True)
class ImportPackage:
    entries: tuple[Source, ...]
    warnings: tuple[str, ...]


class RawFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    content: str


class RawFiles(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[RawFile] = Field(min_length=1, max_length=FILE_COUNT)


class PackageManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(strict=True)
    nodes: list[ManifestNode] = Field(max_length=ENTRY_COUNT)


def _decode(value: bytes, path: str) -> str:
    try:
        result = value.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise TransferError(f"文件必须是 UTF-8（{path}）。") from error
    if "\x00" in result:
        raise TransferError(f"文件包含非文本内容（{path}）。")
    return result.replace("\r\n", "\n").replace("\r", "\n")


def _metadata(value: str, path: str) -> tuple[str | None, tuple[TagName, ...], str, list[str]]:
    if not value.startswith("---\n"):
        return None, (), value, []
    lines = value.splitlines(keepends=True)
    close = next((index for index in range(1, len(lines)) if lines[index].rstrip("\n") == "---"), None)
    if close is None:
        return None, (), value, []
    header = "".join(lines[1:close])
    if len(header.encode("utf-8")) > 16 * 1024:
        raise TransferError(f"YAML 元数据超出大小限制（{path}）。", 413)
    try:
        depth = 0
        for event in yaml.parse(header, Loader=yaml.BaseLoader):
            if isinstance(event, AliasEvent) or getattr(event, "anchor", None) or getattr(event, "tag", None):
                raise ValueError("unsupported YAML feature")
            depth += isinstance(event, CollectionStartEvent) - isinstance(event, CollectionEndEvent)
            if depth > 8:
                raise ValueError("YAML nested too deeply")
        document = yaml.compose(header, Loader=yaml.BaseLoader)
        if not isinstance(document, MappingNode):
            return None, (), value, []
        fields = {}
        for key, field in document.value:
            if not isinstance(key, ScalarNode) or key.value == "<<" or key.value in fields:
                raise ValueError("invalid or duplicate YAML key")
            fields[key.value] = field
        title = fields.get("title")
        raw_tags = fields.get("tags")
        if title is not None and not isinstance(title, ScalarNode):
            raise ValueError("title must be a string")
        if raw_tags is not None and (not isinstance(raw_tags, SequenceNode) or len(raw_tags.value) > 100
                                     or any(not isinstance(tag, ScalarNode) for tag in raw_tags.value)):
            raise ValueError("tags must be a string list")
        tags = {}
        for item in raw_tags.value if raw_tags else []:
            tag = TagName(name=item.value)
            tags.setdefault(tag.key, tag)
        unused = sorted(fields.keys() - {"title", "tags"})
        warnings = [f"{path} · 已忽略元数据字段：{', '.join(unused)[:180]}"] if unused else []
        return title.value if title else None, tuple(tags.values()), "".join(lines[close + 1:]), warnings
    except (yaml.YAMLError, ValueError) as error:
        raise TransferError(f"YAML 元数据格式无效（{path}）。") from error


def _title(value: str, path: str) -> str:
    title = value.strip()[:120].rstrip()
    if not title or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in title):
        raise TransferError(f"标题无效（{path}）。")
    return title


def _manifest(data: bytes, pages: set[str], directories: set[str]) -> list[ManifestNode]:
    try:
        manifest = PackageManifest.model_validate_json(data)
    except ValidationError as error:
        raise TransferError("Folio ZIP 清单格式无效。") from error
    if manifest.version != 1:
        raise TransferError("Folio ZIP 清单版本不受支持。")
    by_path = {}
    used = set()
    for node in manifest.nodes:
        path = portable_path(node.path)
        parent = portable_path(node.parent) if node.parent is not None else None
        if path_key(path) in used or node.kind not in {"folder", "page"}:
            raise TransferError(f"Folio ZIP 清单有重复路径或无效节点类型（{path}）。")
        used.add(path_key(path))
        by_path[path] = ManifestNode(kind=node.kind, path=path, parent=parent, title=_title(node.title, path))
    if {node.path for node in by_path.values() if node.kind == "page"} != pages:
        raise TransferError("Folio ZIP 清单与 Markdown 文件不匹配。")
    carriers = set()
    for node in by_path.values():
        parent = by_path.get(node.parent)
        if node.kind == "folder" and node.path not in directories:
            raise TransferError(f"Folio ZIP 清单目录缺失（{node.path}）。")
        if node.parent is not None and (parent is None or (parent.kind == "page" and node.kind == "folder")):
            raise TransferError(f"Folio ZIP 清单的父节点无效（{node.path}）。")
        directory = "" if parent is None else parent.path if parent.kind == "folder" else parent.path.rsplit(".", 1)[0]
        if dirname(node.path) != directory:
            raise TransferError(f"Folio ZIP 清单的父节点与路径不一致（{node.path}）。")
        # The direct physical parent is always shallower, including a Page's carrier directory.
        if parent is not None and node.path.count("/") <= parent.path.count("/"):
            raise TransferError(f"Folio ZIP 清单的父节点关系不合法（{node.path}）。")
        if node.kind == "folder":
            carriers.add(node.path)
        if directory:
            carriers.add(directory)
    if directories - carriers:
        raise TransferError("Folio ZIP 清单未描述所有目录。")
    return sorted(by_path.values(), key=lambda node: (node.path.count("/"), path_key(node.path)))


def _package(files: dict[str, bytes], dirs: set[str], manifest: bytes | None, warnings: list[str]) -> ImportPackage:
    if len(files) > FILE_COUNT:
        raise TransferError("Markdown 文件数量超出限制。", 413)
    if manifest is not None:
        nodes = _manifest(manifest, set(files), dirs)
    else:
        nodes = [
            ManifestNode(kind="folder", path=path, parent=dirname(path) or None, title=_title(path.rsplit("/", 1)[-1], path))
            for path in dirs
        ] + [
            ManifestNode(kind="page", path=path, parent=dirname(path) or None,
                         title=_title(path.rsplit("/", 1)[-1].rsplit(".", 1)[0], path))
            for path in files
        ]
        nodes.sort(key=lambda node: (node.path.count("/"), path_key(node.path)))
    if not nodes and manifest is None:
        raise TransferError("没有可导入的 Markdown 文件或目录。")
    if len(nodes) > ENTRY_COUNT:
        raise TransferError("解包后的知识树节点超出限制。", 413)
    entries = []
    for node in nodes:
        if node.kind == "folder":
            identity = json.dumps([node.kind, node.parent, node.title], ensure_ascii=False).encode("utf-8")
            entries.append(Source(node, digest=sha256(identity).hexdigest()))
            continue
        raw = _decode(files[node.path], node.path)
        title, tags, body, notes = _metadata(raw, node.path)
        if title is not None:
            node = node.model_copy(update={"title": _title(title, node.path)})
        warnings.extend(notes)
        fingerprint = json.dumps([node.parent, node.title, raw], ensure_ascii=False).encode("utf-8")
        entries.append(Source(node, body, tags, sha256(fingerprint).hexdigest()))
    return ImportPackage(tuple(entries), tuple(warnings))


def parse_files(raw: bytes) -> ImportPackage:
    try:
        batch = RawFiles.model_validate_json(raw)
    except ValidationError as error:
        if any(item["type"] == "too_long" for item in error.errors(include_input=False)):
            raise TransferError("Markdown 文件数量超出限制。", 413) from error
        raise TransferError("Markdown 文件批次格式无效。") from error
    files = {}
    keys = set()
    total = 0
    for file in batch.files:
        path = portable_path(file.name)
        key = path_key(path)
        if "/" in path or not key.endswith(MARKDOWN_SUFFIXES):
            raise TransferError("请选择 Markdown 文件，子目录请使用 ZIP。")
        if key in keys:
            raise TransferError(f"文件名重复（{path}）。")
        keys.add(key)
        body = file.content.encode("utf-8")
        total += len(body)
        if len(body) > FILE_LIMIT or total > TOTAL_LIMIT:
            raise TransferError(f"Markdown 文件超出大小限制（{path}）。", 413)
        files[path] = body
    return _package(files, set(), None, [])


def _zip_member(archive: ZipFile, info, budget: int, keep: bool) -> tuple[int, bytes]:
    if info.file_size > budget:
        raise TransferError("ZIP 实际解压量或单项大小超出限制。", 413)
    # The public ZipInfo byte count otherwise causes ZipExtFile to truncate at the claimed size.
    bounded = copy(info)
    bounded.file_size = budget + 1
    length = 0
    output = bytearray()
    with archive.open(bounded, "r") as stream:
        while chunk := stream.read(min(64 * 1024, budget + 1 - length)):
            length += len(chunk)
            if length > budget:
                raise TransferError("ZIP 实际解压量或单项大小超出限制。", 413)
            if keep:
                output.extend(chunk)
    if length != info.file_size:
        raise TransferError("ZIP 条目声明长度与实际解压数据不一致。")
    return length, bytes(output)


def parse_zip(raw: bytes) -> ImportPackage:
    files: dict[str, bytes] = {}
    explicit: set[str] = set()
    mapped: dict[str, tuple[str, bool]] = {}
    manifest = None
    warnings = []
    total = 0

    def register(path: str, directory: bool) -> None:
        key = path_key(path)
        if key in mapped and mapped[key] != (path, directory):
            raise TransferError(f"ZIP 路径冲突（{path}）。")
        mapped[key] = path, directory

    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > ENTRY_COUNT:
                raise TransferError("ZIP 条目数量超出限制。", 413)
            for info in entries:
                original = info.orig_filename
                directory = original.endswith("/")
                path = portable_path(original[:-1] if directory else original)
                key = path_key(path)
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (mode not in {0, stat.S_IFDIR if directory else stat.S_IFREG}
                    or info.external_attr & 0x408
                    or info.flag_bits & 0x41 or info.compress_type not in {ZIP_STORED, ZIP_DEFLATED}):
                    raise TransferError(f"ZIP 含加密或不受支持的特殊条目（{path}）。")
                if key in explicit:
                    raise TransferError(f"ZIP 路径重复（{path}）。")
                explicit.add(key)
                register(path, directory)
                parent = dirname(path)
                while parent:
                    register(parent, True)
                    parent = dirname(parent)
                if key == path_key(MANIFEST) and (directory or path != MANIFEST):
                    raise TransferError("Folio ZIP 清单路径无效。")
                markdown = not directory and key.endswith(MARKDOWN_SUFFIXES)
                keep = markdown or path == MANIFEST
                if markdown and len(files) >= FILE_COUNT:
                    raise TransferError("ZIP 的 Markdown 文件数量超出限制。", 413)
                limit = 0 if directory else MANIFEST_LIMIT if path == MANIFEST else FILE_LIMIT if markdown else TOTAL_LIMIT
                consumed, data = _zip_member(archive, info, min(limit, TOTAL_LIMIT - total), keep)
                total += consumed
                if path == MANIFEST:
                    manifest = data
                elif markdown:
                    files[path] = data
                elif not directory:
                    warnings.append(f"{path} · 已忽略非 Markdown 文件")
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, ValueError, UnicodeError) as error:
        raise TransferError("ZIP 文件无效、损坏或使用了不支持的编码。") from error
    directories = {path for path, is_directory in mapped.values() if is_directory}
    if manifest is None:
        explicit_directories = {path for path in directories if path_key(path) in explicit}
        retained = set(files) | explicit_directories
        directories = {path for path in directories if path in explicit_directories
                       or any(item.startswith(path + "/") for item in retained)}
    return _package(files, directories, manifest, warnings)


class ImportStages:
    """Short-lived preview state belonging to one local workspace process."""

    def __init__(self):
        self._lock = Lock()
        self._records: dict[UUID, tuple[UUID, UUID, float, int, Any]] = {}

    def put(self, owner: UUID, workspace: UUID, value: Any, size: int) -> UUID:
        with self._lock:
            now = monotonic()
            self._records = {key: row for key, row in self._records.items() if row[2] > now}
            if (len(self._records) >= 24 or size + sum(row[3] for row in self._records.values()) > 128 * MIB
                or sum(row[:2] == (owner, workspace) for row in self._records.values()) >= 8):
                raise TransferError("暂存中的导入批次已达上限，请取消旧预览或稍后再试。", 429)
            key = uuid4()
            self._records[key] = owner, workspace, now + 900, size, value
            return key

    def get(self, key: UUID, owner: UUID, workspace: UUID, expected: type):
        with self._lock:
            row = self._records.get(key)
            if row is None or row[:2] != (owner, workspace) or not isinstance(row[4], expected):
                raise TransferError("找不到此导入批次，请重新选择文件。", 404)
            if row[2] <= monotonic():
                del self._records[key]
                raise TransferError("导入预览已过期，请重新选择文件。", 410)
            return row[4]

    def remove(self, key: UUID, owner: UUID, workspace: UUID) -> None:
        with self._lock:
            row = self._records.get(key)
            if row is None or row[:2] != (owner, workspace):
                raise TransferError("找不到此导入批次。", 404)
            del self._records[key]
