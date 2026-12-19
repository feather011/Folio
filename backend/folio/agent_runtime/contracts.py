from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

RunEventType = Literal[
    "text-delta",
    "tool-started",
    "tool-completed",
    "run-completed",
    "run-partial",
    "run-failed",
    "run-cancelled",
    "run-recovering",
    "run-recovery-completed",
    "research-progress",
]


class ActorIdentity(BaseModel):
    """Identity resolved by a trusted FastAPI authentication dependency."""

    model_config = ConfigDict(frozen=True)

    owner_id: UUID
    workspace_id: UUID


class FrozenPageRevision(BaseModel):
    """Reference to a saved Page revision captured for a single run."""

    model_config = ConfigDict(frozen=True)

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    title_snapshot: str


class FrozenRunSnapshot(BaseModel):
    """Immutable references only; persistence and authorization remain service-owned."""

    model_config = ConfigDict(frozen=True)

    context_id: UUID
    workspace_id: UUID
    captured_at: datetime
    pages: tuple[FrozenPageRevision, ...] = ()


class RetrievalRevisionMismatch(Exception):
    """Current-only Retrieval cannot substitute a Page revision frozen for a run."""


def require_current_retrieval_revision(
    frozen: FrozenPageRevision, current_revision_id: UUID
) -> None:
    if frozen.revision_id != current_revision_id:
        raise RetrievalRevisionMismatch("Page revision differs from the frozen run snapshot.")


class KnowledgeReadPort(Protocol):
    async def read_page_revision(
        self, actor: ActorIdentity, page_id: UUID, revision_id: UUID
    ) -> Any: ...


@dataclass(frozen=True)
class AgentRunDependencies:
    """In-process typed ports only; each port method remains responsible for authorization."""

    identity: ActorIdentity
    snapshot: FrozenRunSnapshot
    knowledge: KnowledgeReadPort


class ModeDefinition(BaseModel):
    """Server-registered mode metadata; this Foundation adds no product mode names."""

    model_config = ConfigDict(frozen=True)

    mode_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_.-]+$")
    available: bool = True


class ModeSelection(BaseModel):
    model_config = ConfigDict(frozen=True)

    recommended_mode_id: str
    selected_mode_id: str
    explicitly_selected: bool


class RunEvent(BaseModel):
    """Stable, versioned application event; no framework event objects cross HTTP."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    run_id: UUID
    sequence: int = Field(ge=1)
    type: RunEventType
    payload: dict[str, Any] = Field(default_factory=dict)


def select_mode(
    modes: tuple[ModeDefinition, ...],
    recommended_mode_id: str,
    requested_mode_id: str | None = None,
) -> ModeSelection:
    available = {mode.mode_id for mode in modes if mode.available}
    if recommended_mode_id not in available:
        raise ValueError("推荐模式当前不可用。")
    selected = requested_mode_id or recommended_mode_id
    if selected not in available:
        raise ValueError("所选模式当前不可用。")
    return ModeSelection(
        recommended_mode_id=recommended_mode_id,
        selected_mode_id=selected,
        explicitly_selected=requested_mode_id is not None,
    )


def make_event(run_id: UUID, sequence: int, event_type: RunEventType, **payload: Any) -> RunEvent:
    return RunEvent(run_id=run_id, sequence=sequence, type=event_type, payload=payload)
