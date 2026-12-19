"""Authenticated, transaction-owned admission of a single Session Run."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.engine import Engine

from .agent_runtime.contracts import ActorIdentity
from .agent_runtime.run_domain import ACTIVE_RUN_STATES, RunState, RunTerminalCode, require_transition
from .agent_runtime.source_ledger import SourceLedger
from .agent_runtime.tool_registry import BASE_TOOLS, CANDIDATE_TOOLS, CURATOR_TOOLS, SEARCH_TOOLS, WEB_TOOLS, EDIT_TOOL
from .context_domain import FrozenRunSnapshot
from .source_access import SourceUnavailable, read_exact_revisions_in_uow
from .run_models import AgentRunRow
from .session_models import (
    RunInputSnapshotRow, SessionRow, SessionTurnRow, SessionScopeSelectorRow, SessionSourceSelectorRow,
)
from .session_domain import SuccessfulTurnCommit
from .session_domain import SessionRunBasis
from .session_service import SessionApplicationService, SessionNotFound


class RunAdmissionConflict(Exception):
    """A different submission already holds the Session's active Run slot."""


class RunResourceLimitExceeded(Exception):
    """A durable per-Run resource counter has reached its configured ceiling."""


class RunFenceLost(Exception):
    """The current process no longer holds an unexpired execution lease."""


@dataclass(frozen=True)
class AdmissionResult:
    run_id: UUID
    status: str
    duplicate_submission: bool
    expected_history_version: int | None = None
    basis: SessionRunBasis | None = field(default=None, repr=False)
    frozen: FrozenRunSnapshot | None = field(default=None, repr=False)
    context_goal: str | None = field(default=None, repr=False)
    context_instructions: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class RunStatus:
    run_id: UUID
    status: str
    cancel_requested: bool
    terminal_code: str | None
    failure: dict[str, str] | None = None


