"""Framework-independent, single-Page Proposal contracts and validation."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .knowledge import BlockPayload
from .document_citation_domain import DocumentCitation


class ProposalSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID


class ProposalCandidate(BaseModel):
    """Candidate body is a full BlockNote document and never mutates Knowledge."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target_page_id: UUID
    base_revision_id: UUID
    blocks: tuple[BlockPayload, ...] = Field(min_length=1, max_length=500)
    rationale: str | None = Field(default=None, max_length=4000)
    rationale_is_safe: Literal[True] = True
    retention_class: Literal["safe", "source_bound", "transient", "sensitive", "unknown"] = "unknown"
    required_sources: tuple[ProposalSource, ...] = ()
    evidence_ids: tuple[UUID, ...] = ()
    document_citations: tuple[DocumentCitation, ...] = ()

    @field_validator("blocks")
    @classmethod
    def enforce_candidate_size(cls, value):
        packed = json.dumps([item.model_dump(mode="json", exclude_unset=True) for item in value],
                            ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(packed) > 2_000_000:
            raise ValueError("Proposal candidate exceeds the 2 MB limit.")
        return value

    @field_validator("rationale")
    @classmethod
    def trim_rationale(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                return None
        return value

    @model_validator(mode="after")
    def retention_is_eligible(self):
        # This DTO is the persistence port, so unclassified and transient
        # content must fail before it can enter the successful-Turn envelope.
        self.durable_descriptor()
        if self.rationale is not None and self.rationale_is_safe is not True:
            raise ValueError("Proposal rationale is not eligible for persistence.")
        citation_ids = [item.citation_id for item in self.document_citations]
        if len(citation_ids) != len(set(citation_ids)):
            raise ValueError("Proposal Citation anchors must be unique.")
        anchors: set[str] = set()

        def walk(value):
            if isinstance(value, dict):
                if value.get("type") == "folioCitation":
                    props = value.get("props")
                    if not isinstance(props, dict):
                        raise ValueError("Proposal Citation anchor is malformed.")
                    try:
                        anchors.add(str(UUID(props.get("documentCitationId"))))
                    except (TypeError, ValueError):
                        raise ValueError("Proposal Citation anchor identity is malformed.") from None
                for child in value.values():
                    walk(child)
            elif isinstance(value, (list, tuple)):
                for child in value:
                    walk(child)

        walk(self.normalized_blocks())
        if not {str(item) for item in citation_ids} <= anchors:
            raise ValueError("Proposal Citation mappings must bind visible document anchors.")
        return self

    def normalized_blocks(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json", exclude_unset=True) for item in self.blocks]

    def durable_descriptor(self) -> dict[str, Any]:
        if self.retention_class not in {"safe", "source_bound"}:
            raise ValueError("Unclassified, transient, or sensitive Proposal content cannot be persisted.")
        if self.retention_class == "source_bound" and not self.required_sources:
            raise ValueError("Source-bound Proposal content requires formal source dependencies.")
        return {
            "target_page_id": str(self.target_page_id),
            "base_revision_id": str(self.base_revision_id),
            "blocks": self.normalized_blocks(),
            "rationale": self.rationale,
            "retention_class": self.retention_class,
            "required_sources": sorted(
                { (str(item.page_id), str(item.revision_id)) for item in self.required_sources },
            ),
            "evidence_ids": sorted(map(str, set(self.evidence_ids))),
            "document_citations": [item.model_dump(mode="json")
                                   for item in sorted(self.document_citations, key=lambda item: str(item.citation_id))],
        }

    @property
    def content_digest(self) -> str:
        raw = json.dumps(self.durable_descriptor(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(raw.encode("utf-8")).hexdigest()


class ProposalUnavailable(Exception):
    """Proposal, target, or required source is not currently available."""


class ProposalConflict(Exception):
    """Proposal status or target Revision changed since review began."""


class ProposalSummary(BaseModel):
    id: UUID
    session_id: UUID
    turn_id: UUID
    target_page_id: UUID
    base_revision_id: UUID
    status: Literal["pending", "accepted", "rejected"]
    status_version: int
    content_cleared_at: str | None = None
    accepted_revision_id: UUID | None = None


class ProposalReview(BaseModel):
    proposal: ProposalSummary
    base_is_current: bool
    base_revision_number: int
    base_blocks: tuple[dict[str, Any], ...]
    candidate_blocks: tuple[dict[str, Any], ...]
    rationale: str | None
    candidate_document_citations: tuple[DocumentCitation, ...] = ()
