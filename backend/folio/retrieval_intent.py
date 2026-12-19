"""Build the fixed V1 input identity and record it with the caller's transaction."""

from hashlib import sha256
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .retrieval_config import RetrievalConfigError, profile_from_environment
from .retrieval_models import IndexGeneration, IndexJob, PageIndexState
from .retrieval_store import DesiredInput, IndexStore, Scope, text_hash


def input_fingerprint(title: str, blocks: list[dict]) -> str:
    payload = json.dumps(
        {"title": title, "blocks": blocks}, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return sha256(payload.encode("utf-8")).hexdigest()


def record_page_intent(
    session: Session,
    workspace_id,
    page_id,
    *,
    title: str,
    revision: int,
    blocks: list[dict],
    lifecycle_change: bool = False,
) -> None:
    """Record indexing intent only for PostgreSQL; SQLite KB writes remain unchanged.

    An absent/invalid deployment pin disables the projection while keeping the
    Knowledge Base available. The Retrieval API reports its own unavailable state.
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    try:
        profile = profile_from_environment("postgresql")
    except RetrievalConfigError:
        return
    scope = Scope(workspace_id, page_id, profile.key)
    state = session.scalar(select(PageIndexState).where(
        PageIndexState.workspace_id == workspace_id,
        PageIndexState.page_id == page_id,
        PageIndexState.profile_key == profile.key,
    ).with_for_update())
    lifecycle_seq = (state.lifecycle_seq if state else 1) + int(lifecycle_change and state is not None)
    desired = DesiredInput(
        revision=revision,
        title_hash=text_hash(title),
        lifecycle_seq=lifecycle_seq,
        config_fingerprint=profile.config_fingerprint,
        input_fingerprint=input_fingerprint(title, blocks),
    )
    IndexStore(session).record_intent(scope, desired)


def revoke_page_intent(session: Session, workspace_id, page_id) -> None:
    """Make trashed Page generations immediately ineligible in the same transaction."""
    if session.get_bind().dialect.name != "postgresql":
        return
    try:
        profile_from_environment("postgresql")
    except RetrievalConfigError:
        return
    states = session.scalars(select(PageIndexState).where(
        PageIndexState.workspace_id == workspace_id, PageIndexState.page_id == page_id,
    ).order_by(PageIndexState.profile_key).with_for_update()).all()
    if not states:
        return
    store = IndexStore(session)
    now = store._now()
    for state in states:
        state.lifecycle_seq += 1
        state.intent_seq += 1
        active_id = state.active_generation_id
        active = session.scalar(select(IndexGeneration).where(IndexGeneration.id == active_id).with_for_update()) if active_id else None
        state.active_generation_id = None
        # The pointer is intentionally revoked before any cleanup work is queued.
        if active is not None:
            store._transition_generation(active, "retired", now)
        for job in session.scalars(select(IndexJob).where(
            IndexJob.workspace_id == workspace_id, IndexJob.page_id == page_id,
            IndexJob.profile_key == state.profile_key, IndexJob.kind == "index",
            IndexJob.status.in_(("queued", "running", "retry_wait")),
        ).with_for_update()).all():
            store._end_build(job, "superseded", now)
            store._transition_job(job, "superseded", now)
            job.fence += 1