class RunAdmissionService:
    def __init__(self, engine: Engine, sessions: SessionApplicationService, *, process_instance_id: UUID,
                 deadline_minutes: int = 5, max_cost_micros: int | None = None, cost_rates=None):
        if type(deadline_minutes) is not int or not 1 <= deadline_minutes <= 35:
            raise ValueError('Run deadline must be between 1 and 35 minutes.')
        if max_cost_micros is not None and (type(max_cost_micros) is not int or max_cost_micros <= 0):
            raise ValueError('Run cost limit must be positive integer micro-USD.')
        self.engine = engine
        self.sessions = sessions
        self.process_instance_id = process_instance_id
        self.deadline_minutes = deadline_minutes
        self.max_cost_micros = max_cost_micros
        self.cost_rates = cost_rates

    def submission_status(self, actor, context_id, session_id, submission_id):
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id) as db:
            previous = db.scalar(select(AgentRunRow).where(AgentRunRow.session_id == session_id,
                AgentRunRow.owner_id == actor.owner_id, AgentRunRow.submission_id == submission_id))
            if previous is None:
                return None
            return AdmissionResult(previous.id, previous.status, True)

    def consume_usage(self, actor, context_id, session_id, run_id, *, fence: int,
                      model_requests: int = 0, estimated_input_tokens: int = 0,
                      reserved_output_tokens: int = 0, output_reservation_id: str | None = None,
                      tool_calls: int = 0, max_model_requests: int, max_tool_calls: int = 80,
                      max_input_tokens: int):
        """Charge a model request and its output reserve before dispatch under the Run fence."""
        if (model_requests not in (0, 1) or tool_calls not in (0, 1) or estimated_input_tokens < 0
                or type(reserved_output_tokens) is not int or reserved_output_tokens < 0
                or reserved_output_tokens and (not isinstance(output_reservation_id, str)
                                                or not output_reservation_id)):
            raise ValueError('Invalid Run usage increment.')
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id)
            counters = dict(row.usage_counters or {})
            requests = int(counters.get('model_requests', 0))
            tools = int(counters.get('tool_calls', 0))
            tokens = int(counters.get('estimated_input_tokens', 0))
            output_tokens = int(counters.get('output_tokens', 0))
            reservations = dict(counters.get('model_output_reservations', {}))
            if reserved_output_tokens and output_reservation_id in reservations:
                raise RunResourceLimitExceeded('Duplicate model output reservation.')
            if requests + model_requests > max_model_requests:
                raise RunResourceLimitExceeded('Model request limit reached.')
            total_tokens = tokens + output_tokens + sum(reservations.values())
            if total_tokens + estimated_input_tokens + reserved_output_tokens > max_input_tokens:
                raise RunResourceLimitExceeded('Cumulative token limit reached.')
            if tools + tool_calls > max_tool_calls:
                raise RunResourceLimitExceeded('Tool call limit reached.')
            # 每次实际派发先在同一行锁事务中预留压力费用。未知回执不释放。
            limit = counters.get('cost_limit_micros')
            if limit is not None and model_requests:
                rates = counters.get('cost_rates')
                if not rates:
                    raise RunResourceLimitExceeded('Run cost rates are unavailable.')
                cost = estimated_input_tokens * rates['input'] + reserved_output_tokens * rates['output']
                if int(counters.get('cost_reserved_micros', 0)) + cost > limit:
                    raise RunResourceLimitExceeded('Run cost limit reached.')
                counters['cost_reserved_micros'] = int(counters.get('cost_reserved_micros', 0)) + cost
            counters['model_requests'] = requests + model_requests
            counters['tool_calls'] = tools + tool_calls
            counters['estimated_input_tokens'] = tokens + estimated_input_tokens
            if reserved_output_tokens:
                reservations[output_reservation_id] = reserved_output_tokens
                counters['model_output_reservations'] = reservations
                counters['reserved_output_tokens'] = sum(reservations.values())
            row.usage_counters = counters
            db.flush()
            return counters

    def settle_model_output(self, actor, context_id, session_id, run_id, *, fence: int,
                            output_reservation_id: str, reserved_output_tokens: int,
                            actual_output_tokens: int):
        """结算已收到的输出用量；未知回执保留预留，不允许重复释放预算。"""
        if (not isinstance(output_reservation_id, str) or not output_reservation_id
                or type(reserved_output_tokens) is not int or reserved_output_tokens < 0
                or type(actual_output_tokens) is not int or actual_output_tokens < 0):
            raise ValueError('Invalid model output settlement.')
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id)
            counters = dict(row.usage_counters or {})
            reservations = dict(counters.get('model_output_reservations', {}))
            settled = dict(counters.get('settled_model_outputs', {}))
            previous = settled.get(output_reservation_id)
            if previous is not None:
                if previous != actual_output_tokens:
                    raise RunResourceLimitExceeded('Model output settlement conflicts with prior usage.')
                return counters
            if reservations.get(output_reservation_id) != reserved_output_tokens:
                raise RunResourceLimitExceeded('Model output reservation is unavailable.')
            if actual_output_tokens > reserved_output_tokens:
                raise RunResourceLimitExceeded('Model output exceeded its reserved token limit.')
            reservations.pop(output_reservation_id)
            if counters.get('cost_limit_micros') is not None:
                # 仅有明确回执才能释放未使用的输出预留。
                counters['cost_reserved_micros'] -= (
                    reserved_output_tokens - actual_output_tokens
                ) * counters['cost_rates']['output']
            settled[output_reservation_id] = actual_output_tokens
            counters['model_output_reservations'] = reservations
            counters['reserved_output_tokens'] = sum(reservations.values())
            counters['settled_model_outputs'] = settled
            counters['output_tokens'] = int(counters.get('output_tokens', 0)) + actual_output_tokens
            row.usage_counters = counters
            db.flush()
            return counters

    def reserve_count_request(self, actor, context_id, session_id, run_id, *, fence,
                              max_requests, max_input_tokens):
        """计数接口也可能收费，派发前按输入硬上限预留，未知回执保留。"""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id)
            counters = dict(row.usage_counters or {})
            count = int(counters.get('count_requests', 0))
            if count >= max_requests:
                raise RunResourceLimitExceeded('Token count request limit reached.')
            limit = counters.get('cost_limit_micros')
            rates = counters.get('cost_rates')
            if limit is not None:
                if not rates:
                    raise RunResourceLimitExceeded('Run cost rates are unavailable.')
                reserved = int(counters.get('cost_reserved_micros', 0)) + max_input_tokens * rates['input']
                if reserved > limit:
                    raise RunResourceLimitExceeded('Run cost limit reached.')
                counters['cost_reserved_micros'] = reserved
            identity = uuid4().hex
            pending = dict(counters.get('count_reservations', {}))
            pending[identity] = max_input_tokens
            counters['count_reservations'] = pending
            counters['count_requests'] = count + 1
            row.usage_counters = counters
            db.flush()
            return identity

    def settle_count_request(self, actor, context_id, session_id, run_id, *, fence, identity, actual):
        if type(actual) is not int or actual < 0:
            raise RunResourceLimitExceeded('Invalid count receipt.')
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id)
            counters = dict(row.usage_counters or {})
            pending = dict(counters.get('count_reservations', {}))
            reserved = pending.get(identity)
            if reserved is None or actual > reserved:
                raise RunResourceLimitExceeded('Invalid count reservation.')
            pending.pop(identity)
            counters['count_reservations'] = pending
            if counters.get('cost_limit_micros') is not None:
                counters['cost_reserved_micros'] -= (reserved - actual) * counters['cost_rates']['input']
            row.usage_counters = counters
            db.flush()

    def preparation_basis(self, actor, context_id, session_id, *, mentions=(), editable_target_page_id=None,
                          editable_anchor=None, edit_scope=None):
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id, session_id=session_id) as db:
            basis, frozen = self.sessions.prepare_run_basis_in_uow(
                db, actor, context_id, session_id, capability_ids=(), mentions=mentions,
                editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
            )
            return basis, frozen, self.history_version_in_uow(db, session_id)

    @staticmethod
    def history_version_in_uow(db, session_id):
        return db.get_one(SessionRow, session_id).history_version

    def admit(
        self, actor: ActorIdentity, context_id: UUID, session_id: UUID, submission_id: UUID,
        *, capability_ids: tuple[str, ...] | None = (), basis_guard=None,
        mode_override: str | None = None, mentions: tuple[tuple[UUID, str], ...] = (),
        web_enabled: bool | None = None, editable_target_page_id: UUID | None = None, editable_anchor=None, edit_scope=None,
    ) -> AdmissionResult:
        # The existing Session UoW holds Workspace → Context → Session locks.
        with self.sessions._uow(
            actor.owner_id, actor.workspace_id, context_id, session_id=session_id, write=True,
        ) as db:
            previous = db.scalar(select(AgentRunRow).where(
                AgentRunRow.owner_id == actor.owner_id, AgentRunRow.session_id == session_id,
                AgentRunRow.submission_id == submission_id,
            ).with_for_update())
            if previous is not None:
                self._recover_expired_in_uow(db, previous, self._database_now(db))
                return AdmissionResult(previous.id, previous.status, True)
            now = self._database_now(db)
            expired_candidates = db.scalars(select(AgentRunRow).where(
                AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_([state.value for state in ACTIVE_RUN_STATES]),
            ).with_for_update()).all()
            for candidate in expired_candidates:
                self._recover_expired_in_uow(db, candidate, now)
            active = db.scalar(select(AgentRunRow.id).where(
                AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_([state.value for state in ACTIVE_RUN_STATES]),
            ))
            if active is not None:
                raise RunAdmissionConflict("此会话已有进行中的 Run。")

            basis, frozen = self.sessions.prepare_run_basis_in_uow(
                db, actor, context_id, session_id, capability_ids=capability_ids or (), mentions=mentions,
                editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
            )
            if mode_override is not None:
                if mode_override != 'editing':
                    raise RunAdmissionConflict('Unsupported run mode override.')
                basis = basis.model_copy(update={'mode': mode_override})
            if basis_guard is not None:
                basis_guard(db, basis, frozen)
            if capability_ids is None:
                if web_enabled is True and basis.mode not in {"research", "editing"}:
                    raise RunAdmissionConflict("Public web research is available only in Editing or Research mode.")
                mode_policy = basis.search_policy[basis.mode]
                approved = list(BASE_TOOLS)
                if basis.mode == "curator":
                    approved.extend(CURATOR_TOOLS)
                if mode_policy["scope_mode"] != "disabled":
                    if mode_policy["keyword_enabled"]:
                        approved.append(SEARCH_TOOLS["keyword"])
                    if mode_policy["semantic_enabled"]:
                        approved.append(SEARCH_TOOLS["semantic"])
                approved.append(CANDIDATE_TOOLS[0])
                if basis.mode == "editing" and basis.edit_scope:
                    approved.append(EDIT_TOOL[basis.edit_scope])
                if basis.mode in {"research", "editing"} and web_enabled is not False:
                    approved.extend(WEB_TOOLS)
                capability_ids = tuple(approved)
                basis = basis.model_copy(update={"capability_ids": capability_ids})
            elif (set(capability_ids) & set(EDIT_TOOL.values())) - {EDIT_TOOL.get(basis.edit_scope)}:
                raise RunAdmissionConflict("Candidate capability outside the frozen scope.")
            # Recompute for every Session variant with the final server-approved
            # capability set. The placeholder basis above must never define the
            # frozen fingerprint, including legacy/context-backed Sessions.
            basis, frozen = self.sessions.prepare_run_basis_in_uow(
                db, actor, context_id, session_id,
                capability_ids=tuple(capability_ids or ()), mentions=mentions,
                editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
            )
            if mode_override is not None:
                basis = basis.model_copy(update={"mode": mode_override})
            session = db.get_one(SessionRow, session_id)
            snapshot = db.get(RunInputSnapshotRow, basis.context_snapshot_id)
            if snapshot is None:
                db.add(RunInputSnapshotRow(
                    id=basis.context_snapshot_id, owner_id=actor.owner_id,
                    workspace_id=actor.workspace_id, session_id=session_id, schema_version=2,
                    basis={
                        "session_config_version": basis.session_config_version,
                        "session_goal": frozen.snapshot.goal,
                        "session_instructions": frozen.snapshot.instructions,
                        "mode_id": basis.mode,
                        "capability_ids": list(basis.capability_ids),
                        "web_enabled": "web_search" in basis.capability_ids and "web_read" in basis.capability_ids,
                        "search_policy": basis.search_policy,
                        "selectors": [
                            {"node_id": str(node_id), "kind": kind}
                            for node_id, kind in mentions
                        ],
                        "sources": [item.model_dump(mode="json") for item in basis.effective_sources],
                        "edit_scope": basis.edit_scope,
                        "editable_target": basis.editable_target.model_dump(mode="json")
                        if basis.editable_target else None,
                    },
                    fingerprint=basis.context_snapshot_fingerprint,
                ))
                # Both SQLite's 0015 trigger and PostgreSQL's composite FK
                # require the immutable basis row to exist before the Run row.
                db.flush()
            sources = [source.model_dump(mode="json") for source in basis.effective_sources]
            policy = {
                "modes": basis.search_policy,
                "scopes": [scope.model_dump(mode="json") for scope in frozen.scopes],
                "focus": [item.model_dump(mode="json") for item in frozen.focus],
                "selector_origins": {},
            }
            if basis.mode == "curator":
                nodes = self.sessions._active_tree(db, actor.workspace_id)
                folder_roots = {node_id for node_id, kind in mentions if kind == "folder"}
                page_roots = {node_id for node_id, kind in mentions if kind == "page"}
                authorized_folders = set()
                for node in nodes.values():
                    if node.kind != "folder":
                        continue
                    if not mentions:
                        authorized_folders.add(node.id)
                        continue
                    current, visited = node.id, set()
                    while current in nodes and current not in visited:
                        if current in folder_roots:
                            authorized_folders.add(node.id)
                            break
                        visited.add(current)
                        current = nodes[current].parent_id
                for page_id in page_roots:
                    current, visited = nodes[page_id].parent_id, set()
                    while current in nodes and current not in visited:
                        visited.add(current)
                        authorized_folders.add(current)
                        current = nodes[current].parent_id
                # 保存准入时可见的目录身份；后续新建的目录不能进入已冻结的 Run。
                policy["curator_folder_ids"] = sorted(str(node_id) for node_id in authorized_folders)
            row = AgentRunRow(
                id=uuid4(), owner_id=actor.owner_id, workspace_id=actor.workspace_id,
                context_id=context_id, session_id=session_id, submission_id=submission_id,
                status="created", created_at=now, deadline_at=now + timedelta(minutes=self.deadline_minutes),
                context_snapshot_id=basis.context_snapshot_id,
                context_snapshot_fingerprint=basis.context_snapshot_fingerprint,
                expected_history_version=session.history_version,
                context_config_version=basis.context_config_version,
                session_config_version=basis.session_config_version,
                session_override_version=basis.session_override_version,
                selected_mode_id=basis.mode, capability_ids=list(basis.capability_ids),
                search_policy=policy, frozen_sources=sources,
                run_input_snapshot_id=basis.context_snapshot_id,
                process_instance_id=self.process_instance_id, fence=1,
                lease_expires_at=now + timedelta(seconds=30), heartbeat_at=now,
                # 预算配置随 Run 冻结；后续设置变更不会抬高已准入运行的费用上限。
                usage_counters=(
                    {'cost_limit_micros': self.max_cost_micros, 'cost_rates': self.cost_rates}
                    if self.max_cost_micros is not None else {}
                ),
            )
            db.add(row)
            db.flush()
            return AdmissionResult(
                row.id, row.status, False, row.expected_history_version, basis, frozen,
                frozen.snapshot.goal, frozen.snapshot.instructions,
            )

    def _database_now(self, db):
        if self.engine.dialect.name == "postgresql":
            return db.scalar(select(func.clock_timestamp()))
        value = db.scalar(select(func.strftime("%Y-%m-%d %H:%M:%f", "now")))
        return datetime.fromisoformat(value).replace(tzinfo=UTC)

    def _recover_expired_in_uow(self, db, row: AgentRunRow, now: datetime) -> bool:
        """Reconcile an expired Run under its ordered Session/Run write boundary."""
        if row.status not in {state.value for state in ACTIVE_RUN_STATES}:
            return False
        lease, deadline = row.lease_expires_at, row.deadline_at
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=UTC)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        if lease > now and deadline > now:
            return False
        if row.status == "committing":
            turn = db.scalar(select(SessionTurnRow).where(
                SessionTurnRow.session_id == row.session_id,
                SessionTurnRow.run_id == row.id,
            ))
            if turn is not None:
                # 进程可能在部分产物提交后丢失响应，不能将部分完成升级为成功。
                row.status = "partial" if row.terminal_code == RunTerminalCode.PARTIAL_RESULT.value else "succeeded"
                row.committed_turn_id = turn.id
                row.durable_result_digest = turn.commit_digest
            else:
                row.status = "failed"
                row.terminal_code = "orphaned"
        else:
            row.status = "failed"
            row.terminal_code = "timed_out" if deadline <= now else "orphaned"
        row.finished_at = now
        db.flush()
        return True

    def require_fence_in_uow(self, db, run_id: UUID, *, fence: int, session_id: UUID,
                             allow_cancel_requested: bool = False,
                             allowed_states: frozenset[str] | None = None) -> AgentRunRow:
        """Call only after locking Workspace, Context, and Session in the same UoW."""
        row = db.scalar(select(AgentRunRow).where(
            AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
        ).with_for_update())
        now = self._database_now(db)
        if row is None:
            raise RunFenceLost
        lease = row.lease_expires_at
        deadline = row.deadline_at
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=UTC)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        if (row.process_instance_id != self.process_instance_id or row.fence != fence
                or row.status not in {state.value for state in ACTIVE_RUN_STATES}
                or (allowed_states is not None and row.status not in allowed_states)
                or (row.cancel_requested_at is not None and not allow_cancel_requested)
                or lease <= now or deadline <= now):
            raise RunFenceLost
        return row

    def heartbeat(self, actor, context_id, session_id, run_id, *, fence: int) -> bool:
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            now = self._database_now(db)
            postgres = self.engine.dialect.name == "postgresql"
            db_now = func.clock_timestamp() if postgres else func.julianday("now")
            lease = AgentRunRow.lease_expires_at if postgres else func.julianday(AgentRunRow.lease_expires_at)
            deadline = AgentRunRow.deadline_at if postgres else func.julianday(AgentRunRow.deadline_at)
            result = db.execute(update(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
                AgentRunRow.process_instance_id == self.process_instance_id,
                AgentRunRow.fence == fence,
                AgentRunRow.status.in_([state.value for state in ACTIVE_RUN_STATES]),
                AgentRunRow.cancel_requested_at.is_(None),
                lease > db_now, deadline > db_now,
            ).values(lease_expires_at=now + timedelta(seconds=30), heartbeat_at=now))
            return result.rowcount == 1

    def read_full_focus(self, actor, context_id, session_id, run_id, *, fence: int):
        """Fence, current Workspace authorization and exact body read share one short UoW."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id,
                                            allowed_states=frozenset({"preparing", "running"}))
            sources = {item["page_id"]: item for item in row.frozen_sources}
            focus = row.search_policy.get("focus", [])
            full_ids = [item["page_id"] for item in focus if item["injection_mode"] == "full"]
            if len(full_ids) != len(set(full_ids)) or any(page_id not in sources for page_id in full_ids):
                raise SourceUnavailable
            refs = tuple((UUID(page_id), UUID(sources[page_id]["revision_id"])) for page_id in full_ids)
            contents = read_exact_revisions_in_uow(db, actor, refs)
            return tuple(content.model_copy(update={"title_snapshot": sources[str(content.page_id)]["title_snapshot"]})
                         for content in contents)

    @staticmethod
    def validate_ledger_in_uow(db, actor, row: AgentRunRow, ledger: SourceLedger) -> None:
        sources = {item["page_id"]: item for item in row.frozen_sources}
        input_snapshot = db.get(RunInputSnapshotRow, row.run_input_snapshot_id)
        editable_target = input_snapshot.basis.get("editable_target") if input_snapshot is not None else None
        focus = {item["page_id"] for item in row.search_policy.get("focus", [])}
        scopes = {item["mode_id"]: set(item["page_ids"]) for item in row.search_policy.get("scopes", [])}
        permitted = focus | scopes.get(row.selected_mode_id, set())
        refs: dict[UUID, UUID] = {}
        for entry in ledger.entries:
            if entry.source_class != "formal":
                continue
            page_id, revision_id = entry.page_id, entry.revision_id
            source = sources.get(str(page_id))
            scope_read = (source is not None and str(page_id) in permitted
                          and source["revision_id"] == str(revision_id))
            target_read = (entry.origin == "tool" and editable_target is not None
                           and editable_target.get("page_id") == str(page_id)
                           and editable_target.get("revision_id") == str(revision_id))
            if (page_id is None or revision_id is None or not (scope_read or target_read)
                    or (page_id in refs and refs[page_id] != revision_id)):
                raise SourceUnavailable
            refs[page_id] = revision_id
        read_exact_revisions_in_uow(db, actor, tuple(refs.items()))

    def status(self, actor, context_id, session_id, run_id) -> RunStatus:
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = db.scalar(select(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
            ).with_for_update())
            if row is None:
                raise SessionNotFound
            self._recover_expired_in_uow(db, row, self._database_now(db))
            return RunStatus(row.id, row.status, row.cancel_requested_at is not None, row.terminal_code,
                             (row.usage_counters or {}).get("failure") if row.status == "failed" else None)

    def current_status(self, actor, context_id, session_id) -> RunStatus | None:
        """Return the most recent owner-scoped Run without starting or replaying it."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=False) as db:
            run_id = db.scalar(select(AgentRunRow.id).where(
                AgentRunRow.owner_id == actor.owner_id,
                AgentRunRow.workspace_id == actor.workspace_id,
                AgentRunRow.context_id == context_id,
                AgentRunRow.session_id == session_id,
            ).order_by(AgentRunRow.created_at.desc(), AgentRunRow.id.desc()).limit(1))
        return self.status(actor, context_id, session_id, run_id) if run_id is not None else None

    def transition(self, actor, context_id, session_id, run_id, *, fence: int,
                   target: RunState, terminal_code: RunTerminalCode | None = None,
                   failure: dict[str, str] | None = None) -> RunStatus:
        if target in {RunState.SUCCEEDED, RunState.PARTIAL}:
            raise ValueError("Run success and partial outcomes require the atomic Turn commit.")
        if failure is not None and target != RunState.FAILED:
            raise ValueError("Only a failed Run can retain failure details.")
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id,
                                            allow_cancel_requested=True)
            require_transition(RunState(row.status), target, terminal_code)
            if row.cancel_requested_at is not None and target not in {RunState.CANCELLED, RunState.FAILED}:
                raise RunAdmissionConflict("取消请求已生效。")
            now = self._database_now(db)
            row.status = target.value
            if target == RunState.RUNNING:
                row.started_at = now
            if target in {RunState.FAILED, RunState.CANCELLED}:
                row.finished_at = now
                row.terminal_code = terminal_code.value
            if failure is not None:
                row.usage_counters = {**(row.usage_counters or {}), "failure": failure}
            db.flush()
            return RunStatus(row.id, row.status, row.cancel_requested_at is not None, row.terminal_code, failure)

    def request_cancel(self, actor, context_id, session_id, run_id) -> bool:
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            now = self._database_now(db)
            result = db.execute(update(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_(("created", "preparing", "running")),
                AgentRunRow.cancel_requested_at.is_(None),
            ).values(cancel_requested_at=now))
            return result.rowcount == 1

    def mark_orphaned(self, actor, context_id, session_id, run_id) -> bool:
        # Committing requires Turn reconciliation before failure, implemented separately.
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            now = self._database_now(db)
            postgres = self.engine.dialect.name == "postgresql"
            db_now = func.clock_timestamp() if postgres else func.julianday("now")
            lease = AgentRunRow.lease_expires_at if postgres else func.julianday(AgentRunRow.lease_expires_at)
            result = db.execute(update(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_(("created", "preparing", "running")),
                lease <= db_now,
            ).values(status="failed", terminal_code="orphaned", finished_at=now))
            return result.rowcount == 1

    def mark_timed_out(self, actor, context_id, session_id, run_id) -> bool:
        """Expire only a cancellable Run; committing needs success reconciliation."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            now = self._database_now(db)
            postgres = self.engine.dialect.name == "postgresql"
            db_now = func.clock_timestamp() if postgres else func.julianday("now")
            deadline = AgentRunRow.deadline_at if postgres else func.julianday(AgentRunRow.deadline_at)
            result = db.execute(update(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
                AgentRunRow.status.in_(("created", "preparing", "running")),
                deadline <= db_now,
            ).values(status="failed", terminal_code="timed_out", finished_at=now))
            return result.rowcount == 1

    def reconcile_expired_commit(self, actor, context_id, session_id, run_id) -> bool:
        """A committed Turn is final even if a process died before its response."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = db.scalar(select(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
            ).with_for_update())
            now = self._database_now(db)
            if row is None or row.status != "committing":
                return False
            lease = row.lease_expires_at
            if lease.tzinfo is None:
                lease = lease.replace(tzinfo=UTC)
            if lease > now:
                return False
            turn = db.scalar(select(SessionTurnRow).where(
                SessionTurnRow.session_id == session_id, SessionTurnRow.run_id == run_id,
            ))
            if turn is not None:
                row.status = "succeeded"
                row.committed_turn_id = turn.id
                row.durable_result_digest = turn.commit_digest
            else:
                row.status = "failed"
                row.terminal_code = "orphaned"
            row.finished_at = now
            db.flush()
            return True

    def commit_successful_run(self, actor, context_id, session_id, run_id, *, fence: int,
                              commit: SuccessfulTurnCommit, ledger: SourceLedger, curator_coverage=None):
        """Atomically commit eligible Turn data and the authoritative Run success state."""
        return self._commit_run_turn(actor, context_id, session_id, run_id, fence=fence,
                                     commit=commit, ledger=ledger, curator_coverage=curator_coverage,
                                     terminal_state=RunState.SUCCEEDED)

    def commit_partial_run(self, actor, context_id, session_id, run_id, *, fence: int,
                           commit: SuccessfulTurnCommit, ledger: SourceLedger, curator_coverage=None):
        """Atomically retain a validated review artifact while keeping Run explicitly non-successful."""
        if not (commit.proposals or commit.new_page_draft is not None or commit.curation_plan is not None):
            raise RunAdmissionConflict("A partial Run requires a reviewable artifact.")
        return self._commit_run_turn(actor, context_id, session_id, run_id, fence=fence,
                                     commit=commit, ledger=ledger, curator_coverage=curator_coverage,
                                     terminal_state=RunState.PARTIAL)

    def _commit_run_turn(self, actor, context_id, session_id, run_id, *, fence: int,
                         commit: SuccessfulTurnCommit, ledger: SourceLedger, curator_coverage,
                         terminal_state: RunState):
        """Reuse the exact success authorization/transaction contract for partial outcomes."""
        with self.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                                session_id=session_id, write=True) as db:
            row = db.scalar(select(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.session_id == session_id,
            ).with_for_update())
            if row is None or commit.run_id != run_id:
                raise SessionNotFound
            durable_status = terminal_state.value
            if row.status == durable_status:
                replay = self.sessions.commit_successful_turn_in_uow(db, actor, session_id, commit)
                if replay.turn_id != row.committed_turn_id:
                    raise RunAdmissionConflict("Stored Run and Turn do not match.")
                return replay
            if row.status in {"succeeded", "partial"}:
                raise RunAdmissionConflict("Run already committed with a different terminal outcome.")
            row = self.require_fence_in_uow(db, run_id, fence=fence, session_id=session_id,
                                            allowed_states=frozenset({"committing"}))
            basis = commit.basis
            expected_sources = [source.model_dump(mode="json") for source in basis.effective_sources]
            input_snapshot = db.get(RunInputSnapshotRow, row.run_input_snapshot_id)
            frozen_target = basis.editable_target.model_dump(mode="json") if basis.editable_target else None
            # Context and Workspace sources are each the root snapshot's base
            # membership. Only persistent Session selectors are deltas; a V2
            # Workspace snapshot must not be misclassified as one merely because
            # it has replaced the legacy Context snapshot.
            expected_deltas = [source for source in expected_sources
                               if source["origin"] in {"session_focus", "session_scope"}]
            if (commit.expected_history_version != row.expected_history_version
                    or basis.context_snapshot_id != row.context_snapshot_id
                    or basis.context_snapshot_fingerprint != row.context_snapshot_fingerprint
                    or basis.context_config_version != row.context_config_version
                    or basis.session_config_version != row.session_config_version
                    or basis.session_override_version != row.session_override_version
                    or basis.mode != row.selected_mode_id or list(basis.capability_ids) != row.capability_ids
                    or basis.search_policy != row.search_policy["modes"]
                    or expected_sources != row.frozen_sources
                    or input_snapshot is None
                    or input_snapshot.basis.get("editable_target") != frozen_target
                    or input_snapshot.basis.get("edit_scope") != basis.edit_scope
                    or [source.model_dump(mode="json") for source in basis.session_source_deltas] != expected_deltas):
                raise RunAdmissionConflict("Turn basis differs from the admitted Run.")
            if basis.edit_scope:
                target = basis.editable_target
                if ((commit.new_page_draft is not None and basis.edit_scope != "create")
                        or len(commit.proposals) > 1
                        or any(target is None or p.target_page_id != target.page_id
                               or p.base_revision_id != target.revision_id for p in commit.proposals)):
                    raise RunAdmissionConflict("Candidate differs from the admitted edit scope.")
            self.validate_ledger_in_uow(db, actor, row, ledger)
            formal_entries = [entry for entry in ledger.entries if entry.source_class == "formal"]
            external_entries = [entry for entry in ledger.entries if entry.source_class == "external"]
            restricted_entries = [entry for entry in ledger.entries
                                  if entry.source_class in {"transient", "sensitive", "unknown"}]
            retained_external_ids = {item.source_id for item in commit.external_evidence}
            ledger_external_ids = {entry.source_id for entry in external_entries}
            if not retained_external_ids <= ledger_external_ids:
                raise RunAdmissionConflict("Persisted external Evidence must come from this Run's Web Read.")
            if restricted_entries and (commit.assistant_message.content is not None or commit.proposals
                                       or commit.new_page_draft is not None or commit.curation_plan is not None):
                raise RunAdmissionConflict("Derived content depends on transient or unclassified input.")
            if ledger.entries and commit.model_history.retention_state != "omitted":
                raise RunAdmissionConflict("Run history with source or tool material must be omitted.")
            if any(not entry.retainable and entry.source_class != "external_lead"
                   for entry in ledger.entries) and commit.user_message.content is not None:
                raise RunAdmissionConflict("Transient or sensitive user input cannot enter durable history.")
            if formal_entries:
                formal_refs = {(entry.page_id, entry.revision_id) for entry in formal_entries}
                if any(not entry.retainable for entry in formal_entries):
                    raise RunAdmissionConflict("A formal source is not eligible for derived content retention.")
                if commit.assistant_message.content is not None:
                    if (commit.assistant_message.retention_state != "source_bound"
                            or set(commit.assistant_message.source_refs) != formal_refs):
                        raise RunAdmissionConflict("The answer is not bound to every model-visible formal source.")
                    if commit.model_history.retention_state != "omitted":
                        raise RunAdmissionConflict("Native history containing formal source data must be omitted.")
                for proposal in commit.proposals:
                    declared = {(item.page_id, item.revision_id) for item in proposal.required_sources}
                    if proposal.retention_class != "source_bound" or not formal_refs <= declared:
                        raise RunAdmissionConflict("Proposal provenance does not cover every model-visible source.")
                if commit.new_page_draft is not None:
                    draft_refs = {(item.page_id, item.revision_id)
                                  for item in commit.new_page_draft.formal_sources}
                    # 目录浏览只暴露标题和路径，不进入正文来源清单。新文档的
                    # 来源契约只要求覆盖实际可引用的正文资料，防止把浏览线索
                    # 当成正文引用，同时保留所有已读/检索正文的冻结 Revision。
                    draft_required_refs = {
                        (entry.page_id, entry.revision_id) for entry in formal_entries
                        if entry.evidence_eligible
                    }
                    if draft_refs != draft_required_refs:
                        raise RunAdmissionConflict(
                            "New Page draft provenance must cover every model-visible content source."
                        )
            allowed_evidence = {
                (entry.page_id, entry.revision_id, entry.granularity, entry.spans)
                for entry in ledger.entries if entry.source_class == "formal"
                and entry.retainable and entry.evidence_eligible
            }
            if any((item.page_id, item.revision_id, item.granularity, item.spans) not in allowed_evidence
                   for item in commit.evidence):
                raise RunAdmissionConflict("Evidence is not backed by the Run source ledger.")
            if commit.new_page_draft is not None:
                draft_external = set(commit.new_page_draft.external_source_ids)
                if draft_external != retained_external_ids:
                    raise RunAdmissionConflict(
                        "New Page draft provenance must cover every model-visible external source."
                    )
            if commit.curation_plan is not None:
                if row.selected_mode_id != "curator" or "stage_curation_plan" not in row.capability_ids:
                    raise RunAdmissionConflict("Curation plans require an approved Curator Run capability.")
                eligible_refs = {(entry.page_id, entry.revision_id) for entry in formal_entries
                                 if entry.retainable and entry.evidence_eligible}
                if any((source.page_id, source.revision_id) not in eligible_refs
                       for action in commit.curation_plan.actions for source in action.sources):
                    raise RunAdmissionConflict("Every Curation action must be backed by eligible Run source content.")
            result = self.sessions.commit_successful_turn_in_uow(
                db, actor, session_id, commit, frozen_selector_origins={},
            )
            if curator_coverage is not None:
                from .agent_runtime.curator_coverage import decode_curator_counters
                if row.selected_mode_id != 'curator' or decode_curator_counters(curator_coverage) is None:
                    raise RunAdmissionConflict('Invalid Curator coverage metadata.')
                # 与成功 Turn 同事务保存；旧 Run 无此版本标记时覆盖情况是未知。
                row.usage_counters = {**row.usage_counters, **curator_coverage}
            finished_at = self._database_now(db)
            digest = db.get_one(SessionTurnRow, result.turn_id).commit_digest
            row.status = durable_status
            row.terminal_code = (RunTerminalCode.PARTIAL_RESULT.value
                                 if terminal_state == RunState.PARTIAL else None)
            row.finished_at = finished_at
            row.committed_turn_id = result.turn_id
            row.durable_result_digest = digest
            db.flush()
            return result
