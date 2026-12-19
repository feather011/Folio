"""Bounded in-memory document assembly inside one existing Agent Run."""

from dataclasses import dataclass, field
import json
import re
from uuid import UUID, uuid4

from .editing_operations import EditOperationRejected, validate_generated_document
from .research_plans import ResearchPlan


@dataclass
class EditingBuildSection:
    blocks: tuple[dict, ...]
    source_ids: tuple[UUID, ...]
    document_citations: tuple[object, ...]


@dataclass
class EditingBuildState:
    """Partial sections stay process-local; only a fully assembled draft can be persisted."""

    plan: ResearchPlan
    ledger: object
    max_bytes: int = 2_000_000
    sections: dict[str, EditingBuildSection] = field(default_factory=dict)
    title: str | None = None
    candidate_staged: bool = False
    finalizer_tool_id: str = 'create_page_draft_candidate'
    require_external_source: bool = False
    require_internal_source: bool = False
    research_state: object | None = field(default=None, repr=False)
    section_outcome_counts: dict[str, int] = field(default_factory=dict, repr=False)
    section_body_feedback_issued: set[str] = field(default_factory=set, repr=False)

    def add_section(self, section_id: str, blocks: list[dict], source_ids=(), document_citations=(), title=None):
        dimensions = {item.id: item for item in self.plan.dimensions}
        if section_id not in dimensions:
            raise EditOperationRejected("Section is not part of the frozen Editing plan.")
        if section_id in self.sections:
            raise EditOperationRejected("This planned section already has a candidate; revise the document as a whole.")
        if title is not None:
            normalized_title = " ".join(title.split()) if isinstance(title, str) else ""
            if not normalized_title or len(normalized_title) > 120:
                raise EditOperationRejected("The planned document title is invalid.")
        normalized = validate_generated_document(blocks)
        # 章节计划是用户刚确认的结构。模型只返回正文时补上计划标题，
        # 避免多节内容落成一串没有层级的段落；模型已经提供开头标题时不重复插入。
        if normalized and normalized[0].get('type') != 'heading':
            objective = dimensions[section_id].objective.strip()
            heading = re.split(r'[：:,，。；;—–]', objective, maxsplit=1)[0].strip() or objective[:64]
            normalized.insert(0, {
                'id': str(uuid4()), 'type': 'heading', 'props': {'level': 2},
                'content': [{'type': 'text', 'text': heading[:80], 'styles': {}}], 'children': [],
            })
        known = set(self.sections)
        block_ids = set()

        def collect(items):
            for block in items:
                block_id = block.get("id")
                if block_id in block_ids:
                    raise EditOperationRejected("Block IDs must be unique across document sections.")
                block_ids.add(block_id)
                collect(block.get("children", []))

        for section in self.sections.values():
            collect(list(section.blocks))
        collect(normalized)
        source_ids = tuple(dict.fromkeys(source_ids))
        for source_id in source_ids:
            entry = self.ledger.entry(source_id)
            if not entry.retainable or entry.source_class not in {"formal", "external"}:
                raise EditOperationRejected("A section may cite only an actual retainable source.")
        citations = tuple(document_citations)
        # Legacy internal callers may attach source-only references without a
        # rendered anchor. Only anchored citations participate in ID uniqueness.
        citation_ids = {item.citation_id for item in citations if getattr(item, "citation_id", None)}
        if any(citation_ids.intersection(
                prior.citation_id for prior in section.document_citations
                if getattr(prior, "citation_id", None)
        ) for section in self.sections.values()):
            raise EditOperationRejected("Document Citation IDs must be unique across sections.")
        updated = {**self.sections, section_id: EditingBuildSection(normalized, source_ids, citations)}
        payload = [block for section in updated.values() for block in section.blocks]
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > self.max_bytes:
            raise EditOperationRejected("The assembled Editing draft exceeds the size limit.")
        self.sections[section_id] = updated[section_id]
        # A provider may repeat a section heading as a document title on each
        # call. Keep the first accepted title as the stable candidate title;
        # a later mismatch must not discard an otherwise valid section.
        if title is not None and self.title is None:
            self.title = normalized_title

    def assemble(self):
        missing = self.missing_required_sections()
        if missing:
            raise EditOperationRejected("The document is incomplete; generate every required planned section first.")
        # Preserve the frozen plan's order even if the model staged sections out of order.
        ordered = [self.sections[item.id] for item in self.plan.dimensions if item.id in self.sections]
        blocks = [block for section in ordered for block in section.blocks]
        external_was_read = any(entry.source_class == 'external' and entry.retainable and entry.evidence_eligible
                                for entry in self.ledger.entries)
        if self.require_external_source and external_was_read and not any(
            self.ledger.entry(source_id).source_class == 'external'
            for section in ordered for citation in section.document_citations for source_id in citation.source_ids
        ):
            raise EditOperationRejected(
                'The user explicitly requested a public source; include a Citation backed by a verified Web Read.'
            )
        if self.require_external_source and not external_was_read:
            # A search/read attempt can legitimately fail. Keep the resulting document
            # honest and useful by making the unmet public-source requirement explicit.
            blocks.extend((
                {'id': str(uuid4()), 'type': 'heading', 'props': {'level': 2},
                 'content': [{'type': 'text', 'text': '证据缺口', 'styles': {}}], 'children': []},
                {'id': str(uuid4()), 'type': 'paragraph', 'props': {},
                 'content': [{'type': 'text',
                              'text': '本任务要求核验公开网页来源，但本次未能读取到可引用的网页。请将相关结论视为尚未完成外部核验。',
                              'styles': {}}], 'children': []},
            ))
        if self.require_internal_source:
            internal_was_read = bool(getattr(self.research_state, 'has_verified_internal_source', False))
            if internal_was_read and not any(
                self.ledger.entry(source_id).source_class == 'formal'
                and self.ledger.entry(source_id).evidence_eligible
                for section in ordered for citation in section.document_citations
                for source_id in citation.source_ids
            ):
                raise EditOperationRejected(
                    'The user explicitly requested internal Folio material; include a Citation backed by a read Folio Page.'
                )
            if not internal_was_read:
                blocks.extend((
                    {'id': str(uuid4()), 'type': 'heading', 'props': {'level': 2},
                     'content': [{'type': 'text', 'text': '证据缺口', 'styles': {}}], 'children': []},
                    {'id': str(uuid4()), 'type': 'paragraph', 'props': {},
                     'content': [{'type': 'text',
                                  'text': '本任务要求核验内部 Folio 来源，但本次未能读取到可引用的内部页面。请将相关结论视为尚未完成内部资料核验。',
                                  'styles': {}}], 'children': []},
                ))
        return (
            validate_generated_document(blocks),
            tuple(dict.fromkeys(source_id for section in ordered for source_id in section.source_ids)),
            tuple(citation for section in ordered for citation in section.document_citations),
        )

    def missing_required_sections(self):
        """Return stable, sorted IDs so the model can resume without a tool retry."""
        required = {item.id for item in self.plan.dimensions if item.required}
        return tuple(item.id for item in self.plan.dimensions
                     if item.required and item.id not in self.sections)
