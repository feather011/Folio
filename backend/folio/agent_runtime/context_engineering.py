"""Adapt frozen Folio Context and Session values without changing shared configuration."""

import json

from .contracts import ActorIdentity
from ..context_domain import (
    ContextBudget, ContextBudgetExceeded, ContextBudgetUnavailable, FrozenRunSnapshot,
    PageRevisionRef, TransientSource,
)
from .source_ledger import SourceLedger
from ..session_domain import SessionRunBasis


def effective_run_snapshot(
    actor: ActorIdentity, basis: SessionRunBasis, frozen: FrozenRunSnapshot,
) -> FrozenRunSnapshot:
    """Apply SES-01's resolved Page→Revision map to the per-Run snapshot value."""
    if (frozen.snapshot.workspace_id != actor.workspace_id
            or frozen.snapshot.id != basis.context_snapshot_id
            or frozen.snapshot.fingerprint != basis.context_snapshot_fingerprint):
        raise PermissionError("Run Context snapshot identity does not match the authenticated basis.")
    pages = tuple(PageRevisionRef(
        page_id=source.page_id, revision_id=source.revision_id,
        revision_number=source.revision_number, title_snapshot=source.title_snapshot,
    ) for source in basis.effective_sources)
    ids = {item.page_id for item in pages}
    if (any(item.page_id not in ids for item in frozen.focus)
            or any(not set(scope.page_ids).issubset(ids) for scope in frozen.scopes)):
        raise ValueError("Frozen focus or search scope references a Page outside the run basis.")
    snapshot = frozen.snapshot.model_copy(update={"pages": pages})
    return frozen.model_copy(update={"snapshot": snapshot})


def prepare_full_focus(contents, *, base_prompt: str, transient: tuple[TransientSource, ...],
                       budget: ContextBudget, estimator, ledger: SourceLedger):
    """Size the complete Focus batch before making any of it model-visible."""
    if estimator is None or not estimator.trusted or not estimator.estimator_id:
        raise ContextBudgetUnavailable
    if not budget.trusted or budget.estimator_id != estimator.estimator_id:
        raise ContextBudgetUnavailable
    rendered = [base_prompt]
    for content in contents:
        rendered.append(content.title_snapshot)
        rendered.extend(json.dumps(block, ensure_ascii=False, sort_keys=True) for block in content.blocks)
    rendered.extend(item.text for item in transient)
    count = estimator.count_tokens("\n".join(rendered))
    if type(count) is not int or count < 0:
        raise ContextBudgetUnavailable
    measured = budget.model_copy(update={"estimated_input_tokens": count})
    if count + budget.reserved_output_tokens > budget.max_input_tokens:
        raise ContextBudgetExceeded(tuple(content.page_id for content in contents), measured)
    for content in contents:
        ledger.register_formal(origin="focus", page_id=content.page_id,
                               revision_id=content.revision_id, granularity="page")
    for _ in transient:
        ledger.register_nonretainable(source_class="transient", origin="user_input")
    return measured
