"""Framework-independent Evidence candidates and exact BlockNote locators."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EvidenceSpan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str = Field(min_length=1, max_length=256)
    block_path: tuple[int | str, ...] = Field(min_length=1, max_length=64)
    text_path: tuple[int | str, ...] = ()
    start_cp: int | None = Field(default=None, ge=0)
    end_cp: int | None = Field(default=None, ge=0)
    fragment_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def range_is_complete(self):
        fields = (self.start_cp, self.end_cp, self.fragment_hash)
        if any(value is not None for value in fields):
            if any(value is None for value in fields) or not self.text_path or self.end_cp <= self.start_cp:
                raise ValueError("A fragment locator requires text path and a non-empty half-open range.")
        return self


class EvidenceCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_id: UUID
    revision_id: UUID
    granularity: Literal["page", "block", "fragment"]
    retention_basis: Literal["retained", "cited"]
    spans: tuple[EvidenceSpan, ...] = ()

    @model_validator(mode="after")
    def shape_matches_granularity(self):
        if self.granularity == "page" and self.spans:
            raise ValueError("Page Evidence does not carry Block spans.")
        if self.granularity in {"block", "fragment"} and not self.spans:
            raise ValueError("Block and fragment Evidence require at least one source span.")
        if self.granularity == "block" and any(span.start_cp is not None for span in self.spans):
            raise ValueError("Block Evidence uses whole-block locators, not text ranges.")
        if self.granularity == "fragment" and any(span.start_cp is None for span in self.spans):
            raise ValueError("Fragment Evidence requires text ranges for every span.")
        identities = [(span.block_path, span.text_path, span.start_cp, span.end_cp) for span in self.spans]
        if len(identities) != len(set(identities)):
            raise ValueError("Evidence spans must be unique and ordered by source occurrence.")
        return self


class CitationCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    message_index: int = Field(ge=0, le=1)
    anchor_key: str = Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f]+$")
    message_offset: int = Field(default=0, ge=0)
    evidence_indexes: tuple[Annotated[int, Field(ge=0)], ...] = Field(default=(), max_length=64)
    external_indexes: tuple[Annotated[int, Field(ge=0)], ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def unique_evidence_refs(self):
        if not self.evidence_indexes and not self.external_indexes:
            raise ValueError("Citation must reference at least one verified source.")
        if len(set(self.evidence_indexes)) != len(self.evidence_indexes):
            raise ValueError("Citation cannot link the same Evidence twice.")
        if len(set(self.external_indexes)) != len(self.external_indexes):
            raise ValueError("Citation cannot link the same external Evidence twice.")
        return self


class ExternalExcerptCandidate(BaseModel):
    """One exact, bounded quote anchored in a Run-local fetched HTML document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quote: str = Field(min_length=1, max_length=1200)
    start_cp: int = Field(ge=0)
    end_cp: int = Field(ge=1)
    excerpt_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def valid_range(self):
        if self.end_cp - self.start_cp != len(self.quote):
            raise ValueError("External excerpt range must exactly match its quoted text.")
        if sha256(self.quote.encode("utf-8")).hexdigest() != self.excerpt_hash:
            raise ValueError("External excerpt hash must match the exact quoted text.")
        return self


class ExternalEvidenceCandidate(BaseModel):
    """Durable metadata for a source actually fetched by this Run; no full body."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    provider: str = Field(min_length=1, max_length=32)
    requested_url: str = Field(min_length=8, max_length=2048)
    final_url: str = Field(min_length=8, max_length=2048)
    title: str = Field(min_length=1, max_length=512)
    content_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    fetched_at: datetime
    excerpts: tuple[ExternalExcerptCandidate, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique_excerpts(self):
        ranges = [(item.start_cp, item.end_cp, item.excerpt_hash) for item in self.excerpts]
        if len(ranges) != len(set(ranges)):
            raise ValueError("External excerpts must be unique within a source.")
        return self


class PersistedCitationIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)

    citation_id: UUID
    message_id: UUID
    anchor_key: str
    message_offset: int = Field(default=0, ge=0)
    evidence_ids: tuple[UUID, ...]
    external_source_ids: tuple[UUID, ...] = ()


class ResolvedEvidenceView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    page_id: UUID
    revision_id: UUID
    revision_number: int
    granularity: Literal["page", "block", "fragment"]
    title: str
    path: tuple[str, ...]
    blocks: tuple[dict[str, Any], ...] = ()
    spans: tuple[ResolvedEvidenceSpan, ...] = ()


class CitationResolution(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["available", "unavailable"]
    citation: PersistedCitationIdentity | None = None
    evidence: tuple[ResolvedEvidenceView, ...] = ()
    external_sources: tuple[ResolvedExternalSourceView, ...] = ()


class ResolvedEvidenceSpan(BaseModel):
    model_config = ConfigDict(frozen=True)

    block_id: str
    block_path: tuple[int | str, ...]
    text_path: tuple[int | str, ...] = ()
    start_cp: int | None = None
    end_cp: int | None = None
    start_utf16: int | None = None
    end_utf16: int | None = None
    text: str | None = None
    block: dict[str, Any]


class ResolvedExternalSourceView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    provider: str
    url: str
    title: str
    fetched_at: datetime
    excerpts: tuple[ExternalExcerptCandidate, ...]


def locator_fingerprint(granularity: str, spans: tuple[EvidenceSpan, ...] = ()) -> str:
    payload = {
        "granularity": granularity,
        "spans": [span.model_dump(mode="json") for span in spans],
    }
    normalized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(normalized.encode("utf-8")).hexdigest()


def _walk(value: Any, path: tuple[int | str, ...]) -> Any:
    for segment in path:
        if isinstance(segment, int):
            if not isinstance(value, (list, tuple)):
                raise ValueError("Evidence source path does not resolve.")
        elif not isinstance(value, dict):
            raise ValueError("Evidence source path does not resolve.")
        try:
            value = value[segment]
        except (IndexError, KeyError, TypeError):
            raise ValueError("Evidence source path does not resolve.") from None
    return value


def validate_candidate(candidate: EvidenceCandidate, blocks: list[dict[str, Any]]) -> tuple[ResolvedEvidenceSpan, ...]:
    """Verify all locators against one immutable BlockNote revision."""
    if candidate.granularity == "page":
        return ()
    from .retrieval_store import text_hash

    resolved: list[ResolvedEvidenceSpan] = []
    for span in candidate.spans:
        block = _walk(blocks, span.block_path)
        if not isinstance(block, dict) or block.get("id") != span.block_id:
            raise ValueError("Evidence Block identity does not match the captured Revision.")
        if candidate.granularity == "block":
            resolved.append(ResolvedEvidenceSpan(block_id=span.block_id, block_path=span.block_path, block=block))
            continue
        text = _walk(block, span.text_path)
        if not isinstance(text, str) or span.end_cp > len(text):
            raise ValueError("Evidence range is outside the captured source text.")
        fragment = text[span.start_cp:span.end_cp]
        if not fragment or text_hash(fragment) != span.fragment_hash:
            raise ValueError("Evidence fragment does not match the captured Revision.")
        resolved.append(ResolvedEvidenceSpan(
            block_id=span.block_id, block_path=span.block_path, text_path=span.text_path,
            start_cp=span.start_cp, end_cp=span.end_cp,
            start_utf16=len(text[:span.start_cp].encode("utf-16-le")) // 2,
            end_utf16=len(text[:span.end_cp].encode("utf-16-le")) // 2,
            text=fragment, block=block,
        ))
    return tuple(resolved)
