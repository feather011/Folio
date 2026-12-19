"""Framework-independent contracts for a staged new-Page document."""

from hashlib import sha256
import json
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .knowledge import BlockPayload
from .evidence_domain import EvidenceSpan
from .document_citation_domain import (
    DocumentCitation as DraftDocumentCitation,
    DocumentCitationSource as DraftDocumentCitationSource,
    DocumentCitationResolution, DocumentCitationSourceView,
)


class EditingDraftSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID


class DraftExternalQuote(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID = Field(description="The external source_id returned by Web Read for this exact excerpt.")
    quote: str = Field(
        min_length=1, max_length=1200,
        description="A verbatim excerpt copied from the matching Web Read body; punctuation and wording must not be paraphrased.",
    )


class DraftDocumentCitationInput(BaseModel):
    """Model-supplied mapping that is checked against real Run SourceLedger IDs.

    Some compatible providers emit the natural singular ``source_id`` for a
    one-source Citation even when the canonical multi-source field is named
    ``source_ids``. Normalize that alias at the tool boundary; authorization
    and retainability checks still use the exact SourceLedger IDs below.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: UUID
    source_ids: tuple[UUID, ...] = Field(default=(), max_length=32)
    source_id: UUID | None = None
    external_quotes: tuple[DraftExternalQuote, ...] = Field(default=(), max_length=32)
    title: str | None = Field(
        default=None, max_length=140, exclude=True,
        description="Provider display hint only; ignored by evidence identity and persistence.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_single_source(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        single = normalized.pop("source_id", None)
        if single is not None:
            if "source_ids" in normalized:
                raise ValueError("Use either source_id or source_ids, not both.")
            normalized["source_ids"] = (single,)
        return normalized

    @model_validator(mode="after")
    def require_sources(self):
        if not self.source_ids:
            raise ValueError("A Citation must reference at least one verified source.")
        return self

    @field_validator("source_ids")
    @classmethod
    def unique_sources(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("A document citation cannot repeat a source.")
        return value


class EditingPageDraftCandidate(BaseModel):
    """Candidate emitted inside a Run; it is not a Knowledge write."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    draft_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1, max_length=120)
    blocks: tuple[BlockPayload, ...] = Field(min_length=1, max_length=500)
    formal_sources: tuple[EditingDraftSource, ...] = ()
    external_source_ids: tuple[UUID, ...] = ()
    document_citations: tuple[DraftDocumentCitation, ...] = ()

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("New Page title is invalid.")
        return value

    @field_validator("blocks")
    @classmethod
    def limit_payload(cls, value):
        packed = json.dumps([item.model_dump(mode="json", exclude_unset=True) for item in value],
                            ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(packed) > 2_000_000:
            raise ValueError("New Page draft exceeds the 2 MB limit.")
        return value

    @field_validator("formal_sources")
    @classmethod
    def unique_formal_sources(cls, value):
        keys = [(item.page_id, item.revision_id) for item in value]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate formal source in the new Page draft.")
        return value

    @field_validator("external_source_ids")
    @classmethod
    def unique_external_sources(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate external source in the new Page draft.")
        return value

    @field_validator("document_citations")
    @classmethod
    def unique_document_citations(cls, value):
        citation_ids = [item.citation_id for item in value]
        if len(citation_ids) != len(set(citation_ids)):
            raise ValueError("Document citation anchors must be unique.")
        return value

    @model_validator(mode="after")
    def citations_bind_to_real_sources_and_anchors(self):
        source_pairs = {(item.page_id, item.revision_id) for item in self.formal_sources}
        external_ids = set(self.external_source_ids)
        for citation in self.document_citations:
            for source in citation.sources:
                if source.source_kind == "internal" and (source.page_id, source.revision_id) not in source_pairs:
                    raise ValueError("Document citation references a Page outside the draft source set.")
                if source.source_kind == "external" and source.source_id not in external_ids:
                    raise ValueError("Document citation references a Web source outside the draft source set.")

        cited_external_ids = {
            source.source_id for citation in self.document_citations for source in citation.sources
            if source.source_kind == "external"
        }
        if cited_external_ids != external_ids:
            raise ValueError("New Page drafts may retain only externally cited sources.")

        expected = {str(item.citation_id) for item in self.document_citations}
        found: set[str] = set()

        def walk(value):
            # Pydantic first parses blocks into BlockPayload objects, while inline nodes remain
            # dictionaries under `content`. Convert models during traversal so typed validation
            # does not make real Citation anchors invisible to this invariant check.
            if isinstance(value, BaseModel):
                value = value.model_dump(mode="python")
            if isinstance(value, dict):
                if value.get("type") == "folioCitation":
                    props = value.get("props")
                    if not isinstance(props, dict) or props.get("documentCitationId") not in expected:
                        raise ValueError(
                            "Each folioCitation.props.documentCitationId must match a verified "
                            "document_citations.citation_id."
                        )
                    found.add(props["documentCitationId"])
                for child in value.values():
                    walk(child)
            elif isinstance(value, (list, tuple)):
                for child in value:
                    walk(child)

        walk(self.blocks)
        if found != expected:
            raise ValueError(
                "Each document_citations.citation_id must exactly match one visible "
                "folioCitation.props.documentCitationId; remove unmatched mappings or anchors."
            )
        return self

    def durable_descriptor(self) -> dict[str, Any]:
        return {
            # The database identity is allocated once and recovered by Run ID
            # on commit replay; it is not business content for the turn digest.
            "title": self.title,
            "blocks": [item.model_dump(mode="json", exclude_unset=True) for item in self.blocks],
            "formal_sources": sorted((str(item.page_id), str(item.revision_id)) for item in self.formal_sources),
            "external_source_ids": sorted(map(str, self.external_source_ids)),
            "document_citations": [
                item.model_dump(mode="json")
                for item in sorted(self.document_citations, key=lambda item: str(item.citation_id))
            ],
        }


class EditingPageDraftSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    run_id: UUID
    status: Literal["pending", "cancelled", "created", "expired"]
    title: str | None
    expires_at: str
    created_page_id: UUID | None = None


class EditingPageDraftView(BaseModel):
    model_config = ConfigDict(frozen=True)

    summary: EditingPageDraftSummary
    blocks: tuple[dict[str, Any], ...]
    source_count: int


class EditingPageDraftCreateResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    draft_id: UUID
    page_id: UUID
    title: str
    parent_id: UUID | None
    idempotent_replay: bool = False


def source_fingerprint(formal_sources: tuple[EditingDraftSource, ...],
                       external_source_ids: tuple[UUID, ...]) -> str:
    value = {
        "formal": sorted((str(item.page_id), str(item.revision_id)) for item in formal_sources),
        "external": sorted(map(str, external_source_ids)),
    }
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()
