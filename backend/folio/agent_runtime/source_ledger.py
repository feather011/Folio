"""Run-local provenance. Entries hold identities and locators, never source bodies."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4
from secrets import token_hex

from ..evidence_domain import EvidenceCandidate, EvidenceSpan, ExternalEvidenceCandidate


@dataclass(frozen=True)
class SourceLedgerEntry:
    source_id: UUID
    source_class: Literal["formal", "transient", "sensitive", "unknown", "external_lead", "external"]
    origin: Literal["focus", "history", "tool", "user_input"]
    retainable: bool
    page_id: UUID | None = None
    revision_id: UUID | None = None
    granularity: Literal["page", "block", "fragment"] | None = None
    spans: tuple[EvidenceSpan, ...] = ()
    evidence_eligible: bool = True
    provider: str | None = None
    requested_url: str | None = None
    final_url: str | None = None
    title: str | None = None
    content_fingerprint: str | None = None
    fetched_at: datetime | None = None
    metadata_only: bool = False


class SourceLedger:
    """Trusted services register what was actually sent; models can only refer to IDs."""

    def __init__(self):
        self._entries: dict[UUID, SourceLedgerEntry] = {}
        self._aliases: dict[str, UUID] = {}
        self._source_aliases: dict[UUID, str] = {}

    def alias_for(self, source_id: UUID) -> str:
        """别名只代表本 Run 的已登记身份，不赋予读取或引用权限。"""
        self.entry(source_id)
        if source_id not in self._source_aliases:
            alias = 's' + token_hex(8)
            while alias in self._aliases:
                alias = 's' + token_hex(8)
            self._aliases[alias] = source_id
            self._source_aliases[source_id] = alias
        return self._source_aliases[source_id]

    def evidence_aliases(self, *, page_id: UUID | None = None, revision_id: UUID | None = None) -> tuple[str, ...]:
        """纠错只提示本轮已分配、仍有正文资格的身份，不创建别名或替模型选证据。"""
        return tuple(
            alias for identity, alias in self._source_aliases.items()
            if self.citable_formal_source(identity) is not None
            and (page_id is None or self.entry(identity).page_id == page_id)
            and (revision_id is None or self.entry(identity).revision_id == revision_id)
        )

    def resolve_reference(self, value: UUID | str) -> UUID:
        if isinstance(value, UUID):
            source_id = value
        elif isinstance(value, str) and value in self._aliases:
            source_id = self._aliases[value]
        else:
            try:
                source_id = UUID(value)
            except (ValueError, TypeError, AttributeError):
                raise ValueError('Unknown Run source identity.') from None
        self.entry(source_id)
        return source_id

    def register_formal(
        self, *, origin: Literal["focus", "history", "tool"], page_id: UUID, revision_id: UUID,
        granularity: Literal["page", "block", "fragment"], spans: tuple[EvidenceSpan, ...] = (),
        retainable: bool = True, evidence_eligible: bool = True, metadata_only: bool = False,
    ) -> UUID:
        # Validate shape with the same locator contract used by Evidence persistence.
        EvidenceCandidate(page_id=page_id, revision_id=revision_id, granularity=granularity,
                          retention_basis="cited", spans=spans)
        source_id = uuid4()
        # 元数据不代表模型收到了正文，调用方设置错误也不能获得证据资格。
        evidence_eligible = evidence_eligible and not metadata_only
        self._entries[source_id] = SourceLedgerEntry(
            source_id, "formal", origin, retainable, page_id, revision_id, granularity, spans, evidence_eligible,
            metadata_only=metadata_only,
        )
        return source_id

    def register_nonretainable(
        self, *, source_class: Literal["transient", "sensitive", "unknown", "external_lead"],
        origin: Literal["focus", "history", "tool", "user_input"],
    ) -> UUID:
        source_id = uuid4()
        self._entries[source_id] = SourceLedgerEntry(source_id, source_class, origin, False)
        return source_id

    def register_external(self, *, provider: str, requested_url: str, final_url: str,
                          title: str, content_fingerprint: str, fetched_at: datetime) -> UUID:
        """Register verified source metadata only; extracted body remains Run-local."""
        source_id = uuid4()
        self._entries[source_id] = SourceLedgerEntry(
            source_id=source_id, source_class="external", origin="tool", retainable=True,
            provider=provider, requested_url=requested_url, final_url=final_url,
            title=title, content_fingerprint=content_fingerprint, fetched_at=fetched_at,
        )
        return source_id

    def external_candidate(self, source_id: UUID, excerpts):
        entry = self._entries.get(source_id)
        if (entry is None or entry.source_class != "external" or not entry.evidence_eligible or entry.provider is None
                or entry.requested_url is None or entry.final_url is None or entry.title is None
                or entry.content_fingerprint is None or entry.fetched_at is None):
            raise ValueError("Source is not a verified external HTML read.")
        return ExternalEvidenceCandidate(
            source_id=source_id, provider=entry.provider, requested_url=entry.requested_url,
            final_url=entry.final_url, title=entry.title,
            content_fingerprint=entry.content_fingerprint, fetched_at=entry.fetched_at,
            excerpts=tuple(excerpts),
        )

    def evidence_candidate(self, source_id: UUID, *, retention_basis: Literal["retained", "cited"]):
        entry = self._entries.get(source_id)
        if (entry is None or entry.source_class != "formal" or not entry.retainable
                or not entry.evidence_eligible or entry.metadata_only):
            raise ValueError("Source is not eligible for durable Evidence.")
        return EvidenceCandidate(page_id=entry.page_id, revision_id=entry.revision_id,
                                 granularity=entry.granularity, retention_basis=retention_basis,
                                 spans=entry.spans)

    def mark_body_not_delivered(self, source_id: UUID) -> None:
        """保留来源依赖，但撤销未返回模型正文的证据资格。"""
        entry = self.entry(source_id)
        if entry.source_class not in {'formal', 'external'}:
            raise ValueError('Only formal or external source reads can be marked undelivered.')
        self._entries[source_id] = replace(entry, evidence_eligible=False, metadata_only=True)

    def citable_formal_source(self, source_id: UUID) -> UUID | None:
        """仅返回所选来源本身，发现身份不能自动替换为正文证据。"""
        entry = self._entries.get(source_id)
        if entry is None or entry.source_class != "formal" or not entry.retainable:
            return None
        return source_id if entry.evidence_eligible and not entry.metadata_only else None

    def require_retainable_derivation(self, source_ids: tuple[UUID, ...]) -> None:
        # A model-provided source list is not proof that its output is independent
        # of other content already visible to that model. Conservatively reject
        # actual transient/sensitive inputs. Search leads contain only a title and
        # URL; they can guide Web Read but are never citable or durable sources.
        if any(not entry.retainable and entry.source_class != "external_lead"
               for entry in self._entries.values()):
            raise ValueError("The run context includes non-retainable input.")
        if not source_ids or any(source_id not in self._entries for source_id in source_ids):
            raise ValueError("Unknown derived provenance cannot be persisted.")
        if any(not self._entries[source_id].retainable for source_id in source_ids):
            raise ValueError("Derived content depends on non-retainable input.")

    @property
    def entries(self) -> tuple[SourceLedgerEntry, ...]:
        return tuple(self._entries.values())

    def contains(self, source_id: UUID) -> bool:
        return source_id in self._entries

    def entry(self, source_id: UUID) -> SourceLedgerEntry:
        try:
            return self._entries[source_id]
        except KeyError:
            raise ValueError("Unknown Run source identity.") from None
