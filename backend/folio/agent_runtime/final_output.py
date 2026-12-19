"""Structured, Run-local answer references; displayed numbers are never identifiers."""

from uuid import UUID
from hashlib import sha256
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..evidence_domain import (
    CitationCandidate, EvidenceCandidate, ExternalExcerptCandidate,
    ExternalEvidenceCandidate,
)
from .source_ledger import SourceLedger


class ExternalCitationQuote(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID | str
    quote: str = Field(min_length=1, max_length=1200)


class AnswerCitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    anchor_key: str = Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f]+$")
    offset_cp: int = Field(ge=0)
    source_ids: tuple[UUID | str, ...] = Field(min_length=1, max_length=64)
    external_quotes: tuple[ExternalCitationQuote, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_sources(self):
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Citation source IDs must be unique within one anchor.")
        quote_ids = [item.source_id for item in self.external_quotes]
        if len(quote_ids) != len(set(quote_ids)) or not set(quote_ids) <= set(self.source_ids):
            raise ValueError("External quotes must identify unique sources in this Citation.")
        return self


class ResearchExternalCitationQuote(ExternalCitationQuote):
    source_id: UUID | str


def normalize_research_list(value):
    """兼容供应商的单一 item 包装，不添加、猜测或放宽任何来源身份。"""
    if isinstance(value, dict) and set(value) == {'item'}:
        value = value['item']
    return (value,) if isinstance(value, str) else value


class ResearchAnswerCitation(AnswerCitation):
    # Research 的位置由正文内的引用标记确定，模型无需计算 Unicode 偏移。
    offset_cp: int = Field(default=0, ge=0)
    source_ids: tuple[UUID | str, ...] = Field(min_length=1, max_length=64)
    external_quotes: tuple[ResearchExternalCitationQuote, ...] = Field(default=(), max_length=32)

    @field_validator("source_ids", mode="before")
    @classmethod
    def normalize_sources(cls, value):
        return normalize_research_list(value)

    @field_validator("offset_cp", mode="before")
    @classmethod
    def ignore_model_offset(cls, _value):
        # 输入偏移不可信；标记解析后统一按实际正文计算。
        return 0


class StructuredAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(max_length=100_000)
    citations: tuple[AnswerCitation, ...] = Field(default=(), max_length=100)

    @model_validator(mode="after")
    def valid_anchors(self):
        if len({citation.anchor_key for citation in self.citations}) != len(self.citations):
            raise ValueError("Citation anchors must be unique within a message.")
        if any(citation.offset_cp > len(self.text) for citation in self.citations):
            raise ValueError("Citation offset exceeds the answer text.")
        return self


class EditingAnswerCitation(AnswerCitation):
    """只解包无歧义的单项来源和空摘录。偏移、重复项和来源资格仍须验证。"""

    @field_validator("source_ids", mode="before")
    @classmethod
    def unwrap_single_item(cls, value):
        if isinstance(value, dict) and set(value) == {"item"} and isinstance(value["item"], str):
            return (value["item"],)
        return value

    @field_validator("external_quotes", mode="before")
    @classmethod
    def empty_quotes(cls, value):
        return () if value == "" else value


class EditingAnswer(StructuredAnswer):
    citations: tuple[EditingAnswerCitation, ...] = Field(default=(), max_length=100)


class ResearchInlineAnswer(BaseModel):
    """模型选择正文标记与外部原文摘录，引用身份和位置由服务端解析。"""
    model_config = ConfigDict(frozen=True, extra='forbid')
    text: str = Field(max_length=100_000, description=(
        'Answer in Markdown, placing [[cite:<source_alias>]] after each supported claim. '
        'Use only aliases returned during this Run.'))
    external_quotes: tuple[ResearchExternalCitationQuote, ...] = Field(default=(), max_length=32,
        description='For each cited public source, supply its alias and an exact excerpt delivered by Web Read.')


class InternalResearchAnswer(ResearchInlineAnswer):
    """仅知识库模式沿用内联引用，不让附有网址的笔记被误当作 Web Read。"""
    external_quotes: tuple[ResearchExternalCitationQuote, ...] = Field(
        default=(), max_length=0,
        description="Omit or use []. Cite Folio text only with [[cite:<source_alias>]] in text.",
    )


class MissingVerifiedCitation(ValueError):
    """A knowledge-based answer lacks the citations required for retention."""


def allows_uncited_research_gap(answer, research) -> bool:
    return (getattr(answer, "outcome", None) == "partial"
            and bool(getattr(answer, "gaps", ())) and not research.complete())


def resolve_inline_research_answer(answer: ResearchInlineAnswer, ledger: SourceLedger, web_sources) -> StructuredAnswer:
    from .document_markdown import citation_marker_labels

    labels = citation_marker_labels(answer.text, unique=False)
    if len(labels) > 100:
        raise ValueError('Too many citation markers.')
    quotes = {}
    for quote in answer.external_quotes:
        identity = ledger.resolve_reference(quote.source_id)
        if ledger.alias_for(identity) != quote.source_id or identity in quotes:
            raise ValueError('External quote identity is not a unique current Run alias.')
        quotes[identity] = quote.quote
    citations = []
    used_quotes = set()
    for label in dict.fromkeys(labels):
        identity = ledger.resolve_reference(label)
        if ledger.alias_for(identity) != label:
            raise ValueError('Citation must identify a current Run alias.')
        entry = ledger.entry(identity)
        external = ()
        if entry.source_class == 'external':
            if identity not in quotes:
                raise ValueError('A public source requires its exact excerpt.')
            external = (ExternalCitationQuote(source_id=identity, quote=quotes[identity]),)
            used_quotes.add(identity)
        citations.append(AnswerCitation(anchor_key=label, offset_cp=0, source_ids=(identity,),
                                        external_quotes=external))
    if set(quotes) != used_quotes:
        raise ValueError('External excerpts must refer to cited public sources.')
    result = normalize_research_citation_markers(StructuredAnswer(text=answer.text, citations=tuple(citations)))
    # 对正文引用、公开网页原文与证据资格沿用已有校验，绝不推断来源。
    resolve_answer_citations(result, ledger, web_sources)
    return result


class CuratorAnswer(StructuredAnswer):
    outcome: Literal["plan", "analysis", "no_recommendations", "insufficient_material"]


def finish_curator_answer(markdown, plan, ledger: SourceLedger, recommendations=()) -> CuratorAnswer:
    """模型选择证据和整理理由，服务端从已校验候选生成状态、数量和引用位置。"""
    if plan is not None or recommendations:
        sources = {
            (entry.page_id, entry.revision_id, entry.spans): entry.source_id
            for entry in ledger.entries
            if entry.source_class == "formal" and entry.retainable and entry.evidence_eligible
        }

    def selected_source_ids(refs):
        keys = dict.fromkeys(
            (ref.page_id, ref.revision_id, ref.spans)
            for ref in refs
        )
        if not keys.keys() <= sources.keys():
            raise ValueError("A Curator result has a source that no longer qualifies as Evidence.")
        return tuple(sources[key] for key in keys)

    if plan is not None:
        source_ids = selected_source_ids(ref for action in plan.actions for ref in action.sources)
        text = f"整理方案已生成，{len(plan.actions)} 项操作待审核。请从会话产物打开方案。\n\n{plan.summary}"
        # 最终消息仍绑定模型为方案选择的来源，无需再请模型复述来源列表或计算偏移。
        citations = list(
            AnswerCitation(anchor_key=f"curation-plan-{start // 64 + 1}", offset_cp=len(text),
                           source_ids=source_ids[start:start + 64])
            for start in range(0, len(source_ids), 64)
        )
        if recommendations:
            text += '\n\n**整理建议**'
            for index, item in enumerate(recommendations, start=1):
                text += f'\n\n- {item.summary}'
                if item.suggested_value:
                    text += f'（建议：{item.suggested_value}）'
                citations.append(AnswerCitation(anchor_key=f'curator-suggestion-{index}', offset_cp=len(text),
                                                source_ids=selected_source_ids(item.sources)))
        return CuratorAnswer(text=text, citations=tuple(citations), outcome="plan")

    markdown = markdown.strip()
    if markdown == "NO_RECOMMENDATIONS":
        return CuratorAnswer(text="本轮没有发现需要建议的整理操作，未生成可审核方案。",
                             outcome="no_recommendations")
    if markdown == "INSUFFICIENT_MATERIAL":
        return CuratorAnswer(text="资料不足，本轮没有生成可审核的整理方案。",
                             outcome="insufficient_material")
    if recommendations:
        # 建议已通过工具来源校验，但仍没有可审核的方案。保留模型给出的分析依据，
        # 使用服务端事实生成回执，避免另一段总结把普通建议误称为已暂存方案。
        text = "本轮没有生成可审核的整理方案。\n\n**整理建议**"
        citations = []
        for index, item in enumerate(recommendations, start=1):
            text += f"\n\n- {item.summary}"
            if item.suggested_value:
                text += f"（建议：{item.suggested_value}）"
            citations.append(AnswerCitation(anchor_key=f"curator-suggestion-{index}", offset_cp=len(text),
                                            source_ids=selected_source_ids(item.sources)))
        return CuratorAnswer(text=text, citations=tuple(citations), outcome="analysis")
    if not markdown:
        raise ValueError("An analysis or a no-plan outcome is required.")

    from .document_markdown import citation_marker_labels

    text = f"本轮没有生成可审核的整理方案。\n\n**分析与建议**\n\n{markdown}"
    citations = tuple(
        AnswerCitation(anchor_key=label, offset_cp=0, source_ids=(ledger.resolve_reference(label),))
        for label in citation_marker_labels(markdown)
    )
    if not citations and any(entry.source_class == "formal" and not entry.metadata_only
                             for entry in ledger.entries):
        raise ValueError("Content-based Curator analysis requires verified sources.")
    parsed = normalize_research_citation_markers(
        CuratorAnswer(text=text, citations=citations, outcome="analysis"),
    )
    sources_at_offset: dict[int, list[UUID]] = {}
    for citation in parsed.citations:
        sources_at_offset.setdefault(citation.offset_cp, []).extend(citation.source_ids)
    # 紧邻同一断言的证据合并为一个引用位置，仍只采用模型明确选中的来源。
    grouped = tuple(
        AnswerCitation(anchor_key=f"curator-{index}", offset_cp=offset,
                       source_ids=tuple(dict.fromkeys(source_ids)))
        for index, (offset, source_ids) in enumerate(sources_at_offset.items(), start=1)
    )
    return parsed.model_copy(update={"citations": grouped})


def resolve_answer_source_aliases(answer, ledger: SourceLedger):
    """仅解析模型明确选择的来源；证据资格和权限依旧由现有链路校验。"""
    citations = []
    for citation in answer.citations:
        sources = tuple(ledger.resolve_reference(item) for item in citation.source_ids)
        quotes = tuple(item.model_copy(update={'source_id': ledger.resolve_reference(item.source_id)})
                       for item in citation.external_quotes)
        if len(set(sources)) != len(sources) or len({item.source_id for item in quotes}) != len(quotes):
            raise ValueError('Citation sources must remain unique after resolving aliases.')
        citations.append(citation.model_copy(update={
            'source_ids': sources, 'external_quotes': quotes,
        }))
    return answer.model_copy(update={'citations': tuple(citations)})


def resolve_research_source_aliases(answer, ledger: SourceLedger):
    answer = resolve_answer_source_aliases(answer, ledger)
    assessments = tuple(item.model_copy(update={
        'source_ids': tuple(ledger.resolve_reference(source) for source in item.source_ids),
        'conflict_sources': tuple(ledger.resolve_reference(source) for source in item.conflict_sources),
    }) for item in answer.assessments)
    return answer.model_copy(update={'assessments': assessments})


def normalize_research_citation_markers(answer: StructuredAnswer) -> StructuredAnswer:
    """将模型提供的可见标记转换为 Unicode 码点位置，来源仍由账本验证。"""
    from .document_markdown import citation_marker_labels

    marker = re.compile(r'\[\[cite:([A-Za-z0-9_-]{1,64})\]\]')
    visible = citation_marker_labels(answer.text, unique=False)
    matches = list(marker.finditer(answer.text))
    labels = [item.group(1) for item in matches]
    expected = {item.anchor_key for item in answer.citations}
    if len(labels) > 100 or set(labels) != expected or tuple(labels) != visible:
        raise ValueError('Each Citation requires a visible matching marker.')
    originals = {item.anchor_key: item for item in answer.citations}
    occurrences = {}
    citations = []
    pieces = []
    previous = 0
    position = 0
    for item in matches:
        part = answer.text[previous:item.start()]
        pieces.append(part)
        position += len(part)
        label = item.group(1)
        occurrences[label] = occurrences.get(label, 0) + 1
        key = label if occurrences[label] == 1 else f'{label}:{occurrences[label]}'
        citations.append(originals[label].model_copy(update={'anchor_key': key, 'offset_cp': position}))
        previous = item.end()
    pieces.append(answer.text[previous:])
    return answer.model_copy(update={'text': ''.join(pieces), 'citations': tuple(citations)})


def resolve_answer_citations(answer: StructuredAnswer, ledger: SourceLedger, web_sources=None):
    evidence: list[EvidenceCandidate] = []
    external: list[ExternalEvidenceCandidate] = []
    citations: list[CitationCandidate] = []
    evidence_indexes: dict[UUID, int] = {}
    external_indexes: dict[UUID, int] = {}
    web_sources = web_sources or {}
    for citation in answer.citations:
        citation_evidence = []
        citation_external = []
        quotes = {item.source_id: item.quote for item in citation.external_quotes}
        for source_id in citation.source_ids:
            entry = ledger.entry(source_id)
            if entry.source_class == "formal":
                # 浏览身份只有在同一页面和修订存在唯一正文读取时才能映射为证据。
                citable_id = ledger.citable_formal_source(source_id)
                if citable_id is None:
                    raise ValueError("Citation requires an unambiguous, authorized Page read in this Run.")
                if citable_id not in evidence_indexes:
                    candidate = ledger.evidence_candidate(citable_id, retention_basis="cited")
                    evidence_indexes[citable_id] = len(evidence)
                    evidence.append(candidate)
                citation_evidence.append(evidence_indexes[citable_id])
            elif entry.source_class == "external":
                quote = quotes.get(source_id)
                page = web_sources.get(source_id)
                if not quote or page is None:
                    raise ValueError("Every external Citation requires a quote from a Web Read in this Run.")
                start = page.text.find(quote)
                if start < 0:
                    raise ValueError("External Citation quote is not an exact substring of the fetched page.")
                from .web_research import model_visible_web_body
                if quote not in model_visible_web_body(page.text):
                    raise ValueError("External Citation quote was not delivered in the Web Read excerpt.")
                if source_id not in external_indexes:
                    excerpt = ExternalExcerptCandidate(
                        quote=quote, start_cp=start, end_cp=start + len(quote),
                        excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
                    )
                    candidate = ledger.external_candidate(source_id, (excerpt,))
                    external_indexes[source_id] = len(external)
                    external.append(candidate)
                elif all(item.quote != quote for item in external[external_indexes[source_id]].excerpts):
                    current = external[external_indexes[source_id]]
                    excerpt = ExternalExcerptCandidate(
                        quote=quote, start_cp=start, end_cp=start + len(quote),
                        excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
                    )
                    external[external_indexes[source_id]] = current.model_copy(
                        update={"excerpts": current.excerpts + (excerpt,)})
                citation_external.append(external_indexes[source_id])
            else:
                raise ValueError("Citation source is not verified evidence.")
        if set(quotes) != {source_id for source_id in citation.source_ids
                           if ledger.entry(source_id).source_class == "external"}:
            raise ValueError("External quote identities must exactly match cited external sources.")
        citations.append(CitationCandidate(message_index=1, anchor_key=citation.anchor_key,
                                           message_offset=citation.offset_cp,
                                           evidence_indexes=tuple(dict.fromkeys(citation_evidence)),
                                           external_indexes=tuple(dict.fromkeys(citation_external))))
    return tuple(evidence), tuple(external), tuple(citations)


def resolve_document_external_sources(document_citations, ledger: SourceLedger, web_sources=None):
    """Resolve artifact Citations as durable evidence, even when the chat summary is uncited.

    A generated Page/Proposal has its own visible Citation anchors. Only those cited,
    exact excerpts are retained; other Web Read results remain Run-local and are dropped.
    """
    web_sources = web_sources or {}
    retained: dict[UUID, ExternalEvidenceCandidate] = {}
    for citation in document_citations:
        for source in citation.sources:
            if source.source_kind != "external":
                continue
            page = web_sources.get(source.source_id)
            quote = source.excerpt
            if not quote or page is None:
                raise ValueError("A document Citation requires an exact quote from a Web Read in this Run.")
            start = page.text.find(quote)
            if start < 0:
                raise ValueError("Document Citation quote is not an exact substring of the fetched page.")
            excerpt = ExternalExcerptCandidate(
                quote=quote, start_cp=start, end_cp=start + len(quote),
                excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
            )
            current = retained.get(source.source_id)
            if current is None:
                retained[source.source_id] = ledger.external_candidate(source.source_id, (excerpt,))
            elif all(item.excerpt_hash != excerpt.excerpt_hash for item in current.excerpts):
                retained[source.source_id] = current.model_copy(
                    update={"excerpts": current.excerpts + (excerpt,)},
                )
    return tuple(retained.values())
