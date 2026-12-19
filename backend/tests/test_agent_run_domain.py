from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from folio.agent_runtime.contracts import ActorIdentity
from folio.session_domain import SessionRunBasis
from folio.agent_runtime.run_domain import (
    FrozenRunDescriptor,
    RunFence,
    RunState,
    RunTerminalCode,
    ACTIVE_RUN_STATES,
    can_request_cancellation,
    is_lease_renewable,
    require_transition,
)


@pytest.mark.parametrize(
    ("current", "target", "terminal_code"),
    [
        (RunState.CREATED, RunState.PREPARING, None),
        (RunState.CREATED, RunState.FAILED, RunTerminalCode.EXECUTION_FAILED),
        (RunState.CREATED, RunState.CANCELLED, RunTerminalCode.USER_CANCELLED),
        (RunState.PREPARING, RunState.RUNNING, None),
        (RunState.PREPARING, RunState.FAILED, RunTerminalCode.EXECUTION_FAILED),
        (RunState.PREPARING, RunState.CANCELLED, RunTerminalCode.USER_CANCELLED),
        (RunState.RUNNING, RunState.COMMITTING, None),
        (RunState.RUNNING, RunState.FAILED, RunTerminalCode.EXECUTION_FAILED),
        (RunState.RUNNING, RunState.CANCELLED, RunTerminalCode.DISCONNECTED),
        (RunState.COMMITTING, RunState.SUCCEEDED, None),
        (RunState.COMMITTING, RunState.PARTIAL, RunTerminalCode.PARTIAL_RESULT),
        (RunState.COMMITTING, RunState.FAILED, RunTerminalCode.COMMIT_FAILED),
    ],
)
def test_run_domain_allows_only_declared_lifecycle_edges(current, target, terminal_code):
    require_transition(current, target, terminal_code)


@pytest.mark.parametrize("terminal", [RunState.SUCCEEDED, RunState.PARTIAL, RunState.FAILED, RunState.CANCELLED])
def test_terminal_run_states_are_irreversible(terminal):
    for target in RunState:
        with pytest.raises(ValueError, match="终态"):
            require_transition(terminal, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RunState.CREATED, RunState.RUNNING),
        (RunState.PREPARING, RunState.COMMITTING),
        (RunState.RUNNING, RunState.PREPARING),
        (RunState.COMMITTING, RunState.CANCELLED),
    ],
)
def test_run_domain_rejects_skipped_or_unsafe_edges(current, target):
    with pytest.raises(ValueError):
        require_transition(current, target)


def test_orphan_failure_requires_safe_terminal_code_and_active_state():
    require_transition(RunState.RUNNING, RunState.FAILED, RunTerminalCode.ORPHANED)
    with pytest.raises(ValueError):
        require_transition(RunState.SUCCEEDED, RunState.FAILED, RunTerminalCode.ORPHANED)
    with pytest.raises(ValueError):
        require_transition(RunState.RUNNING, RunState.FAILED, "raw provider error")


def test_partial_terminal_requires_partial_result_code_and_is_not_success():
    require_transition(RunState.COMMITTING, RunState.PARTIAL, RunTerminalCode.PARTIAL_RESULT)
    with pytest.raises(ValueError):
        require_transition(RunState.COMMITTING, RunState.PARTIAL, RunTerminalCode.EXECUTION_FAILED)
    assert RunState.PARTIAL not in ACTIVE_RUN_STATES


def test_cancellation_is_not_available_after_committing():
    assert can_request_cancellation(RunState.CREATED)
    assert can_request_cancellation(RunState.PREPARING)
    assert can_request_cancellation(RunState.RUNNING)
    assert not can_request_cancellation(RunState.COMMITTING)
    assert not can_request_cancellation(RunState.SUCCEEDED)


def test_expired_lease_cannot_be_renewed_even_before_replacement_claims_it():
    now = datetime.now(UTC)
    assert is_lease_renewable(RunState.RUNNING, now, now + timedelta(seconds=1))
    assert not is_lease_renewable(RunState.RUNNING, now, now)
    assert not is_lease_renewable(RunState.RUNNING, now, now - timedelta(seconds=1))
    assert is_lease_renewable(RunState.COMMITTING, now, now + timedelta(seconds=1))


def test_run_fence_and_frozen_descriptor_are_stable_and_content_free():
    owner_id, workspace_id = uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
    basis = SessionRunBasis(
        context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
        context_config_version=1, session_config_version=2, session_override_version=3,
        mode="research", capability_ids=("knowledge.read", "search.keyword"),
        search_policy={"research": {"keyword_enabled": True, "semantic_enabled": False}},
    )
    descriptor = FrozenRunDescriptor(
        actor=actor,
        basis=basis,
        expected_history_version=0,
    )
    assert FrozenRunDescriptor.model_validate_json(descriptor.model_dump_json()) == descriptor
    assert "prompt" not in FrozenRunDescriptor.model_fields
    now = datetime.now(UTC)
    fence = RunFence(process_instance_id=uuid4(), fence=4,
                     lease_expires_at=now + timedelta(seconds=10),
                     deadline_at=now + timedelta(minutes=5))
    assert fence.fence > 0
    assert RunState.RUNNING in ACTIVE_RUN_STATES
