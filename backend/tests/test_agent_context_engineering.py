from datetime import UTC, datetime
from uuid import uuid4

import pytest

from folio.agent_runtime.context_engineering import effective_run_snapshot, prepare_full_focus
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.source_ledger import SourceLedger
from folio.context_domain import (ContextBudget, ContextSnapshotValue, FocusMembership,
                                  FrozenRunSnapshot, PageRevisionRef, ScopeMembership, TransientSource)
from folio.context_service import ContextBudgetExceeded, ContextBudgetUnavailable, FrozenPageContent
from folio.session_domain import FrozenSource, SessionRunBasis


def test_run_uses_session_frozen_revision_and_keeps_shared_snapshot_unchanged():
    workspace, owner, context, page = uuid4(), uuid4(), uuid4(), uuid4()
    shared_revision, session_revision = uuid4(), uuid4()
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    shared = ContextSnapshotValue(
        id=uuid4(), context_id=context, workspace_id=workspace, config_version=1,
        fingerprint="f" * 64, created_at=datetime.now(UTC),
        pages=(PageRevisionRef(page_id=page, revision_id=shared_revision, revision_number=1,
                               title_snapshot="page"),),
    )
    frozen = FrozenRunSnapshot(snapshot=shared, focus=(FocusMembership(page_id=page, injection_mode="full"),),
                               scopes=(ScopeMembership(mode_id="research", page_ids=(page,)),), policies=())
    source = FrozenSource(page_id=page, revision_id=session_revision, revision_number=2,
                          title_snapshot="page", origin="session_focus", selector_ids=(uuid4(),),
                          injection_mode="full")
    basis = SessionRunBasis(context_snapshot_id=shared.id, context_snapshot_fingerprint=shared.fingerprint,
                            context_config_version=1, session_config_version=1, session_override_version=1,
                            mode="research", capability_ids=(), search_policy={}, effective_sources=(source,))
    run = effective_run_snapshot(actor, basis, frozen)
    assert run.snapshot.pages[0].revision_id == session_revision
    assert shared.pages[0].revision_id == shared_revision
    assert run.snapshot.id == shared.id
    with pytest.raises(PermissionError):
        effective_run_snapshot(actor.model_copy(update={"workspace_id": uuid4()}), basis, frozen)
    with pytest.raises(ValueError):
        effective_run_snapshot(actor, basis.model_copy(update={"effective_sources": ()}), frozen)


def test_complete_focus_budget_fails_without_partial_ledger_entries():
    contents = tuple(FrozenPageContent(page_id=uuid4(), revision_id=uuid4(), revision_number=1,
                                       title_snapshot=f"page {i}", blocks=({"text": "long text"},))
                     for i in range(2))
    budget = ContextBudget(model_id="test", max_input_tokens=100, reserved_output_tokens=10,
                           estimated_input_tokens=0, estimator_id="test", trusted=True)

    class Estimator:
        trusted = True
        estimator_id = "test"

        def __init__(self, count):
            self.count = count

        def count_tokens(self, _value):
            return self.count

    ledger = SourceLedger()
    with pytest.raises(ContextBudgetExceeded):
        prepare_full_focus(contents, base_prompt="question", transient=(), budget=budget,
                           estimator=Estimator(91), ledger=ledger)
    assert ledger.entries == ()
    with pytest.raises(ContextBudgetUnavailable):
        prepare_full_focus(contents, base_prompt="question", transient=(), budget=budget,
                           estimator=None, ledger=ledger)
    assert ledger.entries == ()
    transient = (TransientSource(source_id=uuid4(), kind="pasted_text", text="private"),)
    result = prepare_full_focus(contents, base_prompt="question", transient=transient,
                                budget=budget, estimator=Estimator(30), ledger=ledger)
    assert result.estimated_input_tokens == 30 and len(ledger.entries) == 3
    assert all(not hasattr(entry, "text") for entry in ledger.entries)
