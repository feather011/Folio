from __future__ import annotations

from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from .contracts import ActorIdentity, FrozenRunSnapshot, ModeDefinition, ModeSelection, select_mode


class ContextSnapshotPort(Protocol):
    """Later Context domain implementation; must authorize and freeze explicit sources."""

    def create_run_snapshot(self, actor: ActorIdentity, context_id: UUID) -> FrozenRunSnapshot: ...


class AgentRunApplicationService:
    """Validates trusted run identity/snapshot before handing off to an adapter."""

    def __init__(
        self,
        contexts: ContextSnapshotPort,
        modes: tuple[ModeDefinition, ...],
        recommender: Callable[[str, tuple[ModeDefinition, ...]], str],
    ):
        self._contexts = contexts
        self._modes = modes
        self._recommender = recommender

    def prepare(
        self,
        actor: ActorIdentity,
        context_id: UUID,
        prompt: str,
        requested_mode_id: str | None = None,
    ) -> tuple[FrozenRunSnapshot, ModeSelection]:
        snapshot = self._contexts.create_run_snapshot(actor, context_id)
        if snapshot.workspace_id != actor.workspace_id or snapshot.context_id != context_id:
            raise PermissionError("Context does not belong to the authenticated Workspace.")
        recommended = self._recommender(prompt, self._modes)
        selected = select_mode(self._modes, recommended, requested_mode_id)
        return snapshot, selected
