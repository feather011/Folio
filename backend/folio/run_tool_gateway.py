"""Narrow fenced access to Knowledge for one frozen Run."""

from uuid import UUID
from hashlib import sha256

from sqlalchemy import select

from .agent_runtime.contracts import ActorIdentity
from .agent_runtime.source_ledger import SourceLedger
from .curator_inspection import CuratorInspectionService
from .curator_domain import CuratorComparisonPage
from .evidence_domain import EvidenceSpan
from .source_access import SourceUnavailable, read_exact_revisions_in_uow
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .page_search import directory_path
from .retrieval_api import RetrievalRequest, _literal_fallback, _ready_generations, _resolve_scope, _search
from .retrieval_config import profile_from_environment
from .retrieval_embedding import OllamaEmbeddingProvider
from .run_service import RunAdmissionService
from .session_models import RunInputSnapshotRow


class InvalidCurationDestination(ValueError):
    """An unrecognized or ambiguous destination can be corrected by the model."""


class RunToolGateway:
    def __init__(self, runs: RunAdmissionService, *, embedding_provider_factory=OllamaEmbeddingProvider):
        self.runs = runs
        self.embedding_provider_factory = embedding_provider_factory

    @staticmethod
    def _permitted(row) -> set[str]:
        focus = {item["page_id"] for item in row.search_policy.get("focus", [])}
        scopes = {item["mode_id"]: set(item["page_ids"]) for item in row.search_policy.get("scopes", [])}
        return focus | scopes.get(row.selected_mode_id, set())

    def browse(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
               run_id: UUID, *, fence: int):
        """List only authorized frozen Pages, with their current tree path."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            sources = {item["page_id"]: item for item in row.frozen_sources}
            allowed = self._permitted(row) & sources.keys()
            nodes = db.scalars(select(WorkspaceNodeRow).where(active_nodes(actor.workspace_id))).all()
            by_id = {node.id: (node.parent_id, node.title) for node in nodes}
            return tuple({"page_id": node.id, "revision_id": UUID(sources[str(node.id)]["revision_id"]),
                          "title": node.title,
                          "path": directory_path(node.id, by_id)}
                         for node in nodes if node.kind == "page" and str(node.id) in allowed)

    def inspect_knowledge(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                          run_id: UUID, *, fence: int):
        """Inspect the frozen authorized Page set in bounded batches, without body disclosure."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            if row.selected_mode_id != "curator" or "inspect_knowledge" not in row.capability_ids:
                raise PermissionError("Curator inspection is not enabled for this Run.")
            return CuratorInspectionService().inspect_in_uow(
                db, workspace_id=actor.workspace_id, frozen_sources=row.frozen_sources,
                # Curator inspection consumes the immutable Run scope itself.
                # Search may be disabled independently; that must not erase the
                # frozen Workspace/@ scope used by this non-search read capability.
                permitted_page_ids={item["page_id"] for item in row.frozen_sources},
            )

    def browse_curator_folders(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                               run_id: UUID, *, fence: int):
        """Return only active folders captured within this Curator Run's scope."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            if row.selected_mode_id != "curator" or "browse_knowledge_tree" not in row.capability_ids:
                raise PermissionError("Curator tree browsing is not enabled for this Run.")
            frozen_ids = {UUID(item) for item in row.search_policy.get("curator_folder_ids", [])}
            nodes = db.scalars(select(WorkspaceNodeRow).where(active_nodes(actor.workspace_id))).all()
            tree = {node.id: (node.parent_id, node.title) for node in nodes}
            return tuple({"folder_id": node.id, "title": node.title, "path": directory_path(node.id, tree)}
                         for node in nodes if node.kind == "folder" and node.id in frozen_ids)

    def compare_pages(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                      run_id: UUID, *, fence: int, page_ids: tuple[UUID, ...]):
        """Read a small set of current, exact frozen revisions inside one Workspace UoW."""
        if not 2 <= len(page_ids) <= 5 or len(set(page_ids)) != len(page_ids):
            raise ValueError("比较需要 2 到 5 个不同页面。")
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            if row.selected_mode_id != "curator" or "compare_pages" not in row.capability_ids:
                raise PermissionError("Curator 页面比较未启用。")
            frozen = {item["page_id"]: item for item in row.frozen_sources}
            if any(str(page_id) not in frozen for page_id in page_ids):
                raise PermissionError("比较页面必须属于本次冻结的授权范围。")
            nodes = {node.id: node for node in db.scalars(select(WorkspaceNodeRow).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id.in_(page_ids),
            )).all()}
            if set(nodes) != set(page_ids):
                raise SourceUnavailable
            refs = tuple((page_id, UUID(frozen[str(page_id)]["revision_id"])) for page_id in page_ids)
            exact = read_exact_revisions_in_uow(db, actor, refs)
            if any(nodes[item.page_id].current_revision != item.revision_number for item in exact):
                raise SourceUnavailable
            tree_nodes = {node_id: (parent_id, title) for node_id, parent_id, title in db.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
            ).where(active_nodes(actor.workspace_id)))}
            result = []
            for item in exact:
                excerpt, spans = _comparison_excerpt(item.blocks)
                result.append(CuratorComparisonPage(
                    page_id=item.page_id, revision_id=item.revision_id, revision_number=item.revision_number,
                    title=frozen[str(item.page_id)]["title_snapshot"],
                    path=tuple(directory_path(item.page_id, tree_nodes)), excerpt=excerpt, spans=spans,
                ))
            return tuple(result)

    def verify_folder_target(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                             run_id: UUID, *, fence: int, folder_id: UUID) -> dict:
        """Resolve a proposed Folder in the authenticated Workspace without granting write access."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            if row.selected_mode_id != "curator" or "recommend_organization" not in row.capability_ids:
                raise PermissionError("Curator recommendations are not enabled.")
            folder = db.scalar(select(WorkspaceNodeRow).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.id == folder_id,
                WorkspaceNodeRow.kind == "folder",
            ))
            if folder is None:
                raise SourceUnavailable
            if str(folder.id) not in row.search_policy.get("curator_folder_ids", []):
                raise PermissionError("Folder is outside the frozen Curator scope.")
            tree_nodes = {node_id: (parent_id, title) for node_id, parent_id, title in db.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
            ).where(active_nodes(actor.workspace_id)))}
            return {"folder_id": folder.id, "title": folder.title,
                    "path": [*directory_path(folder.id, tree_nodes), folder.title]}

    def revision_number_for_source(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                                  run_id: UUID, *, fence: int, page_id: UUID, revision_id: UUID) -> int:
        """Return a revision number only for a currently active Page in this frozen Run scope."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            frozen = {item["page_id"]: item for item in row.frozen_sources}
            if str(page_id) not in frozen or frozen[str(page_id)]["revision_id"] != str(revision_id):
                raise SourceUnavailable
            revision = db.scalar(select(PageRevisionRow).join(
                WorkspaceNodeRow, WorkspaceNodeRow.id == PageRevisionRow.page_id,
            ).where(active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id == page_id, WorkspaceNodeRow.current_revision == PageRevisionRow.revision,
                    PageRevisionRow.revision_id == revision_id))
            if revision is None:
                raise SourceUnavailable
            return revision.revision

    def prepare_curation_operation(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                                   run_id: UUID, *, fence: int, action_type: str, target_id: UUID,
                                   value: str | None, present: bool | None) -> dict:
        """Build an authorized operation and server-owned target basis for a review plan."""
        from pydantic import TypeAdapter
        from .knowledge_tree import NodeTitle
        from .workspace_tags import TagName, WorkspaceTagRow, PageTagRow

        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            run = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            if run.selected_mode_id != "curator" or "stage_curation_plan" not in run.capability_ids:
                raise PermissionError("Curator plan staging is not enabled for this Run.")
            frozen_page_ids = {UUID(item["page_id"]) for item in run.frozen_sources}
            node = db.scalar(select(WorkspaceNodeRow).where(
                active_nodes(actor.workspace_id), WorkspaceNodeRow.id == target_id,
            ))
            if node is None or node.kind not in {"page", "folder"}:
                raise SourceUnavailable
            tree_nodes = {node_id: (parent_id, title) for node_id, parent_id, title in db.execute(select(
                WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.title,
            ).where(active_nodes(actor.workspace_id)))}
            authorized_node_ids = set(frozen_page_ids)
            for page_id in frozen_page_ids:
                parent_id = tree_nodes.get(page_id, (None, ""))[0]
                while parent_id is not None and parent_id not in authorized_node_ids:
                    authorized_node_ids.add(parent_id)
                    parent_id = tree_nodes.get(parent_id, (None, ""))[0]
            if node.id not in authorized_node_ids:
                raise PermissionError("Curation target is outside the frozen Run scope.")
            basis = {"kind": node.kind, "title": node.title,
                     "parent_id": str(node.parent_id) if node.parent_id else None,
                     "current_revision": node.current_revision}
            if action_type == "set_tag":
                if node.kind != "page" or not value or present is None:
                    raise ValueError("Tag operation needs an in-scope Page, name, and add/remove choice.")
                name = TagName(name=value)
                tag = db.scalar(select(WorkspaceTagRow).where(
                    WorkspaceTagRow.workspace_id == actor.workspace_id,
                    WorkspaceTagRow.name_key == name.key,
                ))
                basis.update({"tag_id": str(tag.id) if tag else None,
                              "assigned": bool(tag and db.get(PageTagRow, (actor.workspace_id, node.id, tag.id)))})
                operation = {"tag_name": name.name, "present": present}
            elif action_type == "move_node":
                parent_id = None
                if value:
                    try:
                        parent_id = UUID(value)
                    except ValueError:
                        # 名称仅在冻结范围内唯一时解析；重名时必须使用目录 ID。
                        allowed = {UUID(item) for item in run.search_policy.get("curator_folder_ids", [])}
                        matches = [folder_id for folder_id in allowed if folder_id in tree_nodes
                                   and (tree_nodes[folder_id][1] == value.strip()
                                        or " / ".join([*directory_path(folder_id, tree_nodes),
                                                       tree_nodes[folder_id][1]]) == value.strip())]
                        if len(matches) != 1:
                            raise InvalidCurationDestination(
                                "Folder name is ambiguous or unavailable; use an in-scope folder_id."
                            ) from None
                        parent_id = matches[0]
                destination_basis = None
                if parent_id is not None:
                    parent = db.scalar(select(WorkspaceNodeRow).where(
                        active_nodes(actor.workspace_id), WorkspaceNodeRow.id == parent_id,
                        WorkspaceNodeRow.kind == "folder",
                    ))
                    if parent is None or str(parent.id) not in run.search_policy.get("curator_folder_ids", []):
                        raise PermissionError("Destination Folder is outside the frozen Run scope.")
                    destination_basis = {"kind": parent.kind, "title": parent.title,
                                         "parent_id": str(parent.parent_id) if parent.parent_id else None}
                    visited = {node.id}
                    ancestor_id = parent.id
                    while ancestor_id is not None:
                        if ancestor_id in visited:
                            raise ValueError("A node cannot move inside itself or its descendants.")
                        visited.add(ancestor_id)
                        ancestor_id = tree_nodes.get(ancestor_id, (None, ""))[0]
                if parent_id == node.parent_id:
                    raise InvalidCurationDestination("The node is already in the requested folder.")
                operation = {"parent_id": str(parent_id) if parent_id else None}
                basis["destination_basis"] = destination_basis
            elif action_type == "rename_node":
                if not value:
                    raise ValueError("A new node title is required.")
                title = TypeAdapter(NodeTitle).validate_python(value)
                operation = {"title": title}
            else:
                raise ValueError("Unsupported Curator operation.")
            return {"operation": operation, "target_basis": basis}

    def read_page(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                  run_id: UUID, *, fence: int, page_id: UUID):
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            sources = {item["page_id"]: item for item in row.frozen_sources}
            permitted = self._permitted(row)
            source = sources.get(str(page_id))
            if source is not None and str(page_id) in permitted:
                contents = read_exact_revisions_in_uow(db, actor, ((page_id, UUID(source["revision_id"])),))
                return contents[0].model_copy(update={"title_snapshot": source["title_snapshot"]})

            # Editing's target is a separate explicit grant; a read-scope Page is
            # never promoted to a write target by being mentioned or searchable.
            snapshot = db.get(RunInputSnapshotRow, row.run_input_snapshot_id)
            target = snapshot.basis.get("editable_target") if snapshot is not None else None
            if target is None or target.get("page_id") != str(page_id):
                raise SourceUnavailable
            target_revision_id = UUID(target["revision_id"])
            contents = read_exact_revisions_in_uow(db, actor, ((page_id, target_revision_id),))
            return contents[0].model_copy(update={"title_snapshot": target["title_snapshot"]})

    def revalidate_sources(self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                           run_id: UUID, *, fence: int, ledger: SourceLedger) -> None:
        """Recheck every model-visible formal source under the Run/Workspace boundary."""
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            self.runs.validate_ledger_in_uow(db, actor, row, ledger)

    def search(self, actor: ActorIdentity, context_id: UUID, session_id: UUID, run_id: UUID,
               *, fence: int, method: str, query: str, limit: int = 10):
        """Search only the frozen effective scope; embedding runs outside DB transactions."""
        if method not in {"keyword", "semantic"}:
            raise ValueError("Unknown search method.")
        tool_name = "search_keywords" if method == "keyword" else "search_semantic"
        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            policy = row.search_policy["modes"][row.selected_mode_id]
            if (tool_name not in row.capability_ids or policy["scope_mode"] == "disabled"
                    or not policy[f"{method}_enabled"]):
                raise PermissionError("Search capability is disabled for this Run.")
            scopes = {item["mode_id"]: item["page_ids"] for item in row.search_policy["scopes"]}
            allowed = scopes.get(row.selected_mode_id, [])
            data = RetrievalRequest(query=query, page_ids=[UUID(item) for item in allowed], limit=limit)
            frozen = {item["page_id"]: item["revision_id"] for item in row.frozen_sources}
            if any(item not in frozen for item in allowed):
                raise SourceUnavailable
            rows = _resolve_scope(db, actor.owner_id, actor.workspace_id, data)
            self._require_frozen_scope(db, rows, frozen)
            if not rows:
                return {"mode": method, "complete": True, "candidates": []}
            if self.runs.engine.dialect.name == "sqlite":
                if method == "semantic":
                    return {"mode": "semantic_unavailable", "complete": False, "candidates": []}
                response = _literal_fallback(db, actor.workspace_id, rows, query, limit, len(rows), 0)
                return self._serialize_checked(db, response, frozen)

            profile = profile_from_environment("postgresql")
            if method == "semantic" and len(_ready_generations(db, actor.workspace_id, rows, profile)) != len(rows):
                return {"mode": "semantic_unavailable", "complete": False, "candidates": []}

        vector = None
        if method == "semantic":
            # No DB transaction is held during this external model operation.
            vector = self.embedding_provider_factory(profile).embed([data.query])[0]

        with self.runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                     session_id=session_id, write=True) as db:
            row = self.runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                                allowed_states=frozenset({"running"}))
            policy = row.search_policy["modes"][row.selected_mode_id]
            if tool_name not in row.capability_ids or not policy[f"{method}_enabled"]:
                raise PermissionError("Search capability is disabled for this Run.")
            rows = _resolve_scope(db, actor.owner_id, actor.workspace_id, data)
            self._require_frozen_scope(db, rows, frozen)
            response = _search(db, actor.workspace_id, rows, data, profile, vector, method=method)
            return self._serialize_checked(db, response, frozen)

    @staticmethod
    def _require_frozen_scope(db, rows, frozen):
        # Validate every requested Page, including those not returned as candidates.
        # Never reduce a mismatched frozen request to a partly current result set.
        if not rows:
            return
        current = db.execute(select(PageRevisionRow.page_id, PageRevisionRow.revision_id)
            .join(WorkspaceNodeRow, (WorkspaceNodeRow.id == PageRevisionRow.page_id)
                  & (WorkspaceNodeRow.current_revision == PageRevisionRow.revision))
            .where(WorkspaceNodeRow.id.in_([row.id for row in rows]))).all()
        if len(current) != len(rows) or any(frozen.get(str(page)) != str(revision) for page, revision in current):
            raise SourceUnavailable

    @staticmethod
    def _serialize_checked(db, response, frozen):
        result = response.model_dump(mode="json")
        for candidate in response.candidates:
            revision = db.get(PageRevisionRow, (candidate.page_id, candidate.revision))
            if revision is None or frozen.get(str(candidate.page_id)) != str(revision.revision_id):
                raise SourceUnavailable
        for item in result["candidates"]:
            item["revision_id"] = frozen[item["page_id"]]
        return result


def page_text_segment(blocks, offset: int, limit: int = 8000):
    """按 Unicode 码点分页，并保存每个实际文本节点的原始定位。"""
    from .retrieval_chunker import _slots
    slots = []
    def visit(items, parent=()):
        for index, block in enumerate(items):
            if not isinstance(block, dict):
                continue
            path = (*parent, index)
            for text_path, raw in _slots(block.get('content'), ('content',)):
                if raw:
                    slots.append((block['id'], path, text_path, raw))
            visit(block.get('children', []), (*path, 'children'))
    visit(blocks)
    total = sum(len(raw) for _, _, _, raw in slots)
    if offset < 0 or offset >= total:
        raise ValueError('Page segment offset is outside readable text.')
    pieces, spans, position, next_offset = [], [], 0, offset
    for block_id, block_path, text_path, raw in slots:
        end = position + len(raw)
        if end <= offset:
            position = end
            continue
        start = max(0, offset - position)
        available = limit - sum(len(piece) for piece in pieces)
        if available <= 0 or len(spans) >= 32:
            break
        fragment = raw[start:start + available]
        pieces.append(fragment)
        spans.append(EvidenceSpan(block_id=block_id, block_path=block_path, text_path=text_path,
                                  start_cp=start, end_cp=start + len(fragment),
                                  fragment_hash=sha256(fragment.encode('utf-8')).hexdigest()))
        next_offset = position + start + len(fragment)
        position = end
    return ''.join(pieces), tuple(spans), next_offset if next_offset < total else None


def _comparison_excerpt(blocks, limit: int = 1600):
    """复用检索文本坐标，只登记实际出现在比较结果中的原文片段。"""
    from .retrieval_chunker import _slots
    pieces, spans = [], []
    length = 0

    def visit(items, parent=()):
        nonlocal length
        for index, block in enumerate(items):
            if length >= limit or len(spans) >= 32:
                return
            if not isinstance(block, dict):
                continue
            path = (*parent, index)
            for text_path, raw in _slots(block.get('content'), ('content',)):
                if not raw.strip() or length >= limit or len(spans) >= 32:
                    continue
                trimmed = raw.strip()
                start = len(raw) - len(raw.lstrip())
                room = limit - length - (1 if pieces else 0)
                if room <= 0:
                    return
                fragment = trimmed[:room]
                pieces.append(fragment)
                length += len(fragment) + (1 if len(pieces) > 1 else 0)
                spans.append(EvidenceSpan(block_id=block['id'], block_path=path, text_path=text_path,
                    start_cp=start, end_cp=start + len(fragment),
                    fragment_hash=sha256(fragment.encode('utf-8')).hexdigest()))
            visit(block.get('children', []), (*path, 'children'))

    visit(blocks)
    return '\n'.join(pieces), tuple(spans)
