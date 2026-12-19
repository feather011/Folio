"""Framework-independent citation values shared by durable document workflows."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evidence_domain import EvidenceSpan, ResolvedEvidenceSpan


class DocumentCitationSource(BaseModel):
    """Verified locator and permitted attribution captured for a document citation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    source_kind: Literal["internal", "external"]
    page_id: UUID | None = None
    revision_id: UUID | None = None
    granularity: Literal["page", "block", "fragment"] | None = None
    spans: tuple[EvidenceSpan, ...] = ()
    provider: str | None = None
    source_url: str | None = None
    title: str | None = None
    excerpt: str | None = Field(default=None, max_length=1200)

    @model_validator(mode="after")
    def source_shape(self):
        if self.source_kind == "internal":
            if (self.page_id is None or self.revision_id is None or self.granularity is None
                    or self.provider is not None or self.source_url is not None
                    or self.title is not None or self.excerpt is not None):
                raise ValueError("Internal document citations require only a precise Page locator.")
        elif (self.page_id is not None or self.revision_id is not None or self.granularity is not None
              or not self.provider or not self.source_url or not self.title or not self.excerpt):
            raise ValueError("External document citations require verified attribution and a quote.")
        return self


class DocumentCitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: UUID
    sources: tuple[DocumentCitationSource, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique_source_ids(self):
        source_ids = [item.source_id for item in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("A Citation cannot repeat a source.")
        return self


class DocumentCitationSourceView(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: UUID
    source_kind: Literal["internal", "external"]
    status: Literal["available", "unavailable"]
    page_id: UUID | None = None
    revision_id: UUID | None = None
    revision_number: int | None = None
    title: str | None = None
    path: tuple[str, ...] = ()
    blocks: tuple[dict, ...] = ()
    spans: tuple[ResolvedEvidenceSpan, ...] = ()
    source_url: str | None = None
    excerpt: str | None = None


class DocumentCitationResolution(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["available", "unavailable"]
    citation_id: UUID
    sources: tuple[DocumentCitationSourceView, ...] = ()
