"""Framework-independent Session values and conservative history retention rules."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_runtime.editing_operations import EditScope, TextAnchor
from .evidence_domain import (
    CitationCandidate, EvidenceCandidate, ExternalEvidenceCandidate, PersistedCitationIdentity,
)
from .proposal_domain import ProposalCandidate
from .editing_draft_domain import EditingPageDraftCandidate
from .curation_domain import CurationPlanCandidate

SessionMode = Literal["research", "editing", "curator"]
SelectorKind = Literal["page", "folder"]
SelectorPurpose = Literal["focus_include", "focus_exclude", "scope"]
SourceOrigin = Literal["context", "workspace", "session_focus", "session_scope"]
RetentionClass = Literal["safe", "source_bound", "formal_source_body", "transient", "sensitive", "unknown"]
RetentionState = Literal["retained", "source_bound", "omitted"]


class SessionSelector(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    selector_id: UUID
    purpose: SelectorPurpose
    node_id: UUID
    kind: SelectorKind
    injection_mode: Literal["full", "on_demand"] | None = None

    @model_validator(mode="after")
    def validate_injection_mode(self):
        if self.purpose != "focus_include" and self.injection_mode is not None:
            raise ValueError("Injection mode is only valid for included Focus selectors.")
        return self


class SessionSettings(BaseModel):
    """Durable configuration overlay; it contains selectors, never Page bodies."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    config_version: int = Field(ge=1)
    override_version: int = Field(ge=1)
    mode: SessionMode
    selectors: tuple[SessionSelector, ...] = ()
    search_overrides: tuple[dict[str, Any], ...] = ()

    @model_validator(mode="after")
    def unique_selector_ids(self):
        ids = [item.selector_id for item in self.selectors]
        if len(ids) != len(set(ids)):
            raise ValueError("Session selector IDs must be unique.")
        return self


class FrozenSource(BaseModel):
    """Exact immutable formal source identity; body text is intentionally absent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    title_snapshot: str = Field(max_length=120)
    origin: SourceOrigin
    selector_ids: tuple[UUID, ...] = ()
    injection_mode: Literal["full", "on_demand"] | None = None

    @model_validator(mode="after")
    def validate_origin(self):
        if self.origin in {"context", "workspace"} and self.selector_ids:
            raise ValueError("Workspace-wide sources cannot carry Session selector IDs.")
        if self.origin not in {"context", "workspace"} and not self.selector_ids:
            raise ValueError("Session sources require selector provenance.")
        if self.origin != "session_focus" and self.injection_mode is not None:
            raise ValueError("Injection mode is only valid for Focus sources.")
        return self


class FrozenEditableTarget(BaseModel):
    """One explicitly authorized Page target, frozen independently from read scope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    revision_number: int = Field(ge=1)
    title_snapshot: str = Field(max_length=120)
    anchor: TextAnchor | None = None

    @model_validator(mode="after")
    def anchor_matches_target(self):
        if self.anchor is not None and (self.anchor.page_id != self.page_id
                                        or self.anchor.revision_id != self.revision_id):
            raise ValueError("Editable anchor must target the frozen Page Revision.")
        return self


class SourceRevisionConflict(ValueError):
    def __init__(self, page_id: UUID, selector_ids: tuple[UUID, ...]):
        self.page_id = page_id
        self.selector_ids = selector_ids
        super().__init__(f"Conflicting frozen revisions for Page {page_id}.")


class RetrievalRevisionSetMismatch(ValueError):
    """Reject a whole candidate response if any hit violates frozen scope/version."""


def validate_retrieval_candidate_versions(
    allowed_revisions: dict[UUID, UUID],
    candidates: tuple[tuple[UUID, UUID], ...],
) -> None:
    """Never silently keep only the matching subset of a mixed-version response."""
    for page_id, revision_id in candidates:
        if allowed_revisions.get(page_id) != revision_id:
            raise RetrievalRevisionSetMismatch(
                f"Retrieval candidate set does not match frozen source Page {page_id}."
            )


