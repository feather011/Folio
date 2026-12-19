"""Typed, content-free contracts for Curator inspection and recommendations."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evidence_domain import EvidenceSpan


CuratorFindingKind = Literal[
    "untagged_page",
    "orphan_page",
    "broken_link",
    "tree_anomaly",
    "repeated_title",
    "exact_duplicate",
    "topic_cluster",
    "similar_pages",
    "suggested_tag",
    "suggested_folder",
    "suggested_link",
    "coverage_gap",
    "conflicting_content",
]


class CuratorSourceRef(BaseModel):
    """Stable source identity and optional locator; never carries copied source text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    spans: tuple[EvidenceSpan, ...] = Field(default=(), max_length=32)


class CuratorCoverage(BaseModel):
    """Explicit scan coverage; a partial scan cannot be represented as complete."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scope_page_count: int = Field(ge=0)
    inspected_page_count: int = Field(ge=0)
    unavailable_page_count: int = Field(ge=0)
    status: Literal["complete", "partial", "unavailable"]
    stop_reason: Literal[
        "none", "page_limit", "finding_limit", "time_budget", "token_budget", "authorization_changed", "service_failure"
    ]

    @property
    def covered_page_count(self) -> int:
        return self.inspected_page_count + self.unavailable_page_count

    @model_validator(mode="after")
    def status_matches_counts(self):
        if self.covered_page_count > self.scope_page_count:
            raise ValueError("Curator coverage cannot account for more Pages than its frozen scope.")
        if self.status == "complete":
            if self.covered_page_count != self.scope_page_count or self.unavailable_page_count:
                raise ValueError("Complete coverage requires every scoped Page to be inspected and available.")
            if self.stop_reason != "none":
                raise ValueError("Complete coverage cannot have a scan stop reason.")
        elif self.status == "partial":
            if self.covered_page_count == self.scope_page_count and not self.unavailable_page_count and self.stop_reason == "none":
                raise ValueError("A fully inspected scope must be marked complete.")
            if self.stop_reason == "none":
                raise ValueError("Partial coverage requires an explicit stop reason.")
        elif self.scope_page_count and self.inspected_page_count:
            raise ValueError("Unavailable coverage cannot include inspected Pages.")
        return self


class CuratorFinding(BaseModel):
    """One explainable finding grounded in stable Folio sources or a deterministic rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_id: UUID
    kind: CuratorFindingKind
    basis: Literal["deterministic", "model_inference"]
    rule_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    summary: str = Field(min_length=1, max_length=500)
    affected_count: int | None = Field(default=None, ge=1)
    sources: tuple[CuratorSourceRef, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_basis_and_sources(self):
        identities = [(source.page_id, source.revision_id) for source in self.sources]
        if len(identities) != len(set(identities)):
            raise ValueError("Curator findings cannot repeat a Page/Revision source.")
        if self.basis == "deterministic" and self.rule_id is None:
            raise ValueError("Deterministic Curator findings require a rule ID.")
        if self.basis == "model_inference" and self.rule_id is not None:
            raise ValueError("Model inferences cannot claim a deterministic rule ID.")
        return self


class InspectionReport(BaseModel):
    """Bounded report tied to the exact Page identities inspected by the Run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    coverage: CuratorCoverage
    scoped_page_ids: tuple[UUID, ...] = Field(max_length=100_000)
    # 内部计数身份不直接交给模型；只有最终结果实际送达后才合并。
    inspected_sources: tuple[tuple[UUID, UUID], ...] = Field(default=(), max_length=500, exclude=True)
    findings: tuple[CuratorFinding, ...] = Field(default=(), max_length=2500)
    omitted_finding_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_scope(self):
        if len(self.scoped_page_ids) != len(set(self.scoped_page_ids)):
            raise ValueError("Curator scope Page IDs must be unique.")
        if len(self.scoped_page_ids) != self.coverage.scope_page_count:
            raise ValueError("Curator coverage count must match its frozen Page scope.")
        scope = set(self.scoped_page_ids)
        for finding in self.findings:
            if any(source.page_id not in scope for source in finding.sources):
                raise ValueError("Curator findings cannot cite Pages outside the frozen scope.")
        if len({finding.finding_id for finding in self.findings}) != len(self.findings):
            raise ValueError("Curator finding IDs must be unique within a report.")
        return self


class CuratorRecommendation(BaseModel):
    """Run-local semantic suggestion; it is not a Knowledge mutation or stored edge."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    recommendation_id: UUID
    kind: Literal[
        "topic_cluster", "similar_pages", "suggested_tag", "suggested_folder",
        "suggested_link", "coverage_gap", "conflicting_content",
    ]
    summary: str = Field(min_length=1, max_length=500)
    suggested_value: str | None = Field(default=None, max_length=160)
    target_folder_id: UUID | None = None
    sources: tuple[CuratorSourceRef, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_recommendation(self):
        identities = [(source.page_id, source.revision_id) for source in self.sources]
        if len(identities) != len(set(identities)):
            raise ValueError("Curator recommendations cannot repeat a source.")
        if self.kind in {"topic_cluster", "similar_pages", "suggested_link", "conflicting_content"} \
                and len(self.sources) < 2:
            raise ValueError("This recommendation needs at least two supporting Pages.")
        if self.kind == "suggested_tag" and not self.suggested_value:
            raise ValueError("A tag recommendation needs a proposed tag name.")
        if self.kind == "suggested_folder" and self.target_folder_id is None and not self.suggested_value:
            raise ValueError("A Folder recommendation needs a verified Folder or a proposed destination label.")
        if self.kind != "suggested_folder" and self.target_folder_id is not None:
            raise ValueError("Only a Folder recommendation can include a Folder identity.")
        return self


class CuratorComparisonPage(BaseModel):
    """Bounded exact-revision preview used to compare selected Pages."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)
    path: tuple[str, ...] = Field(max_length=32)
    excerpt: str = Field(max_length=1600)
    spans: tuple[EvidenceSpan, ...] = Field(default=(), max_length=32)
    source_id: UUID | None = None
