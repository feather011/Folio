import re
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from posixpath import dirname
from typing import Any, Literal
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKeyConstraint, Index, String, Uuid, and_, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .knowledge import Base, BlockPayload
from .knowledge_tree import KnowledgeItemNotFound, KnowledgeTreeService, PageRevisionRow, WorkspaceNodeRow, active_nodes
from .markdown_paths import FILE_COUNT, MARKDOWN_SUFFIXES, TransferError, path_key, portable_path
from .markdown_sources import ImportPackage
from .page_links import PageLinkRow, page_link_counts
from .workspace_tags import PageTagRow, TagName, WorkspaceTagRow


class ImportSourceRow(Base):
    __tablename__ = "markdown_import_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "node_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            name="fk_markdown_import_node", ondelete="CASCADE",
        ),
        Index("ix_markdown_import_node", "workspace_id", "node_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    destination: Mapped[str] = mapped_column(String(36), primary_key=True)
    path_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    node_id: Mapped[UUID] = mapped_column(Uuid)


class ConvertedFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    blocks: list[BlockPayload] = Field(min_length=1, max_length=500)


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: UUID
    destination_id: UUID | None = None
    conflicts: Literal["skip", "rename"] = "skip"
    documents: list[ConvertedFile] = Field(max_length=FILE_COUNT)


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preview_id: UUID


@dataclass(frozen=True)
class PlanItem:
    path: str
    parent: str | None
    kind: str
    title: str
    action: Literal["create", "rename", "reuse", "skip"]
    note: str | None = None
    node_id: UUID | None = None

    @property
    def creates(self) -> bool:
        return self.action in {"create", "rename"}


@dataclass(frozen=True)
class Plan:
    destination: tuple[UUID | None, UUID | None, str]
    items: tuple[PlanItem, ...]
    tags: tuple[tuple[str, UUID | None], ...]
    warnings: tuple[str, ...]
    collisions: tuple[tuple[str, tuple[UUID, ...]], ...]

    def summary(self) -> dict[str, Any]:
        return {
            "destination_title": self.destination[2],
            "folders": sum(item.creates and item.kind == "folder" for item in self.items),
            "pages": sum(item.creates and item.kind == "page" for item in self.items),
            "tags": sum(tag_id is None for _, tag_id in self.tags),
            "skipped": sum(item.action == "skip" for item in self.items),
            "renamed": sum(item.action == "rename" for item in self.items),
            "items": [vars(item) for item in self.items],
            "warnings": self.warnings,
        }


@dataclass(frozen=True)
class PreparedImport:
    package: ImportPackage
    documents: dict[str, list[BlockPayload]]
    conflicts: str
    destination_id: UUID | None
    plan: Plan


def _digest(path: str) -> str:
    return sha256(path_key(path).encode("utf-8")).hexdigest()


def _destination_key(target: UUID | None) -> str:
    return str(target) if target else "root"


def _title_key(title: str) -> str:
    return path_key(" ".join(title.split()))


def relative_target(source: str, href: str) -> tuple[str | None, bool]:
    """Return a normalized package path, never an operating-system path."""
    try:
        parts = urlsplit(href)
        if parts.scheme or parts.netloc or parts.path.startswith("/") or "\\" in href:
            return None, False
        if not parts.path:
            return (source, True) if parts.fragment else (None, False)
        path = dirname(source).split("/") if dirname(source) else []
        for segment in parts.path.split("/"):
            if not segment or re.search(r"%(?![0-9a-fA-F]{2})", segment):
                return None, False
            component = unquote(segment, errors="strict")
            if "/" in component or "\\" in component:
                return None, False
            if component == "..":
                if not path:
                    return None, False
                path.pop()
            elif component != ".":
                path.append(component)
        if not path or not path[-1].casefold().endswith(MARKDOWN_SUFFIXES):
            return None, False
        return portable_path("/".join(path)), bool(parts.fragment or parts.query)
    except (TransferError, UnicodeError, ValueError):
        return None, False


def _plain(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_plain(item) for item in value)
    if isinstance(value, dict):
        return _plain(value.get("text") or value.get("content"))
    return ""


def _external(href: str) -> bool:
    if any(ord(char) < 32 or ord(char) == 127 for char in href):
        return False
    try:
        url = urlsplit(href)
        return ((url.scheme in {"http", "https"} and bool(url.hostname)) or
                (url.scheme == "mailto" and bool(url.path) and not url.netloc))
    except ValueError:
        return False


def rewrite_body(blocks: list[BlockPayload], source: str, targets: dict[str, tuple[UUID | None, str]]):
    warnings = set()
    supported = {"paragraph", "heading", "quote", "bulletListItem", "numberedListItem", "checkListItem",
                 "codeBlock", "mathBlock", "folioMermaid", "table", "divider"}

    def text(value: str, styles: Any = None) -> dict[str, Any]:
        safe = {key: item for key, item in styles.items()
                if key in {"bold", "italic", "strike", "code", "underline"} and item is True} if isinstance(styles, dict) else {}
        return {"type": "text", "text": value.replace("\x00", "�"), "styles": safe}

    def inline(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return [text(value)] if isinstance(value, str) and value else []
        result = []
        for item in value:
            if isinstance(item, str) and item:
                result.append(text(item))
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "text" and isinstance(item.get("text"), str) and item["text"]:
                result.append(text(item["text"], item.get("styles")))
            elif kind == "math":
                expression = _plain(item.get("content"))
                if expression:
                    result.append({"type": "math", "content": expression})
            elif kind == "folioCitation":
                props = item.get("props")
                label = props.get("displayLabel") if isinstance(props, dict) else None
                warnings.add(f"{source} · 文档引用身份无法从 Markdown 恢复，已保留显示标签")
                result.append(text(label if isinstance(label, str) else "[来源]"))
            elif kind == "link" and isinstance(item.get("href"), str):
                href = item["href"]
                label = _plain(item.get("content")) or href
                path, fragment = relative_target(source, href)
                target = targets.get(path_key(path)) if path is not None else None
                if target:
                    identifier, title = target
                    if fragment:
                        warnings.add(f"{source} · 链接锚点或查询已降级为页面跳转：{href[:180]}")
                    result.append({"type": "folioPageLink", "props": {"pageId": str(identifier), "titleSnapshot": title}}
                                  if identifier else text(title))
                elif _external(href):
                    labels = [text(part["text"], part.get("styles")) for part in item.get("content", [])
                              if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"]] if isinstance(item.get("content"), list) else []
                    result.append({"type": "link", "href": href, "content": labels or [text(label)]})
                else:
                    warnings.add(f"{source} · 未解析的链接：{href[:180]}")
                    result.append(text(f"{label}（原链接：{href}）"))
            elif kind == "folioPageLink":
                warnings.add(f"{source} · 已忽略外部 Page ID，旧引用未迁移")
                props = item.get("props")
                snapshot = props.get("titleSnapshot") if isinstance(props, dict) else None
                result.append(text(f"{snapshot if isinstance(snapshot, str) else '页面链接'}（旧引用未迁移）"))
        return result

    def table(value: Any) -> dict[str, Any]:
        raw = value if isinstance(value, dict) else {}
        rows = []
        for row in raw.get("rows", []) if isinstance(raw.get("rows"), list) else []:
            if not isinstance(row, dict) or not isinstance(row.get("cells"), list):
                raise TransferError(f"表格格式无效（{source}）。")
            cells = []
            for cell in row["cells"]:
                if isinstance(cell, dict) and cell.get("type") == "tableCell":
                    cells.append({"type": "tableCell", "props": {}, "content": inline(cell.get("content"))})
                else:
                    cells.append(inline(cell))
            rows.append({"cells": cells})
        if not rows or not rows[0]["cells"] or any(len(row["cells"]) != len(rows[0]["cells"]) for row in rows):
            raise TransferError(f"表格行列不完整（{source}）。")
        output = {"type": "tableContent", "rows": rows}
        if type(raw.get("headerRows")) is int and 0 < raw["headerRows"] <= len(rows):
            output["headerRows"] = raw["headerRows"]
        return output

    def visit(block: BlockPayload, depth: int = 0) -> dict[str, Any]:
        if depth > 32:
            raise TransferError(f"正文嵌套过深（{source}）。")
        kind, source_props = block.type, block.props
        props = {}
        if kind == "heading":
            level = source_props.get("level")
            props["level"] = level if type(level) is int and 1 <= level <= 6 else 1
        elif kind == "checkListItem":
            props["checked"] = source_props.get("checked") is True
        elif kind == "codeBlock":
            language = source_props.get("language")
            if isinstance(language, str) and re.fullmatch(r"[\w+#.-]{1,40}", language):
                props["language"] = language
        elif kind == "folioMermaid":
            label = source_props.get("label")
            if isinstance(label, str):
                props["label"] = label[:160]
        output: dict[str, Any] = {"id": block.id, "type": kind, "props": props,
                                  "children": [visit(child, depth + 1) for child in block.children]}
        if kind not in supported:
            warnings.add(f"{source} · {kind[:80]} 已转换为文本")
            caption = [source_props.get(key) for key in ("name", "caption", "url")]
            label = " · ".join(item for item in caption if isinstance(item, str) and item)
            output.update(type="paragraph", content=[text(label or _plain(block.content) or "（内容未迁移）")])
        elif kind == "table":
            output["content"] = table(block.content)
        elif kind != "divider":
            output["content"] = inline(block.content)
        return output

    return [visit(block) for block in blocks], sorted(warnings)


def _plan(session: Session, service: KnowledgeTreeService, workspace_id: UUID, destination: UUID | None,
          package: ImportPackage, documents: dict[str, list[BlockPayload]], conflicts: str) -> Plan:
    target = service._require_node(session, workspace_id, destination) if destination else None
    if target is not None and target.kind != "folder":
        raise TransferError("请选择活动文件夹或 Workspace 根目录。")
    destination_state = (target.id, target.parent_id, target.title) if target else (None, None, "Workspace 根目录")
    siblings = defaultdict(list)
    for node in session.scalars(select(WorkspaceNodeRow).where(active_nodes(workspace_id))):
        siblings[node.parent_id, node.kind, _title_key(node.title)].append(node.id)
    provenance = {
        (row.path_hash, row.content_hash): node
        for row, node in session.execute(select(ImportSourceRow, WorkspaceNodeRow).join(
            WorkspaceNodeRow, and_(WorkspaceNodeRow.id == ImportSourceRow.node_id,
                                  WorkspaceNodeRow.workspace_id == ImportSourceRow.workspace_id),
        ).where(ImportSourceRow.workspace_id == workspace_id, ImportSourceRow.destination == _destination_key(destination)))
    }
    known_tags = dict(session.execute(select(WorkspaceTagRow.name_key, WorkspaceTagRow.id)
                                     .where(WorkspaceTagRow.workspace_id == workspace_id)).all())
    entries: dict[str, PlanItem] = {}
    used = set(siblings)
    natural_names = {(source.node.parent, source.node.kind, _title_key(source.node.title)) for source in package.entries}
    claimed_folders: set[UUID] = set()
    reserved_folders: set[UUID] = set()
    for source in package.entries:
        prior = provenance.get((_digest(source.node.path), source.digest))
        if source.node.kind == "folder" and prior and prior.trash_entry_id is None:
            reserved_folders.add(prior.id)
    tag_plan = {}
    collisions = []
    for source in package.entries:
        node = source.node
        parent = entries.get(node.parent)
        prior = provenance.get((_digest(node.path), source.digest))
        # Creation under another planned node uses its path as a temporary namespace.
        parent_key = (parent.node_id or parent.path) if parent else destination
        candidates = siblings.get((parent_key, node.kind, _title_key(node.title)), [])
        if candidates:
            collisions.append((node.path, tuple(sorted(candidates))))
        action, reason, node_id, title = "create", None, None, node.title
        if parent and parent.action == "skip" and parent.node_id is None:
            action, reason = "skip", "上级未导入"
        elif prior:
            action, reason = "skip", "相同来源在回收站"
            if prior.trash_entry_id is None:
                if node.kind == "page":
                    reason, node_id, title = "已导入相同来源", prior.id, prior.title
                elif prior.parent_id == parent_key and prior.id not in claimed_folders:
                    action, reason, node_id, title = "reuse", "复用已导入文件夹", prior.id, prior.title
                else:
                    reason = "已导入的同源文件夹已移动"
        elif (node.kind == "folder" and len(candidates) == 1 and candidates[0] not in claimed_folders
              and candidates[0] not in reserved_folders):
            action, reason, node_id = "reuse", "复用已有文件夹", candidates[0]
        elif candidates:
            if conflicts == "skip":
                action, reason = "skip", "目标位置同名"
            else:
                suffix = 2
                while True:
                    ending = f" ({suffix})"
                    title = node.title[:120 - len(ending)].rstrip() + ending
                    key = _title_key(title)
                    if (parent_key, node.kind, key) not in used and (node.parent, node.kind, key) not in natural_names:
                        break
                    suffix += 1
                action, reason = "rename", "目标位置同名，已改名"
        item = PlanItem(node.path, node.parent, node.kind, title, action, reason, node_id)
        entries[node.path] = item
        if node.kind == "folder" and node_id is not None:
            claimed_folders.add(node_id)
        if item.creates:
            used.add((parent_key, node.kind, _title_key(title)))
            for tag in source.tags:
                tag_plan[tag.key] = known_tags.get(tag.key)

    targets = {path_key(item.path): (item.node_id, item.title) for item in entries.values()
               if item.kind == "page" and (item.creates or item.node_id)}
    warnings = list(package.warnings)
    for path, blocks in documents.items():
        if entries[path].creates:
            _, issues = rewrite_body(blocks, path, targets)
            warnings.extend(issues)
    return Plan(destination_state, tuple(entries.values()), tuple(sorted(tag_plan.items())), tuple(warnings), tuple(collisions))


def prepare_import(service: KnowledgeTreeService, owner_id: UUID, workspace_id: UUID,
                   request: PreviewRequest, package: ImportPackage) -> PreparedImport:
    documents = {document.path: document.blocks for document in request.documents}
    expected = {source.node.path for source in package.entries if source.body is not None}
    if documents.keys() != expected or len(documents) != len(request.documents):
        raise TransferError("转换结果与选定的 Markdown 文件不匹配。")
    for path, blocks in documents.items():
        used = set()
        pending = list(blocks)
        while pending:
            block = pending.pop()
            if block.id in used or len(block.id) > 160 or len(used) >= 4000:
                raise TransferError(f"正文块重复或超出限制（{path}）。")
            used.add(block.id)
            pending.extend(block.children)
    with Session(service.engine) as session, session.begin():
        service._require_workspace(session, owner_id, workspace_id, lock=True)
        plan = _plan(session, service, workspace_id, request.destination_id, package, documents, request.conflicts)
    return PreparedImport(package, documents, request.conflicts, request.destination_id, plan)


def apply_import(service: KnowledgeTreeService, owner_id: UUID, workspace_id: UUID, prepared: PreparedImport) -> dict[str, Any]:
    with Session(service.engine) as session, session.begin():
        service._require_workspace(session, owner_id, workspace_id, lock=True)
        try:
            current = _plan(session, service, workspace_id, prepared.destination_id,
                            prepared.package, prepared.documents, prepared.conflicts)
        except KnowledgeItemNotFound as error:
            raise TransferError("导入目标已不可用，请重新生成预览。", 409) from error
        if current != prepared.plan:
            raise TransferError("目标目录或冲突状态已变化，请重新生成预览。", 409)
        nodes = {item.path: (uuid4() if item.creates else item.node_id) for item in current.items}
        targets = {path_key(item.path): (nodes[item.path], item.title)
                   for item in current.items if item.kind == "page" and nodes[item.path] is not None}
        sources = {source.node.path: source for source in prepared.package.entries}
        resolved_tags = dict(current.tags)
        created = []
        for item in current.items:
            if not item.creates:
                continue
            identifier = nodes[item.path]
            parent_id = nodes[item.parent] if item.parent else prepared.destination_id
            session.add(WorkspaceNodeRow(id=identifier, workspace_id=workspace_id, parent_id=parent_id,
                                         kind=item.kind, title=item.title, current_revision=1 if item.kind == "page" else None))
            session.flush()
            created.append({"id": identifier, "kind": item.kind, "title": item.title, "path": item.path})
            session.add(ImportSourceRow(workspace_id=workspace_id, destination=_destination_key(prepared.destination_id),
                                        path_hash=_digest(item.path), content_hash=sources[item.path].digest, node_id=identifier))
        for item in current.items:
            if not item.creates or item.kind != "page":
                continue
            page_id = nodes[item.path]
            blocks, _ = rewrite_body(prepared.documents[item.path], item.path, targets)
            session.add(PageRevisionRow(page_id=page_id, revision=1, blocks=blocks))
            session.add_all(PageLinkRow(workspace_id=workspace_id, source_page_id=page_id, target_page_id=target_id)
                            for target_id in page_link_counts(blocks))
            session.flush()
            from .retrieval_intent import record_page_intent
            record_page_intent(session, workspace_id, page_id, title=item.title, revision=1, blocks=blocks)
            source = sources[item.path]
            for tag in source.tags:
                tag_id = resolved_tags[tag.key]
                if tag_id is None:
                    tag_id = resolved_tags[tag.key] = uuid4()
                    session.add(WorkspaceTagRow(id=tag_id, workspace_id=workspace_id, name=tag.name, name_key=tag.key))
                    session.flush()
                session.add(PageTagRow(workspace_id=workspace_id, page_id=page_id, tag_id=tag_id))
        return {**current.summary(), "created": created}
