"""Application services for Context configuration, frozen manifests and exact reads."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import wraps
from hashlib import sha256
import json
import time
from typing import Any, Iterator, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, delete, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from .context_domain import (
    ContextBudget, ContextBudgetExceeded, ContextBudgetUnavailable, ContextConfig, ContextCreate,
    ContextOverrides, ContextSnapshotValue,
    FocusMembership, FocusSelector, FreshnessChange, FreshnessReport, FrozenRunSnapshot,
    PageRevisionRef, RefreshPreview, ScopeMembership, SearchMode, SearchPolicy,
    SourceSelector, TransientSource,
)
from .context_models import (
    ContextCurrentSnapshotRow, ContextFocusSourceRow, ContextRow, ContextScopeSourceRow,
    ContextSearchPolicyRow, ContextSnapshotFocusRow, ContextSnapshotPageRow,
    ContextSnapshotRow, ContextSnapshotScopePageRow,
)
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .workspaces import select_owned_workspace
from .agent_runtime.contracts import ActorIdentity, FrozenPageRevision


class ContextNotFound(Exception):
    pass


class ContextVersionConflict(Exception):
    pass


class SourceUnavailable(Exception):
    """Generic unavailable result: does not disclose why a source cannot be read."""


class SelectorInvalid(Exception):
    def __init__(self, selector_ids: tuple[UUID, ...]):
        self.selector_ids = selector_ids


class FocusModeConflict(Exception):
    def __init__(self, page_id: UUID, folder_ids: tuple[UUID, ...]):
        self.page_id = page_id
        self.folder_ids = folder_ids


class PreviewChanged(Exception):
    def __init__(self, preview: RefreshPreview):
        self.preview = preview


class ContextConsistencyUnavailable(Exception):
    """A consistent read/write could not be completed within its bounded retry budget."""


class ContextSnapshotConfigurationIncomplete(Exception):
    """The selected legacy Snapshot cannot provide a complete frozen Run configuration."""


def _retry_consistency(operation):
    """Retry one complete consistency operation for serialization/deadlock/busy errors only."""
    @wraps(operation)
    def wrapped(*args, **kwargs):
        for attempt in range(2):
            try:
                return operation(*args, **kwargs)
            except (DBAPIError, OperationalError) as error:
                original = getattr(error, "orig", error)
                sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
                sqlite_code = getattr(original, "sqlite_errorcode", None)
                message = str(original).lower()
                retryable = sqlstate in {"40001", "40P01"} or sqlite_code in {5, 6} or "database is locked" in message
                if not retryable:
                    raise
                if attempt:
                    raise ContextConsistencyUnavailable from error
                time.sleep(0.025)
        raise AssertionError("unreachable")
    return wrapped


class ContextView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    name: str
    goal: str
    instructions: str
    config_version: int
    focus: tuple[FocusSelector, ...]
    policies: tuple[SearchPolicy, ...]
    current_snapshot_id: UUID | None = None
    freshness: FreshnessReport


from .source_access import FrozenPageContent, SourceUnavailable as SourceAccessUnavailable, read_exact_revisions_in_uow


class SourceUnavailable(SourceAccessUnavailable):
    """Compatibility exception for the retired Context API boundary."""


class ContextAssembly(BaseModel):
    model_config = ConfigDict(frozen=True)

    full_sources: tuple[FrozenPageContent, ...]
    on_demand_page_ids: tuple[UUID, ...]
    budget: ContextBudget


class TokenEstimator(Protocol):
    estimator_id: str
    trusted: bool

    def count_tokens(self, text: str) -> int: ...


class _Resolved(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    pages: dict[UUID, PageRevisionRef]
    focus: dict[UUID, str]
    scopes: dict[str, set[UUID]]
    policies: tuple[SearchPolicy, ...]
    unresolved: tuple[UUID, ...] = ()


DEFAULT_POLICIES = (
    SearchPolicy(mode_id="research", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True),
    SearchPolicy(mode_id="editing", scope_mode="workspace", keyword_enabled=True, semantic_enabled=False),
    SearchPolicy(mode_id="curator", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True),
)


def _fingerprint(data: dict[str, Any]) -> str:
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ContextApplicationService:
    def __init__(self, engine: Engine):
        self.engine = engine

    @contextmanager
    def _uow(self, owner_id: UUID, workspace_id: UUID, *, consistent: bool = False,
             write: bool = False, context_id: UUID | None = None,
             lock_context: bool = False) -> Iterator[Session]:
        connection = self.engine.connect()
        if consistent and self.engine.dialect.name == "postgresql":
            connection = connection.execution_options(isolation_level="REPEATABLE READ")
        session = Session(bind=connection, expire_on_commit=False)
        try:
            session.begin()
            if (consistent or write) and self.engine.dialect.name == "sqlite":
                # This must be the first database statement in the Unit of Work.
                session.execute(text("BEGIN IMMEDIATE"))
            workspace_query = select_owned_workspace(owner_id, workspace_id)
            if consistent and self.engine.dialect.name == "postgresql":
                workspace_query = workspace_query.with_for_update(read=True)
            elif write:
                workspace_query = workspace_query.with_for_update()
            workspace = session.scalar(workspace_query)
            if workspace is None:
                raise ContextNotFound
            if context_id is not None:
                query = select(ContextRow).where(
                    ContextRow.id == context_id, ContextRow.workspace_id == workspace_id,
                )
                if lock_context:
                    query = query.with_for_update()
                context = session.scalar(query)
                if context is None:
                    raise ContextNotFound
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()
            connection.close()

    @staticmethod
    def _config(session: Session, context: ContextRow) -> ContextConfig:
        focus = tuple(FocusSelector(
            node_id=row.node_id, kind=row.kind, injection_mode=row.injection_mode,
        ) for row in session.scalars(select(ContextFocusSourceRow).where(
            ContextFocusSourceRow.workspace_id == context.workspace_id,
            ContextFocusSourceRow.context_id == context.id,
        ).order_by(ContextFocusSourceRow.node_id)))
        policies: list[SearchPolicy] = []
        rows = session.scalars(select(ContextSearchPolicyRow).where(
            ContextSearchPolicyRow.workspace_id == context.workspace_id,
            ContextSearchPolicyRow.context_id == context.id,
        ).order_by(ContextSearchPolicyRow.mode_id)).all()
        for row in rows:
            selectors = tuple(SourceSelector(node_id=s.node_id, kind=s.kind) for s in session.scalars(
                select(ContextScopeSourceRow).where(
                    ContextScopeSourceRow.workspace_id == context.workspace_id,
                    ContextScopeSourceRow.context_id == context.id,
                    ContextScopeSourceRow.mode_id == row.mode_id,
                ).order_by(ContextScopeSourceRow.node_id)
            ))
            policies.append(SearchPolicy(
                mode_id=row.mode_id, scope_mode=row.scope_mode,
                keyword_enabled=row.keyword_enabled, semantic_enabled=row.semantic_enabled,
                selectors=selectors,
            ))
        return ContextConfig(name=context.name, goal=context.goal, instructions=context.instructions,
                             focus=focus, policies=tuple(policies))

    @staticmethod
    def _snapshot_view(session: Session, context: ContextRow) -> ContextSnapshotValue | None:
        current = session.get(ContextCurrentSnapshotRow, context.id)
        if current is None:
            return None
        row = session.get(ContextSnapshotRow, current.snapshot_id)
        if row is None:
            return None
        pages = tuple(PageRevisionRef(
            page_id=item.page_id, revision_id=item.revision_id,
            revision_number=item.revision_number, title_snapshot=item.title_snapshot,
        ) for item in session.scalars(select(ContextSnapshotPageRow).where(
            ContextSnapshotPageRow.snapshot_id == row.id,
        ).order_by(ContextSnapshotPageRow.page_id)))
        focus = tuple(FocusMembership(page_id=item.page_id, injection_mode=item.injection_mode)
                      for item in session.scalars(select(ContextSnapshotFocusRow).where(
                          ContextSnapshotFocusRow.snapshot_id == row.id,
                      ).order_by(ContextSnapshotFocusRow.page_id)))
        scopes: list[ScopeMembership] = []
        for mode in ("research", "editing", "curator"):
            ids = tuple(session.scalars(select(ContextSnapshotScopePageRow.page_id).where(
                ContextSnapshotScopePageRow.snapshot_id == row.id,
                ContextSnapshotScopePageRow.mode_id == mode,
            ).order_by(ContextSnapshotScopePageRow.page_id)))
            scopes.append(ScopeMembership(mode_id=mode, page_ids=ids))
        policies = tuple(SearchPolicy.model_validate(item) for item in row.policies.get("items", []))
        return ContextSnapshotValue(
            id=row.id, context_id=row.context_id, workspace_id=row.workspace_id,
            config_version=row.config_version, fingerprint=row.fingerprint, created_at=row.created_at,
            schema_version=row.schema_version, goal=row.goal_snapshot, instructions=row.instructions_snapshot,
            pages=pages, focus=focus, scopes=tuple(scopes), policies=policies,
        )

    def list_contexts(self, owner_id: UUID, workspace_id: UUID) -> list[ContextView]:
        with self._uow(owner_id, workspace_id, consistent=True) as session:
            rows = session.scalars(select(ContextRow).where(ContextRow.workspace_id == workspace_id)
                                   .order_by(ContextRow.created_at, ContextRow.id)).all()
            return [self._view(session, row) for row in rows]

    def get_context(self, owner_id: UUID, workspace_id: UUID, context_id: UUID) -> ContextView:
        with self._uow(owner_id, workspace_id, consistent=True, context_id=context_id) as session:
            return self._view(session, session.get_one(ContextRow, context_id))

    def create_context(self, owner_id: UUID, workspace_id: UUID, command: ContextCreate) -> ContextView:
        with self._uow(owner_id, workspace_id, write=True) as session:
            row = ContextRow(
                id=uuid4(), workspace_id=workspace_id, name=command.name.strip(),
                goal=command.goal, instructions=command.instructions, config_version=1,
            )
            session.add(row)
            session.flush()
            self._replace_config(session, row, ContextConfig(
                name=row.name, goal=row.goal, instructions=row.instructions, focus=(), policies=DEFAULT_POLICIES,
            ))
            return self._view(session, row)

    def update_context(self, owner_id: UUID, workspace_id: UUID, context_id: UUID,
                       expected_config_version: int, config: ContextConfig) -> ContextView:
        with self._uow(owner_id, workspace_id, write=True, context_id=context_id, lock_context=True) as session:
            row = session.get_one(ContextRow, context_id)
            if row.config_version != expected_config_version:
                raise ContextVersionConflict
            self._validate_selector_rows(session, workspace_id, (*config.focus, *(s for p in config.policies for s in p.selectors)))
            row.name = config.name.strip()
            row.goal = config.goal
            row.instructions = config.instructions
            row.config_version += 1
            row.updated_at = datetime.now(UTC)
            self._replace_config(session, row, config)
            session.flush()
            return self._view(session, row)

    def _replace_config(self, session: Session, context: ContextRow, config: ContextConfig) -> None:
        session.execute(delete(ContextFocusSourceRow).where(ContextFocusSourceRow.context_id == context.id))
        session.execute(delete(ContextSearchPolicyRow).where(ContextSearchPolicyRow.context_id == context.id))
        session.flush()
        session.add_all(ContextFocusSourceRow(
            workspace_id=context.workspace_id, context_id=context.id, node_id=item.node_id,
            kind=item.kind, injection_mode=item.injection_mode,
        ) for item in config.focus)
        for policy in config.policies:
            session.add(ContextSearchPolicyRow(
                workspace_id=context.workspace_id, context_id=context.id, mode_id=policy.mode_id,
                scope_mode=policy.scope_mode, keyword_enabled=policy.keyword_enabled,
                semantic_enabled=policy.semantic_enabled,
            ))
            session.flush()
            session.add_all(ContextScopeSourceRow(
                workspace_id=context.workspace_id, context_id=context.id, mode_id=policy.mode_id,
                node_id=selector.node_id, kind=selector.kind,
            ) for selector in policy.selectors)

    @staticmethod
    def _validate_selector_rows(session: Session, workspace_id: UUID, selectors: tuple[SourceSelector, ...]) -> None:
        if not selectors:
            return
        rows = session.scalars(select(WorkspaceNodeRow).where(
            active_nodes(workspace_id), WorkspaceNodeRow.id.in_({s.node_id for s in selectors}),
        )).all()
        valid = {row.id: row.kind for row in rows}
        invalid = tuple(s.node_id for s in selectors if valid.get(s.node_id) != s.kind)
        if invalid:
            raise SelectorInvalid(invalid)

    def _view(self, session: Session, context: ContextRow) -> ContextView:
        current = session.get(ContextCurrentSnapshotRow, context.id)
        snapshot_id = current.snapshot_id if current else None
        config = self._config(session, context)
        if current is None:
            freshness = FreshnessReport(status="stale", changes=(FreshnessChange(category="config"),))
        else:
            try:
                resolved = self._resolve(session, context)
                fingerprint = _fingerprint(self._fingerprint_data(context, resolved))
                snapshot = self._snapshot_view(session, context)
                if snapshot and snapshot.configuration_complete and snapshot.fingerprint == fingerprint:
                    freshness = FreshnessReport(status="fresh", snapshot_id=current.snapshot_id)
                else:
                    freshness = self._diff(snapshot, resolved, context.config_version, current.snapshot_id)
            except SelectorInvalid as error:
                freshness = FreshnessReport(
                    status="unavailable", snapshot_id=current.snapshot_id,
                    changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.selector_ids),),
                    issue="source_unavailable", issue_selector_ids=error.selector_ids,
                )
            except FocusModeConflict as error:
                freshness = FreshnessReport(
                    status="unavailable", snapshot_id=current.snapshot_id,
                    changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.folder_ids),),
                    issue="focus_mode_conflict", issue_page_id=error.page_id,
                    issue_selector_ids=error.folder_ids,
                )
        return ContextView(
            id=context.id, workspace_id=context.workspace_id, name=context.name, goal=context.goal,
            instructions=context.instructions, config_version=context.config_version,
            focus=config.focus, policies=config.policies, current_snapshot_id=snapshot_id,
            freshness=freshness,
        )

    def _resolve(self, session: Session, context: ContextRow) -> _Resolved:
        config = self._config(session, context)
        selectors: list[SourceSelector] = [*config.focus]
        selectors.extend(selector for policy in config.policies for selector in policy.selectors)
        self._validate_selector_rows(session, context.workspace_id, tuple(selectors))
        nodes = session.scalars(select(WorkspaceNodeRow).where(
            active_nodes(context.workspace_id),
        ).order_by(WorkspaceNodeRow.id)).all()
        by_id = {node.id: node for node in nodes}
        children: dict[UUID | None, list[WorkspaceNodeRow]] = {}
        for node in nodes:
            children.setdefault(node.parent_id, []).append(node)

        def expand(selector: SourceSelector) -> set[UUID]:
            root = by_id.get(selector.node_id)
            if root is None or root.kind != selector.kind:
                raise SelectorInvalid((selector.node_id,))
            if root.kind == "page":
                return {root.id}
            found: set[UUID] = set()
            stack = list(children.get(root.id, ()))
            while stack:
                node = stack.pop()
                if node.kind == "page":
                    found.add(node.id)
                stack.extend(children.get(node.id, ()))
            return found

        page_rows = session.execute(
            select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow,
                and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                     PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
            ).where(active_nodes(context.workspace_id), WorkspaceNodeRow.kind == "page")
        ).all()
        refs = {node.id: PageRevisionRef(
            page_id=node.id, revision_id=revision.revision_id, revision_number=revision.revision,
            title_snapshot=node.title,
        ) for node, revision in page_rows}

        explicit_page_modes = {item.node_id: item.injection_mode for item in config.focus if item.kind == "page"}
        inherited: dict[UUID, list[tuple[UUID, str]]] = {}
        for item in config.focus:
            if item.kind != "folder":
                continue
            for page_id in expand(item):
                inherited.setdefault(page_id, []).append((item.node_id, item.injection_mode))
        focus: dict[UUID, str] = dict(explicit_page_modes)
        for page_id, modes in inherited.items():
            unique = {mode for _, mode in modes}
            if page_id not in explicit_page_modes and len(unique) > 1:
                raise FocusModeConflict(page_id, tuple(sorted(node_id for node_id, _ in modes)))
            focus.setdefault(page_id, modes[0][1])

        policies = {item.mode_id: item for item in config.policies}
        scopes: dict[str, set[UUID]] = {}
        all_active_page_ids = set(refs)
        for mode in ("research", "editing", "curator"):
            policy = policies.get(mode)
            if policy is None or policy.scope_mode == "disabled":
                scopes[mode] = set()
            elif policy.scope_mode == "workspace":
                scopes[mode] = set(all_active_page_ids)
            elif policy.scope_mode == "focus":
                scopes[mode] = set(focus)
            else:
                allowed: set[UUID] = set()
                for selector in policy.selectors:
                    allowed.update(expand(selector))
                scopes[mode] = allowed
        union = set(focus)
        for ids in scopes.values():
            union.update(ids)
        missing = union - refs.keys()
        if missing:
            raise SelectorInvalid(tuple(sorted(missing)))
        return _Resolved(pages={node_id: refs[node_id] for node_id in sorted(union)},
                         focus=focus, scopes=scopes,
                         policies=tuple(policies[k] for k in sorted(policies)))

    @staticmethod
    def _fingerprint_data(context: ContextRow, resolved: _Resolved) -> dict[str, Any]:
        return {
            "schema_version": 2,
            "config_version": context.config_version,
            "goal": context.goal,
            "instructions": context.instructions,
            "pages": [ref.model_dump(mode="json") for ref in resolved.pages.values()],
            "focus": [[str(page_id), mode] for page_id, mode in sorted(resolved.focus.items())],
            "scopes": [[mode, [str(page_id) for page_id in sorted(ids)]]
                       for mode, ids in sorted(resolved.scopes.items())],
            "policies": [item.model_dump(mode="json") for item in resolved.policies],
        }

    @_retry_consistency
    def freshness(self, owner_id: UUID, workspace_id: UUID, context_id: UUID) -> FreshnessReport:
        with self._uow(owner_id, workspace_id, consistent=True, context_id=context_id) as session:
            context = session.get_one(ContextRow, context_id)
            current = session.get(ContextCurrentSnapshotRow, context_id)
            try:
                resolved = self._resolve(session, context)
            except SelectorInvalid as error:
                return FreshnessReport(status="unavailable", snapshot_id=current.snapshot_id if current else None,
                                       changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.selector_ids),),
                                       issue="source_unavailable", issue_selector_ids=error.selector_ids)
            except FocusModeConflict as error:
                return FreshnessReport(
                    status="unavailable", snapshot_id=current.snapshot_id if current else None,
                    changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.folder_ids),),
                    issue="focus_mode_conflict", issue_page_id=error.page_id,
                    issue_selector_ids=error.folder_ids,
                )
            fingerprint = _fingerprint(self._fingerprint_data(context, resolved))
            if current is None:
                return FreshnessReport(status="stale", changes=(FreshnessChange(category="config"),))
            old = self._snapshot_view(session, context)
            if old and old.configuration_complete and old.fingerprint == fingerprint:
                return FreshnessReport(status="fresh", snapshot_id=current.snapshot_id)
            return self._diff(old, resolved, context.config_version, current.snapshot_id if current else None)

    @_retry_consistency
    def preview_refresh(self, owner_id: UUID, workspace_id: UUID, context_id: UUID) -> RefreshPreview:
        with self._uow(owner_id, workspace_id, consistent=True, context_id=context_id) as session:
            context = session.get_one(ContextRow, context_id)
            current = session.get(ContextCurrentSnapshotRow, context_id)
            try:
                resolved = self._resolve(session, context)
            except SelectorInvalid as error:
                return RefreshPreview(status="unavailable", snapshot_id=current.snapshot_id if current else None,
                                      expected_config_version=context.config_version,
                                      changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.selector_ids),),
                                      issue="source_unavailable", issue_selector_ids=error.selector_ids)
            except FocusModeConflict as error:
                return RefreshPreview(
                    status="unavailable", snapshot_id=current.snapshot_id if current else None,
                    expected_config_version=context.config_version,
                    changes=(FreshnessChange(category="unavailable", unavailable_selectors=error.folder_ids),),
                    issue="focus_mode_conflict", issue_page_id=error.page_id,
                    issue_selector_ids=error.folder_ids,
                )
            fingerprint = _fingerprint(self._fingerprint_data(context, resolved))
            report = self._diff(self._snapshot_view(session, context), resolved, context.config_version,
                                current.snapshot_id if current else None)
            return RefreshPreview(status=report.status, changes=report.changes, snapshot_id=report.snapshot_id,
                                  expected_config_version=context.config_version, fingerprint=fingerprint)

    @staticmethod
    def _diff(old: ContextSnapshotValue | None, new: _Resolved, config_version: int,
              snapshot_id: UUID | None) -> FreshnessReport:
        changes: list[FreshnessChange] = []
        if old is None or old.config_version != config_version or not old.configuration_complete:
            changes.append(FreshnessChange(category="config"))
        old_refs = {p.page_id: p.revision_id for p in old.pages} if old else {}
        new_refs = {k: v.revision_id for k, v in new.pages.items()}
        old_focus = {item.page_id: item.injection_mode for item in old.focus} if old else {}
        if old is None or old_focus != new.focus or {k: old_refs.get(k) for k in old_focus} != {k: new_refs.get(k) for k in new.focus}:
            changes.append(FreshnessChange(
                category="focus",
                added_page_ids=tuple(sorted(set(new.focus) - set(old_focus))),
                removed_page_ids=tuple(sorted(set(old_focus) - set(new.focus))),
                changed_page_ids=tuple(sorted(k for k in set(new.focus) & set(old_focus)
                                              if new.focus[k] != old_focus[k] or new_refs.get(k) != old_refs.get(k))),
            ))
        old_scopes = {item.mode_id: set(item.page_ids) for item in old.scopes} if old else {}
        for mode, page_ids in sorted(new.scopes.items()):
            previous_ids = old_scopes.get(mode, set())
            changed_revisions = {
                page_id for page_id in page_ids & previous_ids
                if old_refs.get(page_id) != new_refs.get(page_id)
            }
            if old is None or previous_ids != page_ids or changed_revisions:
                changes.append(FreshnessChange(
                    category="scope", mode_id=mode,
                    added_page_ids=tuple(sorted(page_ids - previous_ids)),
                    removed_page_ids=tuple(sorted(previous_ids - page_ids)),
                    changed_page_ids=tuple(sorted(changed_revisions)),
                ))
        return FreshnessReport(
            status="stale" if changes else "fresh", changes=tuple(changes), snapshot_id=snapshot_id,
            issue="snapshot_configuration_missing" if old is not None and not old.configuration_complete else None,
        )

    @_retry_consistency
    def refresh(self, owner_id: UUID, workspace_id: UUID, context_id: UUID,
                expected_config_version: int, preview_fingerprint: str) -> ContextSnapshotValue:
        with self._uow(owner_id, workspace_id, consistent=True, context_id=context_id, lock_context=True) as session:
            context = session.get_one(ContextRow, context_id)
            if context.config_version != expected_config_version:
                raise ContextVersionConflict
            resolved = self._resolve(session, context)
            data = self._fingerprint_data(context, resolved)
            fingerprint = _fingerprint(data)
            if fingerprint != preview_fingerprint:
                current = session.get(ContextCurrentSnapshotRow, context_id)
                report = self._diff(self._snapshot_view(session, context), resolved, context.config_version,
                                    current.snapshot_id if current else None)
                raise PreviewChanged(RefreshPreview(
                    status=report.status, changes=report.changes, snapshot_id=report.snapshot_id,
                    expected_config_version=context.config_version, fingerprint=fingerprint,
                ))
            snapshot = session.scalar(select(ContextSnapshotRow).where(
                ContextSnapshotRow.workspace_id == workspace_id,
                ContextSnapshotRow.context_id == context_id,
                ContextSnapshotRow.fingerprint == fingerprint,
                ContextSnapshotRow.schema_version == 2,
            ))
            if snapshot is None:
                snapshot = ContextSnapshotRow(
                    id=uuid4(), workspace_id=workspace_id, context_id=context_id,
                    config_version=context.config_version, fingerprint=fingerprint,
                    schema_version=2, status="current", goal_snapshot=context.goal,
                    instructions_snapshot=context.instructions,
                    policies={"items": [item.model_dump(mode="json") for item in resolved.policies]},
                )
                session.add(snapshot)
                session.flush()
                session.add_all(ContextSnapshotPageRow(
                    workspace_id=workspace_id, snapshot_id=snapshot.id, page_id=ref.page_id,
                    revision_id=ref.revision_id, revision_number=ref.revision_number,
                    title_snapshot=ref.title_snapshot,
                ) for ref in resolved.pages.values())
                session.flush()
                session.add_all(ContextSnapshotFocusRow(
                    snapshot_id=sid, page_id=page_id, injection_mode=mode,
                ) for page_id, mode in resolved.focus.items() for sid in (snapshot.id,))
                session.add_all(ContextSnapshotScopePageRow(
                    snapshot_id=snapshot.id, mode_id=mode, page_id=page_id,
                ) for mode, page_ids in resolved.scopes.items() for page_id in page_ids)
                session.flush()
            current = session.get(ContextCurrentSnapshotRow, context_id)
            if current is not None and current.snapshot_id != snapshot.id:
                old = session.get(ContextSnapshotRow, current.snapshot_id)
                if old:
                    old.status = "superseded"
                current.snapshot_id = snapshot.id
            elif current is None:
                session.add(ContextCurrentSnapshotRow(
                    workspace_id=workspace_id, context_id=context_id, snapshot_id=snapshot.id,
                ))
            snapshot.status = "current"
            session.flush()
            return self._snapshot_view(session, context)  # type: ignore[return-value]

    @_retry_consistency
    def current_run_snapshot(self, actor: ActorIdentity, context_id: UUID,
                             transient: tuple[TransientSource, ...] = ()) -> FrozenRunSnapshot:
        with self._uow(actor.owner_id, actor.workspace_id, consistent=True, context_id=context_id) as session:
            context = session.get_one(ContextRow, context_id)
            snapshot = self._snapshot_view(session, context)
            if snapshot is None:
                raise SourceUnavailable
            if not snapshot.configuration_complete:
                raise ContextSnapshotConfigurationIncomplete(
                    "已发布 Context 快照缺少冻结的工作目标或工作指令，请显式刷新快照后再运行。"
                )
            return FrozenRunSnapshot(
                snapshot=snapshot, focus=snapshot.focus, scopes=snapshot.scopes,
                policies=snapshot.policies, transient=transient,
            )

    def apply_overrides(self, actor: ActorIdentity, frozen: FrozenRunSnapshot,
                        overrides: ContextOverrides) -> FrozenRunSnapshot:
        """Resolve run-only selectors without writing or mutating shared Context state."""
        if frozen.snapshot.workspace_id != actor.workspace_id:
            raise SourceUnavailable
        selectors = (*overrides.include, *overrides.exclude)
        with self._uow(actor.owner_id, actor.workspace_id, consistent=True) as session:
            if selectors:
                self._validate_selector_rows(session, actor.workspace_id, tuple(selectors))
            nodes = session.scalars(select(WorkspaceNodeRow).where(
                active_nodes(actor.workspace_id),
            ).order_by(WorkspaceNodeRow.id)).all()
            by_id = {node.id: node for node in nodes}
            children: dict[UUID | None, list[WorkspaceNodeRow]] = {}
            for node in nodes:
                children.setdefault(node.parent_id, []).append(node)

            def expand(selector: SourceSelector) -> set[UUID]:
                root = by_id.get(selector.node_id)
                if root is None or root.kind != selector.kind:
                    raise SelectorInvalid((selector.node_id,))
                if root.kind == "page":
                    return {root.id}
                found: set[UUID] = set()
                stack = list(children.get(root.id, ()))
                while stack:
                    node = stack.pop()
                    if node.kind == "page":
                        found.add(node.id)
                    stack.extend(children.get(node.id, ()))
                return found

            all_selectors = (*selectors, *(selector for policy in (overrides.policies or ())
                                            for selector in policy.selectors))
            if all_selectors:
                self._validate_selector_rows(session, actor.workspace_id, all_selectors)
            included = set().union(*(expand(item) for item in overrides.include)) if overrides.include else set()
            excluded = set().union(*(expand(item) for item in overrides.exclude)) if overrides.exclude else set()
            custom_ids = set().union(*(expand(selector) for policy in (overrides.policies or ())
                                       for selector in policy.selectors)) if overrides.policies else set()
            requested = included | custom_ids
            current_rows = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow, and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                                      PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
            ).where(active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id.in_(requested))).all() if requested else []
            current = {page.id: PageRevisionRef(
                page_id=page.id, revision_id=revision.revision_id, revision_number=revision.revision,
                title_snapshot=page.title,
            ) for page, revision in current_rows}
            if set(current) != requested:
                raise SourceUnavailable

            pages = {item.page_id: item for item in frozen.snapshot.pages}
            pages.update({page_id: current[page_id] for page_id in included})
            pages = {page_id: ref for page_id, ref in pages.items() if page_id not in excluded}
            focus = {item.page_id: item.injection_mode for item in frozen.focus if item.page_id in pages}
            focus.update({page_id: "full" for page_id in included if page_id in pages})
            scopes = {item.mode_id: set(item.page_ids) - excluded for item in frozen.scopes}
            policies = {item.mode_id: item for item in frozen.policies}
            for policy in overrides.policies or ():
                policies[policy.mode_id] = policy
                if policy.scope_mode == "disabled":
                    scopes[policy.mode_id] = set()
                elif policy.scope_mode == "focus":
                    scopes[policy.mode_id] = set(focus)
                elif policy.scope_mode == "custom":
                    allowed = set().union(*(expand(item) for item in policy.selectors)) if policy.selectors else set()
                    if not allowed.issubset(pages):
                        raise SourceUnavailable
                    scopes[policy.mode_id] = allowed
                else:
                    # Overrides cannot broaden beyond the frozen manifest plus explicit includes.
                    scopes[policy.mode_id] = set(pages)
            snapshot = frozen.snapshot.model_copy(update={"pages": tuple(pages[key] for key in sorted(pages))})
            from .context_domain import FocusMembership, ScopeMembership
            return FrozenRunSnapshot(
                snapshot=snapshot,
                focus=tuple(FocusMembership(page_id=key, injection_mode=value) for key, value in sorted(focus.items())),
                scopes=tuple(ScopeMembership(mode_id=key, page_ids=tuple(sorted(value))) for key, value in sorted(scopes.items())),
                policies=tuple(policies[key] for key in sorted(policies)),
                transient=(*frozen.transient, *overrides.transient),
            )

    def assemble_focus(self, actor: ActorIdentity, frozen: FrozenRunSnapshot, base_prompt: str,
                       budget: ContextBudget, estimator: TokenEstimator | None) -> ContextAssembly:
        """Build complete full-mode sources or fail before a caller starts an Agent run."""
        if estimator is None or not estimator.trusted or not estimator.estimator_id:
            raise ContextBudgetUnavailable
        if not budget.trusted or budget.estimator_id != estimator.estimator_id:
            raise ContextBudgetUnavailable
        refs = {item.page_id: item for item in frozen.snapshot.pages}
        full_ids = tuple(sorted(item.page_id for item in frozen.focus if item.injection_mode == "full"))
        on_demand = tuple(sorted(item.page_id for item in frozen.focus if item.injection_mode == "on_demand"))
        if not set(full_ids).issubset(refs):
            raise SourceUnavailable
        contents = self.read_exact_revisions(actor, tuple((page_id, refs[page_id].revision_id) for page_id in full_ids))
        rendered = [base_prompt]
        for item in contents:
            rendered.append(refs[item.page_id].title_snapshot)
            rendered.extend(json.dumps(block, ensure_ascii=False, sort_keys=True) for block in item.blocks)
        rendered.extend(source.text for source in frozen.transient)
        estimate = estimator.count_tokens("\n".join(rendered))
        measured = budget.model_copy(update={"estimated_input_tokens": estimate})
        if estimate + measured.reserved_output_tokens > measured.max_input_tokens:
            raise ContextBudgetExceeded(full_ids, measured)
        complete = tuple(item.model_copy(update={"title_snapshot": refs[item.page_id].title_snapshot}) for item in contents)
        return ContextAssembly(full_sources=complete, on_demand_page_ids=on_demand, budget=measured)

    def read_exact_revision(self, actor: ActorIdentity, page_id: UUID, revision_id: UUID) -> FrozenPageContent:
        return self.read_exact_revisions(actor, ((page_id, revision_id),))[0]

    @_retry_consistency
    def read_exact_revisions(self, actor: ActorIdentity,
                             refs: tuple[tuple[UUID, UUID], ...]) -> tuple[FrozenPageContent, ...]:
        if not refs:
            return ()
        if len({page_id for page_id, _ in refs}) != len(refs):
            raise SourceUnavailable
        with self._uow(actor.owner_id, actor.workspace_id, consistent=True) as session:
            return self.read_exact_revisions_in_uow(session, actor, refs)

    @staticmethod
    def read_exact_revisions_in_uow(session: Session, actor: ActorIdentity,
                                    refs: tuple[tuple[UUID, UUID], ...]) -> tuple[FrozenPageContent, ...]:
        """Compatibility wrapper; active Runtime uses the Knowledge source-access port."""
        try:
            return read_exact_revisions_in_uow(session, actor, refs)
        except SourceAccessUnavailable as error:
            raise SourceUnavailable from error

    @_retry_consistency
    def read_context_revisions(self, owner_id: UUID, workspace_id: UUID, context_id: UUID,
                               refs: tuple[tuple[UUID, UUID], ...]) -> tuple[FrozenPageContent, ...]:
        if not refs or len({page_id for page_id, _ in refs}) != len(refs):
            raise SourceUnavailable
        with self._uow(owner_id, workspace_id, consistent=True, context_id=context_id) as session:
            context = session.get_one(ContextRow, context_id)
            snapshot = self._snapshot_view(session, context)
            if snapshot is None:
                raise SourceUnavailable
            allowed = {page.page_id: page.revision_id for page in snapshot.pages}
            if any(allowed.get(page_id) != revision_id for page_id, revision_id in refs):
                raise SourceUnavailable
            found: list[FrozenPageContent] = []
            for page_id, revision_id in refs:
                row = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                    PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
                ).where(
                    active_nodes(workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id == page_id, PageRevisionRow.revision_id == revision_id,
                )).one_or_none()
                if row is None:
                    raise SourceUnavailable
                page, revision = row
                frozen_title = next(ref.title_snapshot for ref in snapshot.pages if ref.page_id == page_id)
                found.append(FrozenPageContent(
                    page_id=page_id, revision_id=revision_id, revision_number=revision.revision,
                    title_snapshot=frozen_title, blocks=tuple(revision.blocks),
                ))
            return tuple(found)

    @_retry_consistency
    def scope_resolver(self, actor: ActorIdentity, selectors: tuple[SourceSelector, ...]) -> tuple[PageRevisionRef, ...]:
        with self._uow(actor.owner_id, actor.workspace_id, consistent=True) as session:
            # Resolve selectors using the same tree rules without persisting a Context.
            nodes = session.scalars(select(WorkspaceNodeRow).where(active_nodes(actor.workspace_id))).all()
            by_id = {node.id: node for node in nodes}
            child_map: dict[UUID | None, list[WorkspaceNodeRow]] = {}
            for node in nodes:
                child_map.setdefault(node.parent_id, []).append(node)
            ids: set[UUID] = set()
            for selector in selectors:
                root = by_id.get(selector.node_id)
                if root is None or root.kind != selector.kind:
                    raise SelectorInvalid((selector.node_id,))
                if selector.kind == "page":
                    ids.add(root.id)
                else:
                    stack = list(child_map.get(root.id, ()))
                    while stack:
                        item = stack.pop()
                        if item.kind == "page":
                            ids.add(item.id)
                        stack.extend(child_map.get(item.id, ()))
            rows = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow, and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                                      PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
            ).where(active_nodes(actor.workspace_id), WorkspaceNodeRow.id.in_(ids))).all()
            return tuple(PageRevisionRef(
                page_id=node.id, revision_id=revision.revision_id,
                revision_number=revision.revision, title_snapshot=node.title,
            ) for node, revision in rows)


# Narrow interface consumed by a later Agent Tool Gateway. CTX-01 does not register tools.
@dataclass(frozen=True)
class RetrievalBoundary:
    service: ContextApplicationService

    @_retry_consistency
    def authorize_search_scope(self, actor: ActorIdentity, frozen: FrozenRunSnapshot,
                               mode_id: str) -> tuple[UUID, ...]:
        """Return a server-derived current-only allowlist or fail closed before RET-01 is called."""
        if actor.workspace_id != frozen.snapshot.workspace_id or mode_id not in {"research", "editing", "curator"}:
            raise SourceUnavailable
        scopes = {scope.mode_id: set(scope.page_ids) for scope in frozen.scopes}
        allowed = scopes.get(mode_id)
        if allowed is None or not allowed:
            return ()
        expected = {page.page_id: page.revision_id for page in frozen.snapshot.pages}
        if not allowed.issubset(expected):
            raise SourceUnavailable
        with self.service._uow(actor.owner_id, actor.workspace_id, consistent=True) as session:
            current: dict[UUID, UUID] = {}
            rows = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                PageRevisionRow, and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                                      PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
            ).where(active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                    WorkspaceNodeRow.id.in_(allowed))).all()
            current = {page.id: revision.revision_id for page, revision in rows}
            if set(current) != allowed or any(current[page_id] != expected[page_id] for page_id in allowed):
                raise SourceUnavailable
            return tuple(sorted(allowed))

    @_retry_consistency
    def validate_current_candidates(self, actor: ActorIdentity, frozen: FrozenRunSnapshot,
                                    candidates: tuple[dict[str, Any], ...], *,
                                    allowed_page_ids: tuple[UUID, ...] | None = None) -> tuple[dict[str, Any], ...]:
        if actor.workspace_id != frozen.snapshot.workspace_id:
            raise SourceUnavailable
        expected = {page.page_id: page.revision_id for page in frozen.snapshot.pages}
        expected_numbers = {page.page_id: page.revision_number for page in frozen.snapshot.pages}
        allowed = set(allowed_page_ids or ())
        if not candidates:
            return ()
        with self.service._uow(actor.owner_id, actor.workspace_id, consistent=True) as session:
            current: dict[UUID, UUID] = {}
            try:
                candidate_ids = {UUID(str(item["page_id"])) for item in candidates}
            except (KeyError, TypeError, ValueError):
                raise SourceUnavailable from None
            if not allowed or not candidate_ids.issubset(allowed) or not candidate_ids.issubset(expected):
                raise SourceUnavailable
            for page_id in candidate_ids:
                row = session.execute(select(WorkspaceNodeRow, PageRevisionRow).join(
                    PageRevisionRow, and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                                          PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
                ).where(active_nodes(actor.workspace_id), WorkspaceNodeRow.kind == "page",
                        WorkspaceNodeRow.id == page_id)).one_or_none()
                if row is None:
                    raise SourceUnavailable
                current[page_id] = row[1].revision_id
            for page_id, revision_id in current.items():
                if expected.get(page_id) != revision_id:
                    raise SourceUnavailable
                for candidate in candidates:
                    try:
                        candidate_page_id = UUID(str(candidate["page_id"]))
                    except (KeyError, TypeError, ValueError):
                        raise SourceUnavailable from None
                    if candidate_page_id != page_id:
                        continue
                    if candidate.get("revision") != expected_numbers[page_id]:
                        raise SourceUnavailable
                    sources = candidate.get("sources", [])
                    if not isinstance(sources, (list, tuple)):
                        raise SourceUnavailable
                    for source in sources:
                        try:
                            if UUID(str(source["page_id"])) != page_id or source.get("revision") != expected_numbers[page_id]:
                                raise SourceUnavailable
                        except (KeyError, TypeError, ValueError):
                            raise SourceUnavailable from None
            return candidates
