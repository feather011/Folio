"""Framework-independent Context Workspace values and validation rules."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NodeKind = Literal["page", "folder"]
InjectionMode = Literal["full", "on_demand"]
SearchMode = Literal["research", "editing", "curator"]
ScopeMode = Literal["workspace", "focus", "custom", "disabled"]


class SourceSelector(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    node_id: UUID
    kind: NodeKind


class FocusSelector(SourceSelector):
    injection_mode: InjectionMode = "full"


class SearchPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mode_id: SearchMode
    scope_mode: ScopeMode
    keyword_enabled: bool
    semantic_enabled: bool
    selectors: tuple[SourceSelector, ...] = ()

    @model_validator(mode="after")
    def custom_scope_has_explicit_selectors(self):
        if self.scope_mode != "custom" and self.selectors:
            raise ValueError("Selectors are only valid for a custom search scope.")
        return self


class ContextCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    goal: str = Field(default="", max_length=4000)
    instructions: str = Field(default="", max_length=12000)

    @field_validator("name")
    @classmethod
    def nonempty_trimmed_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Context name cannot be empty.")
        return value


class ContextConfig(ContextCreate):
    model_config = ConfigDict(frozen=True, extra="forbid")

    focus: tuple[FocusSelector, ...] = ()
    policies: tuple[SearchPolicy, ...] = ()

    @model_validator(mode="after")
    def unique_settings(self):
        if len({item.node_id for item in self.focus}) != len(self.focus):
            raise ValueError("A Page or Folder can be selected only once in Focus.")
        modes = [item.mode_id for item in self.policies]
        if len(set(modes)) != len(modes):
            raise ValueError("Each search mode can have only one policy.")
        if set(modes) != {"research", "editing", "curator"}:
            raise ValueError("Research, Editing and Curator policies must all be explicit.")
        return self


class PageRevisionRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    title_snapshot: str


class FocusMembership(BaseModel):
    model_config = ConfigDict(frozen=True)

    page_id: UUID
    injection_mode: InjectionMode


class ScopeMembership(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode_id: SearchMode
    page_ids: tuple[UUID, ...] = ()


class ContextSnapshotValue(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    # Workspace-owned Runtime snapshots are persisted as RunInputSnapshot and
    # have no Context identity. This value wrapper remains for Context's retired
    # historical service/tests, so the identity is optional at the adapter edge.
    context_id: UUID | None = None
    workspace_id: UUID
    config_version: int
    fingerprint: str
    created_at: datetime
    schema_version: int = 1
    goal: str | None = None
    instructions: str | None = None
    pages: tuple[PageRevisionRef, ...] = ()
    focus: tuple[FocusMembership, ...] = ()
    scopes: tuple[ScopeMembership, ...] = ()
    policies: tuple[SearchPolicy, ...] = ()

    @property
    def configuration_complete(self) -> bool:
        return self.schema_version >= 2 and self.goal is not None and self.instructions is not None


class TransientSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    kind: Literal["editor_current", "editor_selection", "pasted_text"]
    text: str = Field(max_length=100_000)
    display_label: str = Field(default="临时资料", max_length=120)


class ContextOverrides(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    include: tuple[SourceSelector, ...] = ()
    exclude: tuple[SourceSelector, ...] = ()
    transient: tuple[TransientSource, ...] = ()
    policies: tuple[SearchPolicy, ...] | None = None


class FrozenRunSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    snapshot: ContextSnapshotValue
    focus: tuple[FocusMembership, ...]
    scopes: tuple[ScopeMembership, ...]
    policies: tuple[SearchPolicy, ...]
    transient: tuple[TransientSource, ...] = ()


class FreshnessChange(BaseModel):
    category: Literal["config", "focus", "scope", "unavailable"]
    mode_id: SearchMode | None = None
    added_page_ids: tuple[UUID, ...] = ()
    removed_page_ids: tuple[UUID, ...] = ()
    changed_page_ids: tuple[UUID, ...] = ()
    unavailable_selectors: tuple[UUID, ...] = ()


class FreshnessReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["fresh", "stale", "unavailable"]
    changes: tuple[FreshnessChange, ...] = ()
    snapshot_id: UUID | None = None
    issue: Literal["source_unavailable", "focus_mode_conflict", "snapshot_configuration_missing"] | None = None
    issue_page_id: UUID | None = None
    issue_selector_ids: tuple[UUID, ...] = ()


class RefreshPreview(FreshnessReport):
    expected_config_version: int
    fingerprint: str | None = None


class ContextBudget(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    max_input_tokens: int = Field(gt=0)
    reserved_output_tokens: int = Field(ge=0)
    estimated_input_tokens: int = Field(ge=0)
    estimator_id: str
    trusted: bool

    @model_validator(mode="after")
    def require_trusted_budget(self):
        if not self.trusted or not self.estimator_id:
            raise ValueError("A reliable server-side token budget is required.")
        if self.estimated_input_tokens + self.reserved_output_tokens > self.max_input_tokens:
            raise ValueError("Context content exceeds the available model input budget.")
        return self


class ContextBudgetUnavailable(Exception):
    """No trusted server-side input budget is available for this Runtime request."""


class ContextBudgetExceeded(Exception):
    def __init__(self, page_ids: tuple[UUID, ...], budget: ContextBudget):
        self.page_ids = page_ids
        self.budget = budget
