"""Authenticated Session operations and explicit source-freeze service."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
import json
import time
from typing import Iterator
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from .agent_runtime.contracts import ActorIdentity
from .context_domain import (
    ContextSnapshotValue, FrozenRunSnapshot, FocusMembership, PageRevisionRef,
    SearchPolicy, ScopeMembership,
)
from .context_models import (
    ContextCurrentSnapshotRow, ContextRow, ContextSnapshotPageRow, ContextSnapshotRow,
)
from .evidence_domain import PersistedCitationIdentity, locator_fingerprint
from .evidence_service import (
    EvidencePersistenceService, citations_for_message, citations_for_turn,
    delete_external_source_in_uow, evidence_ids_for_turn, resolve_citation_in_uow,
)
from .proposal_domain import ProposalCandidate
from .proposal_models import ProposalRow
from .proposal_service import ProposalPersistenceService
from .curation_models import CurationPlanRow
from .knowledge import Base
from .knowledge_tree import PageRevisionRow, WorkspaceNodeRow, active_nodes
from .session_domain import (
    FrozenEditableTarget, FrozenSource, SessionRunBasis, SessionSelector, SessionMode, SourceRevisionConflict,
    SuccessfulTurnCommit, TurnCommitResult, commit_digest, merge_effective_sources,
)
from .agent_runtime.editing_operations import (
    ClientEditableAnchor, EditOperationRejected, EditScope, validate_anchor_segments,
)
from .session_models import (
    RunInputSnapshotRow, SessionFrozenPageRow, SessionMessageRow, SessionMessageSourceRow, SessionModelHistoryRow,
    SessionRow, SessionScopePageRow, SessionScopeSelectorRow, SessionSearchOverrideRow,
    SessionSourceSelectorRow, SessionTurnRow, SessionTurnSourceRow,
)
from .workspaces import select_owned_workspace


class SessionNotFound(Exception):
    pass


class SessionConflict(Exception):
    pass


class SessionVersionConflict(Exception):
    pass


class SessionContextInUse(Exception):
    pass


class SessionCommitConflict(Exception):
    pass


class SessionSourceUnavailable(Exception):
    def __init__(self, selector_id: UUID | None = None):
        self.selector_id = selector_id


class SessionSelectorConflict(Exception):
    def __init__(self, page_id: UUID, selector_ids: tuple[UUID, ...]):
        self.page_id = page_id
        self.selector_ids = selector_ids


class SessionContextSnapshotIncomplete(Exception):
    """A legacy Context snapshot must be explicitly refreshed before Run admission."""


class SessionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    context_id: UUID | None = None
    title: str | None
    title_source: str
    mode_id: SessionMode
    config_version: int
    override_version: int
    history_version: int
    last_activity_at: datetime


class FrozenPageView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_id: UUID
    revision_id: UUID
    revision_number: int
    title_snapshot: str


class SelectorView(BaseModel):
    selector_id: UUID
    purpose: str
    node_id: UUID
    kind: str
    mode_id: str | None = None
    injection_mode: str | None = None
    version: int
    pages: tuple[FrozenPageView, ...] = ()


class SearchOverrideView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mode_id: SessionMode
    scope_mode: str | None
    keyword_enabled: bool | None
    semantic_enabled: bool | None
    policy_version: int


class SessionConfiguration(BaseModel):
    id: UUID
    owner_id: UUID
    workspace_id: UUID
    context_id: UUID | None = None
    goal: str
    instructions: str
    title: str | None
    title_source: str
    mode_id: SessionMode
    config_version: int
    override_version: int
    history_version: int
    selectors: tuple[SelectorView, ...]
    search_overrides: tuple[SearchOverrideView, ...]


class SessionMessageView(BaseModel):
    sequence: int
    turn_id: UUID
    role: str
    content: str | None
    retention_state: str
    retention_class: str
    source_refs: tuple[tuple[UUID, UUID], ...] = ()
    citations: tuple[PersistedCitationIdentity, ...] = ()
    created_at: datetime
    mode_id: str | None = None
    curator_coverage: dict[str, int] | None = None


class SessionHistoryView(BaseModel):
    session: SessionSummary
    messages: tuple[SessionMessageView, ...]
    model_history_states: tuple[tuple[UUID, str], ...]


class SessionApplicationService:
    """All authorization, transaction and database ordering for the Session domain."""

    def __init__(self, engine: Engine):
        self.engine = engine

    @contextmanager
    def _uow(
        self,
        owner_id: UUID,
        workspace_id: UUID,
        context_id: UUID | None,
        *,
        session_id: UUID | None = None,
        write: bool = False,
        require_context: bool = True,
        fresh_workspace_read: bool = False,
    ) -> Iterator[Session]:
        connection = self.engine.connect()
        if not write and self.engine.dialect.name == "postgresql":
            # Current-source reads use the Workspace share lock as their
            # serialization boundary. READ COMMITTED ensures a reader that
            # waited behind a Knowledge writer sees that writer's committed
            # lifecycle state on its next statement instead of retaining a
            # pre-wait REPEATABLE READ snapshot.
            isolation = "READ COMMITTED" if fresh_workspace_read else "REPEATABLE READ"
            connection = connection.execution_options(isolation_level=isolation)
        db = Session(bind=connection, expire_on_commit=False)
        try:
            db.begin()
            if write and self.engine.dialect.name == "sqlite":
                # Must be the first statement; matches CTX/Knowledge write serialization.
                db.execute(text("BEGIN IMMEDIATE"))
            workspace_query = select_owned_workspace(owner_id, workspace_id)
            if write:
                workspace_query = workspace_query.with_for_update()
            elif self.engine.dialect.name == "postgresql":
                workspace_query = workspace_query.with_for_update(read=True)
            if db.scalar(workspace_query) is None:
                raise SessionNotFound

            if session_id is not None:
                session_query = select(SessionRow).where(
                    SessionRow.id == session_id,
                    SessionRow.owner_id == owner_id,
                    SessionRow.workspace_id == workspace_id,
                    *((SessionRow.context_id == context_id,) if context_id is not None else ()),
                )
                if write:
                    session_query = session_query.with_for_update()
                if db.scalar(session_query) is None:
                    raise SessionNotFound

            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
            connection.close()

    @staticmethod
    def _summary(row: SessionRow) -> SessionSummary:
        return SessionSummary.model_validate(row)

    def create(self, actor: ActorIdentity, context_id: UUID) -> SessionSummary:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, write=True) as db:
            row = SessionRow(
                owner_id=actor.owner_id, workspace_id=actor.workspace_id, context_id=context_id,
                workspace_owned=False,
                title=None, title_source="untitled", mode_id="research",
                config_version=1, override_version=1, history_version=0,
                next_turn_sequence=1, next_message_sequence=1,
            )
            db.add(row)
            db.flush()
            return self._summary(row)

    def create_for_workspace(self, actor: ActorIdentity) -> SessionSummary:
        """Create a Context-independent Session behind the Workspace API."""
        with self._uow(actor.owner_id, actor.workspace_id, None, write=True) as db:
            row = SessionRow(
                owner_id=actor.owner_id, workspace_id=actor.workspace_id, context_id=None,
                workspace_owned=True, title=None, title_source="untitled", mode_id="research",
                goal="", instructions="", config_version=1, override_version=1,
                history_version=0, next_turn_sequence=1, next_message_sequence=1,
            )
            db.add(row)
            db.flush()
            return self._summary(row)

    def list_for_workspace(self, actor: ActorIdentity) -> tuple[SessionSummary, ...]:
        with self._uow(actor.owner_id, actor.workspace_id, None) as db:
            rows = db.scalars(select(SessionRow).where(
                SessionRow.owner_id == actor.owner_id,
                SessionRow.workspace_id == actor.workspace_id,
            ).order_by(SessionRow.last_activity_at.desc(), SessionRow.id))
            return tuple(self._summary(row) for row in rows)

    def get_for_workspace(self, actor: ActorIdentity, session_id: UUID) -> SessionConfiguration:
        result = self.get(actor, None, session_id)
        return result

    def update_goal_instructions(
        self, actor: ActorIdentity, session_id: UUID, *, expected_config_version: int,
        goal: str, instructions: str,
    ) -> SessionConfiguration:
        goal, instructions = goal.strip(), instructions.strip()
        if len(goal) > 4000 or len(instructions) > 12000:
            raise ValueError("Session goal or instructions exceed the allowed length.")
        with self._uow(actor.owner_id, actor.workspace_id, None, session_id=session_id, write=True) as db:
            row = db.get_one(SessionRow, session_id)
            if row.config_version != expected_config_version:
                raise SessionVersionConflict
            row.goal, row.instructions = goal, instructions
            row.config_version += 1
            row.updated_at = datetime.now(UTC)
            db.flush()
        return self.get_for_workspace(actor, session_id)

    def list(self, actor: ActorIdentity, context_id: UUID) -> tuple[SessionSummary, ...]:
        with self._uow(actor.owner_id, actor.workspace_id, context_id) as db:
            rows = db.scalars(select(SessionRow).where(
                SessionRow.owner_id == actor.owner_id,
                SessionRow.workspace_id == actor.workspace_id,
                SessionRow.context_id == context_id,
            ).order_by(SessionRow.last_activity_at.desc(), SessionRow.id))
            return tuple(self._summary(row) for row in rows)

    def get(self, actor: ActorIdentity, context_id: UUID, session_id: UUID) -> SessionConfiguration:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id) as db:
            row = db.scalar(select(SessionRow).where(SessionRow.id == session_id))
            selectors: list[SelectorView] = []
            for item in (() if row.workspace_owned else db.scalars(select(SessionSourceSelectorRow).where(
                SessionSourceSelectorRow.session_id == session_id,
            ).order_by(SessionSourceSelectorRow.id))):
                pages = db.scalars(select(SessionFrozenPageRow).where(
                    SessionFrozenPageRow.session_id == session_id,
                    SessionFrozenPageRow.selector_id == item.id,
                ).order_by(SessionFrozenPageRow.page_id)).all()
                selectors.append(SelectorView(
                    selector_id=item.id, purpose=item.purpose, node_id=item.node_id,
                    kind=item.kind, injection_mode=item.injection_mode,
                    version=item.selector_version,
                    pages=tuple(FrozenPageView.model_validate(page) for page in pages),
                ))
            for item in (() if row.workspace_owned else db.scalars(select(SessionScopeSelectorRow).where(
                SessionScopeSelectorRow.session_id == session_id,
            ).order_by(SessionScopeSelectorRow.selector_id))):
                pages = db.scalars(select(SessionScopePageRow).where(
                    SessionScopePageRow.session_id == session_id,
                    SessionScopePageRow.selector_id == item.selector_id,
                ).order_by(SessionScopePageRow.page_id)).all()
                selectors.append(SelectorView(
                    selector_id=item.selector_id, purpose="scope", node_id=item.node_id,
                    kind=item.kind, mode_id=item.mode_id, version=item.selector_version,
                    pages=tuple(FrozenPageView.model_validate(page) for page in pages),
                ))
            policies = () if row.workspace_owned else tuple(SearchOverrideView.model_validate(item) for item in db.scalars(
                select(SessionSearchOverrideRow).where(SessionSearchOverrideRow.session_id == session_id)
                .order_by(SessionSearchOverrideRow.mode_id)
            ))
            return SessionConfiguration(
                id=row.id, owner_id=row.owner_id, workspace_id=row.workspace_id, context_id=row.context_id,
                goal=row.goal, instructions=row.instructions,
                title=row.title, title_source=row.title_source, mode_id=row.mode_id,
                config_version=row.config_version, override_version=row.override_version,
                history_version=row.history_version, selectors=tuple(selectors), search_overrides=policies,
            )

    def rename(
        self, actor: ActorIdentity, context_id: UUID | None, session_id: UUID,
        *, expected_config_version: int, title: str,
    ) -> SessionSummary:
        title = title.strip()
        if not title or len(title) > 120:
            raise ValueError("Session title must contain 1–120 characters.")
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            row = db.get_one(SessionRow, session_id)
            if row.config_version != expected_config_version:
                raise SessionVersionConflict
            row.title, row.title_source = title, "manual"
            row.config_version += 1
            row.updated_at = datetime.now(UTC)
            db.flush()
            return self._summary(row)

    def set_mode(
        self, actor: ActorIdentity, context_id: UUID | None, session_id: UUID,
        *, expected_config_version: int, mode_id: SessionMode,
    ) -> SessionSummary:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            row = db.get_one(SessionRow, session_id)
            if row.config_version != expected_config_version:
                raise SessionVersionConflict
            row.mode_id = mode_id
            row.config_version += 1
            row.updated_at = datetime.now(UTC)
            db.flush()
            return self._summary(row)

    def delete(self, actor: ActorIdentity, context_id: UUID | None, session_id: UUID) -> None:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            from .run_models import AgentRunRow
            active = db.scalar(select(AgentRunRow.id).where(
                AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_(("created", "preparing", "running", "committing")),
            ))
            if active is not None:
                raise SessionConflict("Session 中存在进行中的 Run。")
            row = db.get_one(SessionRow, session_id)
            db.delete(row)

    def assert_context_deletable(self, actor: ActorIdentity, context_id: UUID) -> None:
        """Guard for future Context deletion paths; SES-01 does not expose deletion."""
        with self._uow(actor.owner_id, actor.workspace_id, context_id, write=True) as db:
            self.assert_context_deletable_in_transaction(db, actor.workspace_id, context_id)

    @staticmethod
    def assert_context_deletable_in_transaction(db: Session, workspace_id: UUID, context_id: UUID) -> None:
        """Reusable guard; caller must already hold Workspace then Context write locks."""
        if db.scalar(select(SessionRow.id).where(
            SessionRow.workspace_id == workspace_id,
            SessionRow.context_id == context_id,
        ).limit(1)) is not None:
            raise SessionContextInUse

    @staticmethod
    def _active_tree(db: Session, workspace_id: UUID) -> dict[UUID, WorkspaceNodeRow]:
        return {row.id: row for row in db.scalars(select(WorkspaceNodeRow).where(
            active_nodes(workspace_id),
        ).order_by(WorkspaceNodeRow.id))}

    @staticmethod
    def _expand_selector(
        nodes: dict[UUID, WorkspaceNodeRow], node_id: UUID, expected_kind: str,
    ) -> tuple[WorkspaceNodeRow, ...]:
        root = nodes.get(node_id)
        if root is None or root.kind != expected_kind:
            raise SessionSourceUnavailable
        if root.kind == "page":
            return (root,)
        children: dict[UUID | None, list[WorkspaceNodeRow]] = {}
        for node in nodes.values():
            children.setdefault(node.parent_id, []).append(node)
        found: list[WorkspaceNodeRow] = []
        stack = list(children.get(root.id, ()))
        while stack:
            node = stack.pop()
            if node.kind == "page":
                found.append(node)
            stack.extend(children.get(node.id, ()))
        return tuple(sorted(found, key=lambda item: str(item.id)))

    @classmethod
    def _capture_pages(
        cls, db: Session, workspace_id: UUID, node_id: UUID, kind: str,
    ) -> tuple[tuple[UUID, UUID, int, str], ...]:
        nodes = cls._active_tree(db, workspace_id)
        pages = cls._expand_selector(nodes, node_id, kind)
        captured: list[tuple[UUID, UUID, int, str]] = []
        for page in pages:
            revision = db.get(PageRevisionRow, (page.id, page.current_revision))
            if revision is None:
                raise SessionSourceUnavailable(node_id)
            captured.append((page.id, revision.revision_id, revision.revision, page.title))
        return tuple(captured)

    @staticmethod
    def _check_revision_collisions(
        db: Session, session_id: UUID, candidate: tuple[tuple[UUID, UUID, int, str], ...],
        *, replacing_selector_id: UUID | None = None, replacing_scope_id: UUID | None = None,
    ) -> None:
        versions: dict[UUID, tuple[UUID, set[UUID]]] = {}
        focus_rows = db.execute(
            select(SessionFrozenPageRow.page_id, SessionFrozenPageRow.revision_id,
                   SessionFrozenPageRow.selector_id)
            .join(SessionSourceSelectorRow, SessionSourceSelectorRow.id == SessionFrozenPageRow.selector_id)
            .where(SessionFrozenPageRow.session_id == session_id,
                   SessionSourceSelectorRow.purpose == "focus_include")
        ).all()
        scope_rows = db.execute(
            select(SessionScopePageRow.page_id, SessionScopePageRow.revision_id, SessionScopePageRow.selector_id)
            .where(SessionScopePageRow.session_id == session_id)
        ).all()
        for page_id, revision_id, selector_id in [*focus_rows, *scope_rows]:
            if selector_id == replacing_selector_id or selector_id == replacing_scope_id:
                continue
            previous = versions.get(page_id)
            if previous and previous[0] != revision_id:
                raise SessionSelectorConflict(page_id, tuple(sorted(previous[1] | {selector_id}, key=str)))
            versions[page_id] = (revision_id, (previous[1] if previous else set()) | {selector_id})
        for page_id, revision_id, _revision_number, _title in candidate:
            previous = versions.get(page_id)
            if previous and previous[0] != revision_id:
                new_selector = replacing_scope_id or replacing_selector_id
                ids = previous[1] | ({new_selector} if new_selector else set())
                raise SessionSelectorConflict(page_id, tuple(sorted(ids, key=str)))
            if previous:
                versions[page_id] = (revision_id, previous[1])

    def put_focus_selector(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        selector: SessionSelector, *, expected_override_version: int,
    ) -> SessionConfiguration:
        if selector.purpose == "scope":
            raise ValueError("Scope selectors use the search-scope endpoint.")
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            session_row = db.get_one(SessionRow, session_id)
            if session_row.override_version != expected_override_version:
                raise SessionVersionConflict
            captured = self._capture_pages(db, actor.workspace_id, selector.node_id, selector.kind)
            existing = db.get(SessionSourceSelectorRow, selector.selector_id)
            if existing and (existing.session_id != session_id or existing.purpose != selector.purpose):
                raise SessionNotFound
            self._check_revision_collisions(
                db, session_id, captured, replacing_selector_id=selector.selector_id,
            )
            if existing is None:
                existing = SessionSourceSelectorRow(
                    id=selector.selector_id, session_id=session_id, purpose=selector.purpose,
                    node_id=selector.node_id, kind=selector.kind, injection_mode=selector.injection_mode,
                    selector_version=1,
                )
                db.add(existing)
                db.flush()
            else:
                existing.node_id, existing.kind = selector.node_id, selector.kind
                existing.injection_mode = selector.injection_mode
                existing.selector_version += 1
                db.execute(delete(SessionFrozenPageRow).where(
                    SessionFrozenPageRow.session_id == session_id,
                    SessionFrozenPageRow.selector_id == selector.selector_id,
                ))
            db.add_all(SessionFrozenPageRow(
                session_id=session_id, selector_id=selector.selector_id, page_id=page_id,
                revision_id=revision_id, revision_number=revision, title_snapshot=title,
            ) for page_id, revision_id, revision, title in captured)
            session_row.override_version += 1
            session_row.config_version += 1
            session_row.updated_at = datetime.now(UTC)
            db.flush()
        return self.get(actor, context_id, session_id)

    def delete_focus_selector(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        selector_id: UUID, *, expected_override_version: int,
    ) -> SessionConfiguration:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            session_row = db.get_one(SessionRow, session_id)
            if session_row.override_version != expected_override_version:
                raise SessionVersionConflict
            row = db.get(SessionSourceSelectorRow, selector_id)
            if row is None or row.session_id != session_id:
                raise SessionNotFound
            db.delete(row)
            session_row.override_version += 1
            session_row.config_version += 1
            session_row.updated_at = datetime.now(UTC)
        return self.get(actor, context_id, session_id)

    def put_scope_selector(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        *, selector_id: UUID, mode_id: SessionMode, node_id: UUID, kind: str,
        expected_override_version: int,
    ) -> SessionConfiguration:
        if kind not in {"page", "folder"}:
            raise ValueError("Scope selector kind must be Page or Folder.")
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            session_row = db.get_one(SessionRow, session_id)
            if session_row.override_version != expected_override_version:
                raise SessionVersionConflict
            captured = self._capture_pages(db, actor.workspace_id, node_id, kind)
            self._check_revision_collisions(db, session_id, captured, replacing_scope_id=selector_id)
            existing = db.get(SessionScopeSelectorRow, (session_id, selector_id))
            if existing is None:
                existing = SessionScopeSelectorRow(
                    session_id=session_id, selector_id=selector_id, mode_id=mode_id,
                    node_id=node_id, kind=kind, selector_version=1,
                )
                db.add(existing)
                db.flush()
            else:
                existing.mode_id, existing.node_id, existing.kind = mode_id, node_id, kind
                existing.selector_version += 1
                db.execute(delete(SessionScopePageRow).where(
                    SessionScopePageRow.session_id == session_id,
                    SessionScopePageRow.selector_id == selector_id,
                ))
            db.add_all(SessionScopePageRow(
                session_id=session_id, selector_id=selector_id, page_id=page_id,
                revision_id=revision_id, revision_number=revision, mode_id=mode_id,
                title_snapshot=title,
            ) for page_id, revision_id, revision, title in captured)
            session_row.override_version += 1
            session_row.config_version += 1
            session_row.updated_at = datetime.now(UTC)
            db.flush()
        return self.get(actor, context_id, session_id)

    def delete_scope_selector(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        selector_id: UUID, *, expected_override_version: int,
    ) -> SessionConfiguration:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            session_row = db.get_one(SessionRow, session_id)
            if session_row.override_version != expected_override_version:
                raise SessionVersionConflict
            row = db.get(SessionScopeSelectorRow, (session_id, selector_id))
            if row is None:
                raise SessionNotFound
            db.delete(row)
            session_row.override_version += 1
            session_row.config_version += 1
            session_row.updated_at = datetime.now(UTC)
        return self.get(actor, context_id, session_id)

    def put_search_override(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID, *,
        expected_override_version: int, mode_id: SessionMode, scope_mode: str | None,
        keyword_enabled: bool | None, semantic_enabled: bool | None,
    ) -> SessionConfiguration:
        if scope_mode not in {None, "workspace", "focus", "custom", "disabled"}:
            raise ValueError("Invalid search scope.")
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True) as db:
            session_row = db.get_one(SessionRow, session_id)
            if session_row.override_version != expected_override_version:
                raise SessionVersionConflict
            row = db.get(SessionSearchOverrideRow, (session_id, mode_id))
            if row is None:
                row = SessionSearchOverrideRow(session_id=session_id, mode_id=mode_id, policy_version=1)
                db.add(row)
            else:
                row.policy_version += 1
            row.scope_mode = scope_mode
            row.keyword_enabled = keyword_enabled
            row.semantic_enabled = semantic_enabled
            session_row.override_version += 1
            session_row.config_version += 1
            session_row.updated_at = datetime.now(UTC)
        return self.get(actor, context_id, session_id)

    @staticmethod
    def _selector_sources(db: Session, session_id: UUID) -> tuple[FrozenSource, ...]:
        rows = db.execute(
            select(SessionSourceSelectorRow, SessionFrozenPageRow)
            .join(SessionFrozenPageRow, (
                (SessionFrozenPageRow.session_id == SessionSourceSelectorRow.session_id)
                & (SessionFrozenPageRow.selector_id == SessionSourceSelectorRow.id)
            )).where(SessionSourceSelectorRow.session_id == session_id)
        ).all()
        sources: list[FrozenSource] = []
        for selector, page in rows:
            if selector.purpose == "focus_exclude":
                continue
            sources.append(FrozenSource(
                page_id=page.page_id, revision_id=page.revision_id,
                revision_number=page.revision_number, title_snapshot=page.title_snapshot,
                origin="session_focus", selector_ids=(selector.id,),
                injection_mode=selector.injection_mode or "full",
            ))
        scopes = db.execute(
            select(SessionScopeSelectorRow, SessionScopePageRow)
            .join(SessionScopePageRow, (
                (SessionScopePageRow.session_id == SessionScopeSelectorRow.session_id)
                & (SessionScopePageRow.selector_id == SessionScopeSelectorRow.selector_id)
            )).where(SessionScopeSelectorRow.session_id == session_id)
        ).all()
        for selector, page in scopes:
            sources.append(FrozenSource(
                page_id=page.page_id, revision_id=page.revision_id,
                revision_number=page.revision_number, title_snapshot=page.title_snapshot,
                origin="session_scope", selector_ids=(selector.selector_id,),
            ))
        return tuple(sources)

    @staticmethod
    def _resolve_focus_modes(db: Session, session_id: UUID) -> dict[UUID, str]:
        """Resolve explicit Page modes over inherited Folder modes per Page.

        When only Folder selectors cover a Page, all inherited modes must agree;
        otherwise Run preparation fails rather than silently selecting one.
        """
        rows = db.execute(
            select(SessionSourceSelectorRow, SessionFrozenPageRow)
            .join(SessionFrozenPageRow, (
                (SessionFrozenPageRow.session_id == SessionSourceSelectorRow.session_id)
                & (SessionFrozenPageRow.selector_id == SessionSourceSelectorRow.id)
            )).where(
                SessionSourceSelectorRow.session_id == session_id,
                SessionSourceSelectorRow.purpose == "focus_include",
            )
        ).all()
        explicit: dict[UUID, set[str]] = {}
        inherited: dict[UUID, set[str]] = {}
        for selector, page in rows:
            modes = explicit if selector.kind == "page" else inherited
            modes.setdefault(page.page_id, set()).add(selector.injection_mode or "full")
        if any(len(modes) > 1 for modes in explicit.values()):
            raise SessionSourceUnavailable
        result = {page_id: next(iter(modes)) for page_id, modes in inherited.items() if len(modes) == 1}
        for page_id, modes in inherited.items():
            if page_id not in explicit and len(modes) > 1:
                raise SessionSourceUnavailable
        result.update({page_id: next(iter(modes)) for page_id, modes in explicit.items()})
        return result

    def prepare_run_basis(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        *, capability_ids: tuple[str, ...], mentions: tuple[tuple[UUID, str], ...] = (),
        editable_target_page_id: UUID | None = None, editable_anchor: ClientEditableAnchor | None = None,
        edit_scope: EditScope | None = None,
    ) -> tuple[SessionRunBasis, FrozenRunSnapshot]:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id) as db:
            return self.prepare_run_basis_in_uow(
                db, actor, context_id, session_id, capability_ids=capability_ids, mentions=mentions,
                editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
            )

    def prepare_run_basis_in_uow(
        self, db: Session, actor: ActorIdentity, context_id: UUID | None, session_id: UUID,
        *, capability_ids: tuple[str, ...], mentions: tuple[tuple[UUID, str], ...] = (),
        editable_target_page_id: UUID | None = None, editable_anchor: ClientEditableAnchor | None = None,
        edit_scope: EditScope | None = None,
    ) -> tuple[SessionRunBasis, FrozenRunSnapshot]:
        """Resolve new Runs only from the authenticated Workspace and explicit @ mentions."""
        session_row = db.get_one(SessionRow, session_id)
        return self._prepare_workspace_basis_in_uow(
            db, actor, session_row, capability_ids=capability_ids, mentions=mentions,
            editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
        )

    def _prepare_workspace_basis_in_uow(
        self, db: Session, actor: ActorIdentity, session_row: SessionRow, *,
        capability_ids: tuple[str, ...], mentions: tuple[tuple[UUID, str], ...],
        editable_target_page_id: UUID | None = None, editable_anchor: ClientEditableAnchor | None = None,
        edit_scope: EditScope | None = None,
    ) -> tuple[SessionRunBasis, FrozenRunSnapshot]:
        """Freeze a Workspace or explicit @ scope without reading legacy Context data."""
        defaults = (
            SearchPolicy(mode_id="research", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True),
            SearchPolicy(mode_id="editing", scope_mode="workspace", keyword_enabled=True, semantic_enabled=False),
            SearchPolicy(mode_id="curator", scope_mode="workspace", keyword_enabled=True, semantic_enabled=True),
        )

        nodes = self._active_tree(db, actor.workspace_id)
        editable_target = None
        if editable_anchor is not None and editable_target_page_id is None:
            raise SessionSourceUnavailable(editable_anchor.page_id)
        if editable_target_page_id is not None:
            if session_row.mode_id != "editing":
                raise SessionSourceUnavailable(editable_target_page_id)
            target_node = nodes.get(editable_target_page_id)
            if target_node is None or target_node.kind != "page":
                raise SessionSourceUnavailable(editable_target_page_id)
            target_revision = db.get(PageRevisionRow, (target_node.id, target_node.current_revision))
            if target_revision is None:
                raise SessionSourceUnavailable(editable_target_page_id)
            bound_anchor = None
            if editable_anchor is not None:
                if (editable_anchor.page_id != target_node.id
                        or editable_anchor.revision_number != target_revision.revision):
                    raise SessionSourceUnavailable(editable_target_page_id)
                try:
                    bound_anchor = editable_anchor.bind(target_revision.revision_id)
                    validate_anchor_segments(target_revision.blocks, bound_anchor)
                except (ValidationError, EditOperationRejected):
                    raise SessionSourceUnavailable(editable_target_page_id) from None
            editable_target = FrozenEditableTarget(
                page_id=target_node.id, revision_id=target_revision.revision_id,
                revision_number=target_revision.revision, title_snapshot=target_node.title,
                anchor=bound_anchor,
            )
        # 旧请求只能按锚点或较窄的页内权限推导，不能从提示词推断整页授权。
        if session_row.mode_id != "editing":
            if edit_scope is not None:
                raise SessionSourceUnavailable
        else:
            allowed = (("create",) if editable_target is None else
                       (editable_target.anchor.kind,) if editable_target.anchor else ("page_local", "whole"))
            if edit_scope is None:
                edit_scope = allowed[0]
            if edit_scope not in allowed:
                raise SessionSourceUnavailable
        if not mentions:
            selected = tuple(sorted(
                (node for node in nodes.values() if node.kind == "page"), key=lambda item: str(item.id),
            ))
        else:
            seen: set[UUID] = set()
            resolved: dict[UUID, WorkspaceNodeRow] = {}
            for node_id, kind in mentions:
                if kind not in {"page", "folder"}:
                    raise SessionSourceUnavailable(node_id)
                for node in self._expand_selector(nodes, node_id, kind):
                    if node.id in seen:
                        continue
                    seen.add(node.id)
                    resolved[node.id] = node
            if not resolved:
                raise SessionSourceUnavailable
            selected = tuple(resolved[key] for key in sorted(resolved, key=str))

        pages: list[PageRevisionRef] = []
        sources: list[FrozenSource] = []
        for node in selected:
            revision = db.get(PageRevisionRow, (node.id, node.current_revision))
            if revision is None:
                raise SessionSourceUnavailable(node.id)
            pages.append(PageRevisionRef(
                page_id=node.id, revision_id=revision.revision_id,
                revision_number=revision.revision, title_snapshot=node.title,
            ))
            sources.append(FrozenSource(
                page_id=node.id, revision_id=revision.revision_id,
                revision_number=revision.revision, title_snapshot=node.title, origin="workspace",
            ))

        page_ids = tuple(item.page_id for item in pages)
        policies = defaults
        scopes = tuple(ScopeMembership(mode_id=policy.mode_id, page_ids=page_ids) for policy in policies)
        fingerprint_value = {
            "schema": 1, "workspace_id": str(actor.workspace_id), "session_id": str(session_row.id),
            "goal": session_row.goal, "instructions": session_row.instructions,
            "config_version": session_row.config_version, "mode_id": session_row.mode_id,
            "capability_ids": list(capability_ids),
            "policies": [item.model_dump(mode="json") for item in policies],
            "pages": [item.model_dump(mode="json") for item in pages],
            "mention_ids": [[str(node_id), kind] for node_id, kind in mentions],
            "editable_target": editable_target.model_dump(mode="json") if editable_target else None,
            "edit_scope": edit_scope,
        }
        fingerprint = sha256(json.dumps(
            fingerprint_value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        snapshot_id = uuid5(session_row.id, fingerprint)
        snapshot = ContextSnapshotValue(
            id=snapshot_id, context_id=session_row.context_id, workspace_id=actor.workspace_id,
            config_version=session_row.config_version, fingerprint=fingerprint,
            created_at=datetime.now(UTC), schema_version=2, goal=session_row.goal,
            instructions=session_row.instructions, pages=tuple(pages), focus=(), scopes=scopes,
            policies=policies,
        )
        frozen = FrozenRunSnapshot(
            snapshot=snapshot, focus=(), scopes=scopes, policies=policies,
        )
        policy_map = {item.mode_id: item.model_dump(mode="json") for item in policies}
        basis = SessionRunBasis(
            context_snapshot_id=snapshot_id, context_snapshot_fingerprint=fingerprint,
            context_config_version=session_row.config_version,
            session_config_version=session_row.config_version,
            session_override_version=session_row.override_version,
            mode=session_row.mode_id, capability_ids=capability_ids,
            search_policy=policy_map, effective_sources=tuple(sources), session_source_deltas=(),
            editable_target=editable_target, edit_scope=edit_scope,
        )
        return basis, frozen

    def resolve_citation(self, actor: ActorIdentity, context_id: UUID, session_id: UUID, citation_id: UUID):
        """Authorize Session and resolve exact cited sources in one consistent UoW."""
        with self._uow(
            actor.owner_id, actor.workspace_id, context_id,
            session_id=session_id, fresh_workspace_read=True,
        ) as db:
            return resolve_citation_in_uow(
                db, workspace_id=actor.workspace_id, session_id=session_id, citation_id=citation_id,
            )

    def delete_external_source(self, actor: ActorIdentity, session_id: UUID, source_id: UUID) -> bool:
        """Purge source content while retaining only the scoped historical tombstone."""
        with self._uow(
            actor.owner_id, actor.workspace_id, None, session_id=session_id, write=True,
        ) as db:
            return delete_external_source_in_uow(
                db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                session_id=session_id, source_id=source_id,
            )

    def history(self, actor: ActorIdentity, context_id: UUID, session_id: UUID) -> SessionHistoryView:
        with self._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id) as db:
            session_row = db.get_one(SessionRow, session_id)
            messages = db.scalars(select(SessionMessageRow).where(
                SessionMessageRow.session_id == session_id,
            ).order_by(SessionMessageRow.message_sequence))
            views: list[SessionMessageView] = []
            for row in messages:
                sources = tuple(db.execute(select(
                    SessionMessageSourceRow.page_id, SessionMessageSourceRow.revision_id,
                ).where(SessionMessageSourceRow.message_id == row.id)).all())
                # Source-bound display requires exact current source authorization.
                content = row.content
                if row.retention_state == "source_bound":
                    for page_id, revision_id in sources:
                        node = db.scalar(select(WorkspaceNodeRow).where(
                            WorkspaceNodeRow.id == page_id, active_nodes(actor.workspace_id),
                            WorkspaceNodeRow.kind == "page",
                        ))
                        revision = db.scalar(select(PageRevisionRow).where(
                            PageRevisionRow.page_id == page_id, PageRevisionRow.revision_id == revision_id,
                        ))
                        if node is None or revision is None:
                            content = None
                            break
                turn = db.get_one(SessionTurnRow, row.turn_id)
                coverage = None
                if content is not None and row.role == 'assistant' and turn.mode_id == 'curator':
                    from .run_models import AgentRunRow
                    from .agent_runtime.curator_coverage import decode_curator_counters
                    run = db.scalar(select(AgentRunRow).where(
                        AgentRunRow.session_id == session_id, AgentRunRow.committed_turn_id == row.turn_id,
                        AgentRunRow.status == 'succeeded'))
                    counters = run.usage_counters if run is not None else {}
                    coverage = decode_curator_counters(counters)
                views.append(SessionMessageView(
                    sequence=row.message_sequence, turn_id=row.turn_id, role=row.role,
                    content=content, retention_state=row.retention_state,
                    retention_class=row.retention_class, source_refs=sources, created_at=row.created_at,
                    citations=citations_for_message(db, row.id),
                    mode_id=turn.mode_id, curator_coverage=coverage,
                ))
            states: list[tuple[UUID, str]] = []
            for model_row in db.scalars(select(SessionModelHistoryRow).where(
                SessionModelHistoryRow.session_id == session_id,
            ).order_by(SessionModelHistoryRow.turn_id)):
                if model_row.retention_state == "omitted":
                    state = "omitted"
                elif (model_row.payload is None or model_row.payload_digest is None
                      or sha256(model_row.payload.encode("utf-8")).hexdigest() != model_row.payload_digest):
                    state = "corrupt"
                else:
                    from .session_model_history import deserialize_history
                    decoded = deserialize_history(
                        model_row.payload.encode("utf-8"), serializer_version=model_row.serializer_version,
                        framework_version=model_row.framework_version,
                    )
                    state = "available" if decoded.state == "available" else decoded.state
                states.append((model_row.turn_id, state))
            return SessionHistoryView(
                session=self._summary(session_row), messages=tuple(views), model_history_states=tuple(states),
            )

    @staticmethod
    def _commit_envelope(session_id: UUID, commit: SuccessfulTurnCommit) -> dict:
        basis = commit.basis
        evidence_by_key: dict[str, dict] = {}
        candidate_keys: list[str] = []
        for candidate in commit.evidence:
            value = {
                "page_id": str(candidate.page_id), "revision_id": str(candidate.revision_id),
                "granularity": candidate.granularity, "retention_basis": candidate.retention_basis,
                "locator_fingerprint": locator_fingerprint(candidate.granularity, candidate.spans),
                "spans": [item.model_dump(mode="json") for item in candidate.spans],
            }
            key = commit_digest(value)
            evidence_by_key[key] = value
            candidate_keys.append(key)
        external_by_key: dict[str, dict] = {}
        external_keys: list[str] = []
        for candidate in commit.external_evidence:
            value = candidate.model_dump(mode="json", exclude={"source_id"})
            key = commit_digest(value)
            external_by_key[key] = value
            external_keys.append(key)
        citation_payload = []
        per_message_order = [0, 0]
        for citation in commit.citations:
            order = per_message_order[citation.message_index]
            per_message_order[citation.message_index] += 1
            citation_payload.append({
                "message_index": citation.message_index,
                "message_order": order,
                "message_offset": citation.message_offset,
                "evidence": [candidate_keys[index] for index in citation.evidence_indexes],
                "external": [external_keys[index] for index in citation.external_indexes],
            })
        return {
            "session_id": str(session_id), "run_id": str(commit.run_id),
            "history_version": commit.expected_history_version,
            "basis": {
                "context_snapshot_id": str(basis.context_snapshot_id),
                "context_snapshot_fingerprint": basis.context_snapshot_fingerprint,
                "context_config_version": basis.context_config_version,
                "session_config_version": basis.session_config_version,
                "session_override_version": basis.session_override_version,
                "mode": basis.mode, "capability_ids": basis.capability_ids,
                "search_policy": basis.search_policy,
                "session_source_deltas": [item.model_dump(mode="json") for item in basis.session_source_deltas],
            },
            "business_messages": [commit.user_message.model_dump(mode="json"),
                                  commit.assistant_message.model_dump(mode="json")],
            "model_history": {"state": commit.model_history.retention_state,
                              "digest": commit.model_history.digest,
                              "message_count": commit.model_history.message_count,
                              "omission_reason": commit.model_history.omission_reason},
            "durable_domain_payload": {
                "evidence": [evidence_by_key[key] for key in sorted(evidence_by_key)],
                "external_evidence": [external_by_key[key] for key in sorted(external_by_key)],
                "citations": citation_payload,
                    "proposals": sorted((item.durable_descriptor() for item in commit.proposals),
                                         key=commit_digest),
                "new_page_draft": (commit.new_page_draft.durable_descriptor()
                                   if commit.new_page_draft is not None else None),
                "curation_plan": (commit.curation_plan.durable_descriptor()
                                  if commit.curation_plan is not None else None),
            },
        }

    def commit_successful_turn(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID,
        commit: SuccessfulTurnCommit,
    ) -> TurnCommitResult:
        """Commit the complete successful Turn within an authorized Session transaction."""
        with self._uow(actor.owner_id, actor.workspace_id, context_id,
                       session_id=session_id, write=True) as db:
            return self.commit_successful_turn_in_uow(db, actor, session_id, commit)

    def commit_successful_turn_in_uow(
        self, db: Session, actor: ActorIdentity, session_id: UUID, commit: SuccessfulTurnCommit,
        *, frozen_selector_origins: dict[UUID, str] | None = None,
    ) -> TurnCommitResult:
        """Flush into a caller-owned UoW that already holds the ordered authorization locks."""
        digest = commit_digest(self._commit_envelope(session_id, commit))
        session_row = db.get_one(SessionRow, session_id)
        existing = db.scalar(select(SessionTurnRow).where(
            SessionTurnRow.session_id == session_id, SessionTurnRow.run_id == commit.run_id,
        ))
        if existing is not None:
            if existing.commit_digest != digest:
                raise SessionCommitConflict
            from .editing_draft_models import EditingPageDraftRow
            # Old migration fixtures can replay a successful Turn before the
            # Editing draft table exists. A draft-bearing replay cannot be
            # valid in that schema; a Turn without a draft remains idempotent.
            if inspect(db.get_bind()).has_table(EditingPageDraftRow.__tablename__):
                draft_id = db.scalar(select(EditingPageDraftRow.id).where(
                    EditingPageDraftRow.session_id == session_id,
                    EditingPageDraftRow.run_id == commit.run_id,
                ))
            else:
                draft_id = None
                if commit.new_page_draft is not None:
                    raise SessionCommitConflict("The database cannot store an Editing Page draft.")
            if (commit.new_page_draft is None) != (draft_id is None):
                raise SessionCommitConflict("Successful Turn and staged Page draft do not match.")
            return TurnCommitResult(
                turn_id=existing.id, turn_sequence=existing.turn_sequence,
                history_version=existing.history_version, idempotent_replay=True,
                evidence_ids=evidence_ids_for_turn(db, session_id, existing.id),
                citations=citations_for_turn(db, session_id, existing.id),
                proposal_ids=tuple(db.scalars(select(ProposalRow.id).where(
                    ProposalRow.session_id == session_id, ProposalRow.turn_id == existing.id,
                ).order_by(ProposalRow.proposal_order))),
                new_page_draft_id=draft_id,
                    curation_plan_id=(db.scalar(select(CurationPlanRow.id).where(
                        CurationPlanRow.session_id == session_id, CurationPlanRow.turn_id == existing.id,
                    )) if inspect(db.get_bind()).has_table(CurationPlanRow.__tablename__) else None),
            )
        if session_row.history_version != commit.expected_history_version:
            raise SessionCommitConflict
        if commit.basis.mode != session_row.mode_id:
            # A mode switch after Run preparation is valid; the Run's basis
            # is authoritative and must be committed unchanged.
            pass
        # A Run freezes revisions before model execution, but that
        # snapshot is not a permanent authorization grant. Revalidate
        # every formal source under the same Workspace write lock as
        # this successful-Turn commit; unavailable sources abort the
        # entire durable Turn instead of surviving through its history.
        for source in commit.basis.effective_sources:
            available = db.scalar(select(WorkspaceNodeRow.id).join(
                PageRevisionRow, PageRevisionRow.page_id == WorkspaceNodeRow.id,
            ).where(
                active_nodes(actor.workspace_id),
                WorkspaceNodeRow.kind == "page",
                WorkspaceNodeRow.id == source.page_id,
                PageRevisionRow.revision_id == source.revision_id,
            ))
            if available is None:
                raise SessionSourceUnavailable
        turn_id = uuid4()
        next_history_version = session_row.history_version + 1
        input_snapshot = db.get(RunInputSnapshotRow, commit.basis.context_snapshot_id)
        if session_row.workspace_owned and input_snapshot is None:
            raise SessionCommitConflict("RunInputSnapshot is missing for a Workspace-owned Run.")
        turn = SessionTurnRow(
            id=turn_id, session_id=session_id, run_id=commit.run_id,
            turn_sequence=session_row.next_turn_sequence,
            history_version=next_history_version, commit_digest=digest,
            context_snapshot_id=commit.basis.context_snapshot_id,
            run_input_snapshot_id=input_snapshot.id if input_snapshot is not None else None,
            context_snapshot_fingerprint=commit.basis.context_snapshot_fingerprint,
            context_config_version=commit.basis.context_config_version,
            session_config_version=commit.basis.session_config_version,
            session_override_version=commit.basis.session_override_version,
            mode_id=commit.basis.mode, capability_ids=list(commit.basis.capability_ids),
            search_policy=commit.basis.search_policy,
        )
        db.add(turn)
        db.flush()
        message_ids: list[UUID] = []
        for offset, message in enumerate((commit.user_message, commit.assistant_message)):
            message_id = uuid4()
            message_ids.append(message_id)
            db.add(SessionMessageRow(
                id=message_id, session_id=session_id, turn_id=turn_id,
                message_sequence=session_row.next_message_sequence + offset,
                role=message.role, content=message.content,
                retention_state=message.retention_state, retention_class=message.retention_class,
                replay_eligible=False,
            ))
            db.flush()
            db.add_all(SessionMessageSourceRow(
                message_id=message_id, page_id=page_id, revision_id=revision_id,
            ) for page_id, revision_id in message.source_refs)
        evidence_result = EvidencePersistenceService().persist_successful_turn(
            db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
            session_id=session_id, turn_id=turn_id,
            authorized_sources=commit.basis.durable_source_revisions,
            message_ids=(message_ids[0], message_ids[1]),
            candidates=commit.evidence, citations=commit.citations,
            external_candidates=commit.external_evidence,
            artifact_external_source_ids=commit.artifact_external_source_ids,
        )
        proposal_ids = ProposalPersistenceService().persist_successful_turn(
            db, owner_id=actor.owner_id, workspace_id=actor.workspace_id,
            session_id=session_id, turn_id=turn_id,
            authorized_sources=commit.basis.durable_source_revisions,
            candidates=commit.proposals, evidence_ids=evidence_result.evidence_ids,
        )
        new_page_draft_id = None
        if commit.new_page_draft is not None:
            from .editing_draft_service import EditingPageDraftApplicationService
            new_page_draft_id = EditingPageDraftApplicationService.persist_successful_turn(
                db, actor=actor, session_id=session_id, run_id=commit.run_id, turn_id=turn_id,
                candidate=commit.new_page_draft,
                authorized_sources=commit.basis.durable_source_revisions,
                persisted_external_ids=tuple(item.source_id for item in commit.external_evidence),
            )
        curation_plan_id = None
        if commit.curation_plan is not None:
            from .curation_service import CurationPlanPersistenceService
            curation_plan_id = CurationPlanPersistenceService.persist_successful_turn(
                db, actor=actor, session_id=session_id, run_id=commit.run_id, turn_id=turn_id,
                candidate=commit.curation_plan,
            )
        if frozen_selector_origins is None:
            selector_origins: dict[UUID, str] = {}
            # The simplified Workspace Session no longer persists selector
            # rows; legacy Context tables are intentionally absent after the
            # V2 migration. Only runs based on an older Context Session read
            # selector origins from those compatibility tables.
            if not session_row.workspace_owned and commit.basis.session_source_deltas:
                # A legacy Context Session may still be committed while an
                # installation is on the pre-V2 schema. After the V2 cutover,
                # migrations deliberately drop these tables; avoid issuing SQL
                # against removed tables for normal Session commits. If legacy
                # selector metadata is missing, fail closed rather than infer
                # provenance from model-supplied data.
                legacy_tables = set(inspect(db.get_bind()).get_table_names())
                if not {"session_source_selectors", "session_scope_selectors"}.issubset(legacy_tables):
                    raise SessionCommitConflict("Legacy Session source selectors are unavailable.")
                for selector_id, purpose in db.execute(select(
                    SessionSourceSelectorRow.id, SessionSourceSelectorRow.purpose,
                ).where(SessionSourceSelectorRow.session_id == session_id)):
                    if purpose == "focus_include":
                        selector_origins[selector_id] = "session_focus"
                for selector_id in db.scalars(select(SessionScopeSelectorRow.selector_id).where(
                    SessionScopeSelectorRow.session_id == session_id,
                )):
                    selector_origins[selector_id] = "session_scope"
        else:
            selector_origins = dict(frozen_selector_origins)
            if any(origin not in {"session_focus", "session_scope"} for origin in selector_origins.values()):
                raise SessionCommitConflict
        for source in commit.basis.session_source_deltas:
            for selector_id in source.selector_ids:
                origin = selector_origins.get(selector_id)
                if origin is None:
                    raise SessionCommitConflict
                db.add(SessionTurnSourceRow(
                    session_id=session_id, turn_id=turn_id,
                    page_id=source.page_id, revision_id=source.revision_id,
                    origin=origin, selector_id=selector_id,
                ))
        bundle = commit.model_history
        from .session_model_history import SERIALIZER_VERSION, FRAMEWORK_VERSION
        try:
            payload = bundle.payload.decode("utf-8") if bundle.payload is not None else None
        except UnicodeDecodeError:
            raise SessionCommitConflict from None
        if bundle.retention_state == "complete":
            if payload is None or bundle.digest != sha256(bundle.payload).hexdigest():
                raise SessionCommitConflict
            from .session_model_history import deserialize_history
            decoded = deserialize_history(
                bundle.payload, serializer_version=SERIALIZER_VERSION, framework_version=FRAMEWORK_VERSION,
            )
            if decoded.state != "available" or len(decoded.messages) != bundle.message_count:
                raise SessionCommitConflict
        db.add(SessionModelHistoryRow(
            session_id=session_id, turn_id=turn_id,
            retention_state=bundle.retention_state,
            serializer_version=SERIALIZER_VERSION, framework_version=FRAMEWORK_VERSION,
            message_count=bundle.message_count, payload_digest=bundle.digest,
            payload=payload, omission_reason=bundle.omission_reason, replay_eligible=False,
        ))
        session_row.history_version = next_history_version
        session_row.next_turn_sequence += 1
        session_row.next_message_sequence += 2
        session_row.last_activity_at = datetime.now(UTC)
        session_row.updated_at = session_row.last_activity_at
        if (session_row.title_source == "untitled" and commit.user_message.retention_state == "retained"
                and commit.user_message.content):
            session_row.title = " ".join(commit.user_message.content.split())[:120]
            session_row.title_source = "automatic"
        db.flush()
        return TurnCommitResult(
            turn_id=turn_id, turn_sequence=turn.turn_sequence,
            history_version=next_history_version,
            evidence_ids=evidence_result.evidence_ids, citations=evidence_result.citations,
            proposal_ids=proposal_ids, new_page_draft_id=new_page_draft_id,
            curation_plan_id=curation_plan_id,
        )