class SessionRunBasis(BaseModel):
    """Immutable and framework-independent record of the exact prepared policy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    context_snapshot_id: UUID
    context_snapshot_fingerprint: str = Field(min_length=1, max_length=64)
    context_config_version: int = Field(ge=1)
    session_config_version: int = Field(ge=1)
    session_override_version: int = Field(ge=1)
    mode: SessionMode
    capability_ids: tuple[str, ...]
    search_policy: dict[str, Any]
    effective_sources: tuple[FrozenSource, ...] = ()
    session_source_deltas: tuple[FrozenSource, ...] = ()
    editable_target: FrozenEditableTarget | None = None
    edit_scope: EditScope | None = None

    @model_validator(mode="after")
    def unique_capabilities_and_effective_pages(self):
        if len(self.capability_ids) != len(set(self.capability_ids)):
            raise ValueError("Capability IDs must be unique.")
        ids = [item.page_id for item in self.effective_sources]
        if len(ids) != len(set(ids)):
            raise ValueError("An effective Run basis can map each Page to only one Revision.")
        effective_revisions = {(item.page_id, item.revision_id) for item in self.effective_sources}
        if any((item.page_id, item.revision_id) not in effective_revisions
               for item in self.session_source_deltas):
            raise ValueError("Session source deltas must belong to the effective frozen source map.")
        if self.editable_target is not None:
            if self.mode != "editing":
                raise ValueError("Only an Editing Run may carry an editable Page target.")
            frozen_revision = next((item.revision_id for item in self.effective_sources
                                    if item.page_id == self.editable_target.page_id), None)
            if frozen_revision is not None and frozen_revision != self.editable_target.revision_id:
                raise ValueError("Editable target conflicts with the read-only frozen Revision.")
        return self

    @property
    def durable_source_revisions(self) -> tuple[tuple[UUID, UUID], ...]:
        """Sources eligible for durable references, including the separately granted target."""
        refs = {(item.page_id, item.revision_id) for item in self.effective_sources}
        if self.editable_target is not None:
            refs.add((self.editable_target.page_id, self.editable_target.revision_id))
        return tuple(sorted(refs, key=lambda item: (str(item[0]), str(item[1]))))


def merge_effective_sources(
    context_sources: tuple[FrozenSource, ...],
    session_sources: tuple[FrozenSource, ...],
    *,
    excluded_page_ids: set[UUID] | frozenset[UUID] = frozenset(),
) -> tuple[FrozenSource, ...]:
    """Compose CTX snapshot and explicitly frozen Session selectors deterministically.

    Session selectors with different revisions for the same Page conflict. Equal
    overlaps merge provenance. A Session source overrides the Context version;
    exclusions are applied last and therefore win over every inclusion.
    """
    by_page: dict[UUID, FrozenSource] = {}
    for item in context_sources:
        current = by_page.get(item.page_id)
        if current and current.revision_id != item.revision_id:
            raise ValueError("A Context snapshot cannot contain two revisions for one Page.")
        by_page[item.page_id] = item

    session_by_page: dict[UUID, FrozenSource] = {}
    for item in session_sources:
        if item.origin in {"context", "workspace"}:
            raise ValueError("Session source collection cannot contain Context records.")
        current = session_by_page.get(item.page_id)
        if current is None:
            session_by_page[item.page_id] = item
            continue
        if current.revision_id != item.revision_id:
            selectors = tuple(sorted(set(current.selector_ids + item.selector_ids), key=str))
            raise SourceRevisionConflict(item.page_id, selectors)
        injection_mode = current.injection_mode
        if current.origin == "session_focus" and item.origin == "session_focus" and current.injection_mode != item.injection_mode:
            selectors = tuple(sorted(set(current.selector_ids + item.selector_ids), key=str))
            raise SourceRevisionConflict(item.page_id, selectors)
        session_by_page[item.page_id] = FrozenSource(
            page_id=item.page_id,
            revision_id=item.revision_id,
            revision_number=item.revision_number,
            title_snapshot=item.title_snapshot,
            origin="session_focus" if "session_focus" in {current.origin, item.origin} else "session_scope",
            selector_ids=tuple(sorted(set(current.selector_ids + item.selector_ids), key=str)),
            injection_mode=injection_mode if current.origin == "session_focus" else item.injection_mode,
        )

    by_page.update(session_by_page)
    for page_id in excluded_page_ids:
        by_page.pop(page_id, None)
    return tuple(by_page[page_id] for page_id in sorted(by_page, key=str))


class BusinessMessageCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str
    retention_class: RetentionClass
    source_refs: tuple[tuple[UUID, UUID], ...] = ()
    derived_from_transient: bool = False

    @model_validator(mode="after")
    def sources_are_classified(self):
        if self.source_refs and self.retention_class != "source_bound":
            raise ValueError("Messages with formal source references must be classified source_bound.")
        return self


class PersistedBusinessMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str | None
    retention_state: RetentionState
    retention_class: RetentionClass
    source_refs: tuple[tuple[UUID, UUID], ...] = ()
    replay_eligible: Literal[False] = False

    @model_validator(mode="after")
    def state_matches_payload(self):
        if self.retention_state == "omitted" and (self.content is not None or self.source_refs):
            raise ValueError("Omitted content must not carry text or source payload.")
        if self.retention_state == "source_bound" and not self.source_refs:
            raise ValueError("Source-bound text requires formal source references.")
        return self


def prepare_message(candidate: BusinessMessageCandidate) -> PersistedBusinessMessage:
    """Return a persistable view; unknown/transient/sensitive content defaults to omission."""
    if candidate.derived_from_transient or candidate.retention_class in {
        "formal_source_body", "transient", "sensitive", "unknown",
    }:
        return PersistedBusinessMessage(
            role=candidate.role, content=None, retention_state="omitted",
            retention_class=candidate.retention_class,
        )
    if candidate.retention_class == "source_bound":
        if not candidate.source_refs:
            return PersistedBusinessMessage(
                role=candidate.role, content=None, retention_state="omitted",
                retention_class="unknown",
            )
        return PersistedBusinessMessage(
            role=candidate.role, content=candidate.content, retention_state="source_bound",
            retention_class="source_bound", source_refs=candidate.source_refs,
        )
    return PersistedBusinessMessage(
        role=candidate.role, content=candidate.content, retention_state="retained",
        retention_class="safe",
    )


class HistoryBundleCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    payload: bytes
    message_count: int = Field(ge=1)
    protocol_complete: bool
    classifications: tuple[RetentionClass, ...]

    @model_validator(mode="after")
    def message_count_matches_annotations(self):
        if self.message_count != len(self.classifications):
            raise ValueError("Every native message requires a retention annotation.")
        return self


class PersistedHistoryBundle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    retention_state: Literal["complete", "omitted"]
    payload: bytes | None = None
    message_count: int = Field(ge=0)
    digest: str | None = None
    omission_reason: Literal["policy", "protocol_incomplete"] | None = None

    @model_validator(mode="after")
    def state_matches_payload(self):
        if self.retention_state == "omitted" and (self.payload is not None or self.digest is not None):
            raise ValueError("Omitted native history cannot retain payload or digest.")
        if self.retention_state == "complete" and (self.payload is None or self.digest is None):
            raise ValueError("Complete native history requires payload and digest.")
        return self


class SuccessfulTurnCommit(BaseModel):
    """Safe commit envelope produced only after an external Run succeeds."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: UUID
    expected_history_version: int = Field(ge=0)
    basis: SessionRunBasis
    user_message: PersistedBusinessMessage
    assistant_message: PersistedBusinessMessage
    model_history: PersistedHistoryBundle
    evidence: tuple[EvidenceCandidate, ...] = ()
    external_evidence: tuple[ExternalEvidenceCandidate, ...] = ()
    citations: tuple[CitationCandidate, ...] = ()
    proposals: tuple[ProposalCandidate, ...] = ()
    new_page_draft: EditingPageDraftCandidate | None = None
    curation_plan: CurationPlanCandidate | None = None

    @property
    def artifact_external_source_ids(self) -> tuple[UUID, ...]:
        """External sources backed by persistent Page/Proposal Citation anchors."""
        citations = [citation for proposal in self.proposals for citation in proposal.document_citations]
        if self.new_page_draft is not None:
            citations.extend(self.new_page_draft.document_citations)
        return tuple(sorted({
            source.source_id for citation in citations for source in citation.sources
            if source.source_kind == "external"
        }, key=str))

    @model_validator(mode="after")
    def roles_and_source_identity(self):
        if self.user_message.role != "user" or self.assistant_message.role != "assistant":
            raise ValueError("A successful Turn must contain user then assistant message records.")
        if self.basis.mode not in {"research", "editing", "curator"}:
            raise ValueError("Unsupported Session mode.")
        effective_revisions = {(item.page_id, item.revision_id) for item in self.basis.effective_sources}
        for message in (self.user_message, self.assistant_message):
            if any(source not in effective_revisions for source in message.source_refs):
                raise ValueError("Message provenance must belong to the effective frozen Run source map.")
        if any(index >= len(self.evidence) for citation in self.citations for index in citation.evidence_indexes):
            raise ValueError("Citation references an Evidence candidate outside this successful Turn.")
        if any(index >= len(self.external_evidence) for citation in self.citations
               for index in citation.external_indexes):
            raise ValueError("Citation references external Evidence outside this successful Turn.")
        external_ids = [item.source_id for item in self.external_evidence]
        if len(external_ids) != len(set(external_ids)):
            raise ValueError("External source identities must be unique within a successful Turn.")
        cited_external_indexes = {index for item in self.citations for index in item.external_indexes}
        referenced_external_ids = {external_ids[index] for index in cited_external_indexes}
        # A generated Page/Proposal carries its own stable, visible Citation anchors.
        # Those citations retain their bounded quotes even when the short chat summary
        # intentionally does not duplicate every document citation.
        referenced_external_ids.update(self.artifact_external_source_ids)
        if set(external_ids) != referenced_external_ids:
            raise ValueError("Only sources cited by the Turn or its durable document artifacts may be persisted.")
        source_revisions = {(item.page_id, item.revision_id) for item in self.basis.effective_sources}
        if any((item.page_id, item.revision_id) not in source_revisions for item in self.evidence):
            raise ValueError("Durable Evidence must belong to the frozen effective Run source map.")
        for proposal in self.proposals:
            proposal_sources = {(item.page_id, item.revision_id) for item in proposal.required_sources}
            proposal_sources.add((proposal.target_page_id, proposal.base_revision_id))
            if not proposal_sources <= source_revisions:
                raise ValueError("Proposal target and formal dependencies must belong to the frozen Run source map.")
        if self.new_page_draft is not None:
            if self.basis.mode != "editing":
                raise ValueError("A staged new Page is available only from an Editing Run.")
            draft_sources = {(item.page_id, item.revision_id) for item in self.new_page_draft.formal_sources}
            if not draft_sources <= effective_revisions:
                raise ValueError("New Page draft sources must belong to the frozen effective Run source map.")
        if self.curation_plan is not None:
            if not isinstance(self.curation_plan, CurationPlanCandidate) or self.basis.mode != "curator":
                raise ValueError("Only a validated Curator Run can persist a curation plan.")
            if {(item.page_id, item.revision_id) for item in self.curation_plan.scope_basis} != effective_revisions:
                raise ValueError("Curation plan scope must equal the exact frozen Run source map.")
        return self


class TurnCommitResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    turn_id: UUID
    turn_sequence: int
    history_version: int
    idempotent_replay: bool = False
    evidence_ids: tuple[UUID, ...] = ()
    citations: tuple[PersistedCitationIdentity, ...] = ()
    proposal_ids: tuple[UUID, ...] = ()
    new_page_draft_id: UUID | None = None
    curation_plan_id: UUID | None = None


def prepare_history_bundle(candidate: HistoryBundleCandidate) -> PersistedHistoryBundle:
    # Native messages can contain raw tool returns even when their assistant
    # text is merely source-bound. Without a serializer-level safe rewrite,
    # persist native history only when every message is independently safe.
    allowed = {"safe"}
    if not candidate.protocol_complete:
        return PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="protocol_incomplete",
        )
    if any(item not in allowed for item in candidate.classifications):
        return PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="policy",
        )
    return PersistedHistoryBundle(
        retention_state="complete", payload=candidate.payload,
        message_count=candidate.message_count, digest=sha256(candidate.payload).hexdigest(),
    )


def commit_digest(envelope: dict[str, Any]) -> str:
    """Digest only the normalized durable envelope; callers must not pass raw transient data."""
    normalized = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(normalized.encode("utf-8")).hexdigest()
