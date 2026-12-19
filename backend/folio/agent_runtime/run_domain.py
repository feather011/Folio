"""Pure Run lifecycle contracts; persistence and database time belong to the service layer."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import ActorIdentity
from ..session_domain import SessionRunBasis


class RunState(StrEnum):
    CREATED = "created"
    PREPARING = "preparing"
    RUNNING = "running"
    COMMITTING = "committing"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_RUN_STATES = frozenset(
    {RunState.CREATED, RunState.PREPARING, RunState.RUNNING, RunState.COMMITTING}
)
TERMINAL_RUN_STATES = frozenset({RunState.SUCCEEDED, RunState.PARTIAL, RunState.FAILED, RunState.CANCELLED})


class RunTerminalCode(StrEnum):
    USER_CANCELLED = "user_cancelled"
    DISCONNECTED = "disconnected"
    TIMED_OUT = "timed_out"
    ORPHANED = "orphaned"
    EXECUTION_FAILED = "execution_failed"
    SOURCE_UNAVAILABLE = "source_unavailable"
    AUTHORIZATION_REVOKED = "authorization_revoked"
    BUDGET_EXCEEDED = "budget_exceeded"
    COMMIT_FAILED = "commit_failed"
    PARTIAL_RESULT = "partial_result"


_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.CREATED: frozenset({RunState.PREPARING, RunState.FAILED, RunState.CANCELLED}),
    RunState.PREPARING: frozenset({RunState.RUNNING, RunState.FAILED, RunState.CANCELLED}),
    RunState.RUNNING: frozenset({RunState.COMMITTING, RunState.FAILED, RunState.CANCELLED}),
    RunState.COMMITTING: frozenset({RunState.SUCCEEDED, RunState.PARTIAL, RunState.FAILED}),
    RunState.SUCCEEDED: frozenset(),
    RunState.FAILED: frozenset(),
    RunState.CANCELLED: frozenset(),
}


def require_transition(
    current: RunState,
    target: RunState,
    terminal_code: RunTerminalCode | str | None = None,
) -> None:
    """Validate one state edge without making persistence or authorization decisions."""
    if current not in _TRANSITIONS or target not in _TRANSITIONS[current]:
        if current in TERMINAL_RUN_STATES:
            raise ValueError("Run 终态不可逆。")
        raise ValueError(f"不允许 Run 状态转换：{current.value} → {target.value}。")

    if target == RunState.SUCCEEDED:
        if terminal_code is not None:
            raise ValueError("成功 Run 不得包含失败或取消终态代码。")
        return
    if target == RunState.PARTIAL:
        if terminal_code != RunTerminalCode.PARTIAL_RESULT:
            raise ValueError("部分完成 Run 必须使用 partial_result 终态代码。")
        return
    if target not in TERMINAL_RUN_STATES:
        if terminal_code is not None:
            raise ValueError("非终态 Run 不得包含终态代码。")
        return
    if terminal_code is None:
        raise ValueError("Run 进入失败或取消终态时必须使用安全终态代码。")
    try:
        code = RunTerminalCode(terminal_code)
    except ValueError as error:
        raise ValueError("Run 终态代码不在允许列表中。") from error
    if target == RunState.CANCELLED and code not in {
        RunTerminalCode.USER_CANCELLED,
        RunTerminalCode.DISCONNECTED,
    }:
        raise ValueError("取消 Run 只能使用取消类终态代码。")
    if target == RunState.FAILED and code in {
        RunTerminalCode.USER_CANCELLED,
        RunTerminalCode.DISCONNECTED,
    }:
        raise ValueError("失败 Run 不能使用取消类终态代码。")


def can_request_cancellation(state: RunState) -> bool:
    """Committing wins the cancel race; its DB commit is the terminal source of truth."""
    return state in {RunState.CREATED, RunState.PREPARING, RunState.RUNNING}


def is_lease_renewable(state: RunState, database_now: datetime, lease_expires_at: datetime) -> bool:
    """A heartbeat is eligible only while an active lease is strictly unexpired."""
    if database_now.tzinfo is None or lease_expires_at.tzinfo is None:
        raise ValueError("Lease 时间必须包含时区。")
    return state in ACTIVE_RUN_STATES and lease_expires_at > database_now


class RunFence(BaseModel):
    """Persisted claim identity; every write still requires a DB-time conditional check."""

    model_config = ConfigDict(frozen=True)

    process_instance_id: UUID
    fence: int = Field(ge=1)
    lease_expires_at: datetime
    deadline_at: datetime

    @model_validator(mode="after")
    def validate_times(self):
        if self.lease_expires_at.tzinfo is None or self.deadline_at.tzinfo is None:
            raise ValueError("Run lease 与截止时间必须包含时区。")
        if self.deadline_at <= self.lease_expires_at:
            raise ValueError("Run 截止时间必须晚于当前 lease。")
        return self


class FrozenRunDescriptor(BaseModel):
    """Safe, replayable run basis. Prompts and transient source text are intentionally absent."""

    model_config = ConfigDict(frozen=True)

    actor: ActorIdentity
    basis: SessionRunBasis
    expected_history_version: int = Field(ge=0)
