import re
from collections import defaultdict, deque
from unicodedata import category, normalize
from uuid import UUID

from pydantic import BaseModel, ConfigDict

MANIFEST = ".folio-manifest.json"
MIB = 1024 * 1024
ZIP_LIMIT = 16 * MIB
FILE_LIMIT = MIB
TOTAL_LIMIT = 32 * MIB
CONVERTED_LIMIT = 64 * MIB
MANIFEST_LIMIT = 256 * 1024
FILE_COUNT = 256
ENTRY_COUNT = 1024
MAX_DEPTH = 24
MARKDOWN_SUFFIXES = (".md", ".markdown")
RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$", re.IGNORECASE)
FORBIDDEN = frozenset('<>:"/\\|?*')


class TransferError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class ManifestNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    path: str
    parent: str | None
    title: str


def path_key(value: str) -> str:
    return normalize("NFC", normalize("NFC", value).casefold())


def _bad_character(char: str) -> bool:
    return char in FORBIDDEN or category(char) in {"Cc", "Cs"}


def portable_path(value: str) -> str:
    normalized = normalize("NFC", value)
    parts = normalized.split("/")
    if (len(parts) > MAX_DEPTH or any(
        not part or part in {".", ".."} or part.endswith((" ", "."))
        or any(_bad_character(char) for char in part)
        or RESERVED.fullmatch(part.split(".")[0].rstrip())
        or len(part.encode("utf-8")) > 240
        for part in parts
    ) or len(normalized.encode("utf-8")) > 1024):
        raise TransferError(f"文件路径无效或超出限制（{value[:120]}）。")
    return normalized


def _portable_stem(title: str) -> str:
    stem = "".join("_" if _bad_character(char) else char for char in normalize("NFC", title))
    stem = stem.strip(" .") or "未命名"
    if RESERVED.fullmatch(stem.split(".")[0].rstrip()):
        stem = "_" + stem
    stem = stem.encode("utf-8")[:180].decode("utf-8", "ignore").rstrip(" .")
    return stem or "未命名"


def export_filename(title: str) -> str:
    return portable_path(f"{_portable_stem(title)}.md")


def export_paths(nodes: list[tuple[UUID, UUID | None, str, str]]) -> dict[UUID, ManifestNode]:
    children = defaultdict(list)
    for row in nodes:
        children[row[1]].append(row)
    output = {}
    pending = deque([(None, "", None)])
    while pending:
        parent_id, directory, parent_path = pending.popleft()
        used = {path_key(MANIFEST)} if parent_id is None else set()
        for node_id, _, kind, title in sorted(children[parent_id], key=lambda row: (path_key(row[3]), row[0])):
            stem = _portable_stem(title)
            uses_directory = kind == "folder" or bool(children.get(node_id))
            needs_file = kind == "page"
            suffix = 1
            while True:
                name = stem if suffix == 1 else f"{stem} ({suffix})"
                names = ([name] if uses_directory else []) + ([f"{name}.md"] if needs_file else [])
                reserved = {path_key(item) for item in names}
                if not used.intersection(reserved):
                    used.update(reserved)
                    break
                suffix += 1
            path = portable_path(directory + (f"{name}.md" if needs_file else name))
            output[node_id] = ManifestNode(kind=kind, path=path, parent=parent_path, title=title)
            if children.get(node_id):
                pending.append((node_id, directory + name + "/", path))
    return output
