"""Run-local research business rules. Pydantic AI remains the only execution loop."""

from dataclasses import dataclass, field
from hashlib import sha256
import time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .final_output import StructuredAnswer, ResearchAnswerCitation, normalize_research_list
from .research_plans import ResearchDimension, ResearchPlan
from .request_budget import (
    MAX_PLANNED_EDITING_MODEL_REQUESTS, MAX_RUN_MODEL_REQUESTS, RequestBudget, RequestBudgetExceeded,
)

MAX_REQUIRED_PUBLIC_READ_ATTEMPTS = 3
MAX_DUPLICATE_PUBLIC_READ_FEEDBACK = 2


class DimensionAssessment(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    dimension_id: str
    status: Literal['partial', 'covered', 'conflicted', 'unsupported'] = Field(description=
        'covered: the requested objective is answered; conflicted: both requested viewpoints have evidence; '
        'partial/unsupported: necessary facts for the actual objective are missing. '
        'Optional implementation details or unrequested benchmarks do not make an answered objective partial.')
    source_ids: tuple[UUID | str, ...] = Field(default=(), max_length=32)
    relevance: str = Field(min_length=1, max_length=500)
    quality: str = Field(min_length=1, max_length=500)
    consistency: str = Field(min_length=1, max_length=500)
    gap: str = Field(default='', max_length=500, description=
        'Only missing facts REQUIRED by this objective. Use an empty string for covered. '
        'Use limitations for optional/out-of-objective caveats, including unrequested production measurements.')
    limitations: tuple[str, ...] = Field(default=(), max_length=8)
    conflict_sources: tuple[UUID | str, ...] = Field(default=(), max_length=16)

    @field_validator('source_ids', 'conflict_sources', mode='before')
    @classmethod
    def normalize_single_source(cls, value):
        # 只修正单个来源的形状；后续仍须通过来源账本及覆盖校验。
        return normalize_research_list(value)

    @field_validator('limitations', mode='before')
    @classmethod
    def normalize_single_limitation(cls, value):
        # 供应商常把单条可选限制输出为字符串；规范化它不改变评估语义，
        # 也避免把一次正常模型差异变成消耗请求预算的 Schema 重试。
        return normalize_research_list(value)

    @model_validator(mode='after')
    def consistent_coverage(self):
        if self.gap.strip().casefold() in {'none', 'n/a', '无', '无明显缺口', '无实质缺口'}:
            object.__setattr__(self, 'gap', '')
        if self.status == 'covered' and self.gap.strip():
            raise ValueError('Covered means the actual objective is answered: gap must be empty. '
                             'Put optional caveats in limitations, or use partial for a real required gap.')
        return self


class ResearchAnswer(StructuredAnswer):
    citations: tuple[ResearchAnswerCitation, ...] = Field(default=(), max_length=100)
    outcome: Literal['complete', 'partial']
    assessments: tuple[DimensionAssessment, ...] = Field(default=(), max_length=8)
    gaps: tuple[str, ...] = Field(default=(), max_length=16)
    conflicts: tuple[str, ...] = Field(default=(), max_length=16)

    @field_validator('citations', mode='before')
    @classmethod
    def normalize_citation_models(cls, value):
        return tuple(item.model_dump() if isinstance(item, BaseModel) else item for item in value)


@dataclass
class ResearchState:
    plan: ResearchPlan
    ledger: object
    max_model_requests: int = MAX_RUN_MODEL_REQUESTS
    max_operations: int = 12
    max_exploration_requests: int = 8
    deadline: float = field(default_factory=lambda: time.monotonic() + 240)
    synthesis_seconds: float = 25
    stage: str = 'exploration'
    stop_reason: str | None = None
    stop_before_next_request: str | None = None
    forced_external_action: str | None = None
    require_internal_source: bool = False
    internal_search_tools: tuple[str, ...] = ()
    forced_internal_tool: str | None = None
    attempted_internal_search_tools: set[str] = field(default_factory=set)
    internal_tree_browse_attempted: bool = False
    required_internal_page_ids: set[UUID] = field(default_factory=set)
    internal_read_attempted: bool = False
    internal_source_exhausted: bool = False
    planned_section_output_tokens: int | None = None
    planned_context_reserve_tokens: int = 0
    planned_editing_build: object | None = field(default=None, repr=False)
    require_external_source: bool = False
    duplicate_public_read_feedback: int = 0
    public_read_exhausted: bool = False
    assessments: dict[str, DimensionAssessment] = field(default_factory=dict)
    assessment_rejection_count: int = 0
    max_assessment_rejections: int = 2
    operations: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    searches: set[str] = field(default_factory=set)
    request_count: int = 0
    soft_compaction_attempted: bool = False
    soft_compaction_attempts: int = 0
    settled_tokens: int = 0
    final_request_due: bool = False
    _sources_seen: set[tuple] = field(default_factory=set)
    _evidence_seen: set[tuple] = field(default_factory=set)
    _request_context: tuple | None = field(default=None, repr=False)
    _pending_returns: dict = field(default_factory=dict, repr=False)

    @classmethod
    def for_planned_editing(cls, plan: ResearchPlan, ledger, budget: RequestBudget | None = None,
                            *, max_model_requests: int = MAX_PLANNED_EDITING_MODEL_REQUESTS):
        """Reserve a finite planned-build budget for required sections and final review.

        The reserve is one request per required section, one whole-candidate tool
        request, one final reviewed answer, and one bounded correction request.
        Ordinary Runs keep their smaller cap; planned builds use a fixed ceiling.
        """
        required_sections = sum(1 for dimension in plan.dimensions if dimension.required)
        # Reserve requests for every section, candidate assembly, final review,
        # one ordinary correction, and bounded schema/tool recovery. Invalid
        # provider calls still count against Core's unchanged hard Run limit.
        finalization_reserve = required_sections + 6
        run_limit = min(max_model_requests, 256)
        if run_limit < finalization_reserve:
            raise RequestBudgetExceeded('Configured request limit cannot preserve planned finalization resources.')
        exploration_limit = min(8, run_limit - finalization_reserve)
        budget = budget or RequestBudget(30_000, 6_144, 512)
        # Bound each section response against the cumulative history that the next
        # request must resend. Preserve room for the final candidate/tool envelope.
        available = (budget.max_total_tokens - budget.reserve_output_tokens
                     - budget.safety_margin_tokens - 5_000)
        section_output_tokens = min(
            budget.reserve_output_tokens,
            max(512, available // max(2, required_sections + 1)),
        )
        context_reserve = required_sections * section_output_tokens + 512
        return cls(plan, ledger, max_model_requests=run_limit,
                   max_exploration_requests=exploration_limit,
                   planned_section_output_tokens=section_output_tokens,
                   planned_context_reserve_tokens=context_reserve)

    def model_settings_for_request(self, settings, *, deepseek=False):
        """Apply phase-specific output/reasoning limits without changing the Run cap.

        DeepSeek defaults to high thinking and counts reasoning tokens against the
        response output ceiling. Planned drafting uses low effort while gathering
        sources and disables hidden reasoning during structured document emission,
        leaving the response budget for section JSON and final review.
        """
        result = dict(settings or {})
        if deepseek:
            result['openai_reasoning_effort'] = 'none' if self.stage == 'synthesis' else 'low'
        if self.forced_internal_tool is not None:
            result['tool_choice'] = [self.forced_internal_tool]
        elif self.forced_external_action is not None:
            result['tool_choice'] = [f'web_{self.forced_external_action}']
        if self.stage == 'synthesis' and self.planned_section_output_tokens is not None:
            configured = result.get('max_tokens')
            if type(configured) is int and configured > 0:
                result['max_tokens'] = min(configured, self.planned_section_output_tokens)
        if self.stage == 'synthesis' and self.planned_editing_build is not None:
            # 按业务状态只允许当前一步的写入工具，避免模型重放旧搜索/读取调用，
            # 也不让章节未齐时提前调用整页组装器；候选落内存后再关闭函数工具。
            build = self.planned_editing_build
            if getattr(build, 'candidate_staged', False):
                result['tool_choice'] = 'none'
            elif build.missing_required_sections():
                result['tool_choice'] = ['add_editing_document_section']
            else:
                result['tool_choice'] = [build.finalizer_tool_id]
        return result

    def compact_model_messages(self, messages):
        """Prune only staged section bodies from the next provider request copy."""
        if self.stage != 'synthesis' or self.planned_section_output_tokens is None:
            return messages
        from .request_budget import compact_planned_section_history
        return compact_planned_section_history(messages)

    @property
    def dimensions(self):
        return {d.id: d for d in self.plan.dimensions}

    @property
    def exploration_request_limit(self):
        """Leave at least one request for a synthesis/finalization pass."""
        return min(self.max_exploration_requests, max(0, self.max_model_requests - 1))

    def dimension(self, value):
        if value == 'main' and 'main' not in self.dimensions:
            # Existing single-question tool calls use the default `main`. For a
            # structured multi-section plan, bind that default deterministically
            # to the first planned dimension instead of spending a retry on an
            # invalid alias; the planner prompt still asks for explicit IDs.
            return next(iter(self.dimensions))
        if value not in self.dimensions:
            valid_ids = ', '.join(self.dimensions)
            # 模型把默认 main 用在多维计划时，明确返回可用 ID，避免盲目重复工具调用。
            raise ValueError(f'Unknown research dimension. Use one of: {valid_ids}.')
        return value

    def before_operation(self, dimension, method, query):
        dimension = self.dimension(dimension)
        if self.stage != 'exploration':
            raise ValueError('Research exploration has stopped. Synthesize now.')
        if len(self.operations) >= self.max_operations or time.monotonic() + self.synthesis_seconds >= self.deadline:
            self.synthesize('exploration_budget')
            raise ValueError('Exploration allowance is exhausted. Synthesize with explicit gaps.')
        if self.assessments.get(dimension) and self.assessments[dimension].status == 'covered':
            raise ValueError('This dimension is covered. Assess remaining gaps or synthesize.')
        key = sha256((method + ':' + ' '.join(query.casefold().split())).encode()).hexdigest()
        if key in self.searches:
            raise ValueError('Duplicate research operation; pursue an actual unresolved gap instead.')
        return dimension, key

    def operation_was_attempted(self, method, query):
        """Check a normalized operation key without raising for a recoverable repeat."""
        key = sha256((method + ':' + ' '.join(query.casefold().split())).encode()).hexdigest()
        return key in self.searches

    def begin_internal_tool(self, tool_name: str) -> None:
        """Consume a forced internal action before I/O so failures cannot trap the Run."""
        if not self.require_internal_source:
            return
        if self.forced_internal_tool == tool_name:
            self.forced_internal_tool = None
        if tool_name in self.internal_search_tools:
            self.attempted_internal_search_tools.add(tool_name)
        elif tool_name == 'browse_knowledge_tree':
            self.internal_tree_browse_attempted = True
        elif tool_name == 'read_page':
            self.internal_read_attempted = True

    def record(self, method, dimension, key, source_ids, *, delivered=True, discovery_delivered=True):
        dimension = self.dimension(dimension)
        identities = set()
        evidence = set()
        for source in source_ids:
            entry = self.ledger.entry(source)
            if entry.source_class != 'formal':
                raise ValueError('Research source must be a trusted formal identity.')
            if discovery_delivered:
                identities.add(('formal', entry.page_id, entry.revision_id))
            if delivered and entry.evidence_eligible and not entry.metadata_only:
                evidence.add((entry.page_id, entry.revision_id, entry.granularity,
                              tuple(span.model_dump_json() for span in entry.spans)))
        new = len(identities - self._sources_seen)
        # 正文或片段的实际交付独立于页面发现，才能识别首次阅读与不同证据范围。
        new += len(evidence - self._evidence_seen)
        self._sources_seen.update(identities)
        self._evidence_seen.update(evidence)
        self.searches.add(key)
        self.operations.append({'method': method, 'dimension': dimension, 'key': key,
                                'source_ids': tuple(source_ids), 'new_sources': new})
        search_tool = {'keyword': 'search_keywords', 'semantic': 'search_semantic'}.get(method)
        if self.require_internal_source and search_tool in self.internal_search_tools:
            # 成功结果也记入尝试集合；这样 fallback 取决于真实已执行的工具，
            # 不依赖调用方是否恰好经过单独的“开始工具”钩子。
            self.attempted_internal_search_tools.add(search_tool)
            self.forced_internal_tool = None
            if source_ids and discovery_delivered:
                self.required_internal_page_ids = {
                    self.ledger.entry(source).page_id for source in source_ids
                    if self.ledger.entry(source).page_id is not None
                }
                self.forced_internal_tool = 'read_page'
            elif not self.internal_source_next_action():
                self.internal_source_exhausted = True
        if self.require_internal_source and method == 'browse' and discovery_delivered:
            self.internal_tree_browse_attempted = True
            browsed_page_ids = {
                self.ledger.entry(source).page_id for source in source_ids
                if self.ledger.entry(source).page_id is not None
            }
            # A single-page frozen scope is unambiguous. Read that exact page
            # instead of letting a model's unsuccessful keyword query turn an
            # explicit @ reference into an unsupported evidence gap.
            if len(browsed_page_ids) == 1 and self.internal_search_tools:
                self.required_internal_page_ids = browsed_page_ids
                self.forced_internal_tool = 'read_page'
        if self.require_internal_source and method == 'read':
            self.forced_internal_tool = None
            self.required_internal_page_ids.clear()
        self.events.append({'stage': self.stage, 'action': 'read' if method == 'read' else 'search',
                            'dimension_id': dimension, 'method': method, 'source_count': len(source_ids)})

    def record_web_leads(self, method, dimension, key, count, source_ids=()):
        """Track transient leads separately from HTML sources actually read."""
        dimension = self.dimension(dimension)
        identities = set()
        for source in source_ids:
            entry = self.ledger.entry(source)
            if entry.source_class != 'external' or not entry.retainable or not entry.evidence_eligible:
                raise ValueError('Only a verified Web Read can be assessed as external evidence.')
            identities.add(('external', source))
        new = len(identities - self._sources_seen)
        self._sources_seen.update(identities)
        self.searches.add(key)
        self.operations.append({'method': method, 'dimension': dimension, 'key': key,
                                'source_ids': tuple(source_ids), 'new_sources': new, 'candidate_count': count})
        if self.forced_external_action == method.removeprefix('web_'):
            self.forced_external_action = None
        if self.require_external_source and method == 'web_search' and count:
            self.forced_external_action = 'read'
        self.events.append({'stage': self.stage, 'action': 'search', 'dimension_id': dimension,
                            'method': method, 'source_count': 0, 'candidate_count': count})

    def shared_read_sources(self):
        """返回本 Run 中真实读过、仍符合证据资格的来源身份。"""
        return {source for op in self.operations if op['method'] in {'read', 'web_read'}
                for source in op['source_ids']
                if (entry := self.ledger.entry(source)).source_class in {'formal', 'external'}
                and entry.retainable and entry.evidence_eligible}

    def assess(self, value: DimensionAssessment, *, final=False):
        try:
            value = value.model_copy(update={
                'source_ids': tuple(self.ledger.resolve_reference(item) for item in value.source_ids),
                'conflict_sources': tuple(self.ledger.resolve_reference(item) for item in value.conflict_sources),
            })
        except ValueError:
            raise ValueError('Assessment contains a source not actually read/retrieved for this dimension.') from None
        dimension = self.dimension(value.dimension_id)
        if self.stage != 'exploration' and not final:
            raise ValueError('Cannot alter evidence assessment after synthesis starts.')
        actual = {source for op in self.operations if op['dimension'] == dimension for source in op['source_ids']}
        # Full Focus was actually injected by the trusted Runtime, independently of model operations.
        actual.update(e.source_id for e in self.ledger.entries if e.origin == 'focus' and e.evidence_eligible)
        # 一次真实正文读取可以支持多个维度；仅复用已完成的 read，不把搜索线索当成正文。
        shared_reads = self.shared_read_sources()
        reused = set(value.source_ids) - actual
        actual.update(shared_reads)
        def valid_aliases():
            # 反馈仅列举已交付且可持久化的候选，不替模型选择支持结论的证据。
            return ', '.join(self.ledger.alias_for(item) for item in sorted(actual, key=str)
                             if (entry := self.ledger.entry(item)).retainable
                             and entry.evidence_eligible and not entry.metadata_only
                             and entry.source_class in {'formal', 'external'}) or '(none yet)'
        if not set(value.source_ids) <= actual:
            # 反馈沿用本 Run 的模型侧身份，不能要求模型从内部 UUID 猜测来源。
            valid = valid_aliases()
            raise ValueError(f'Assessment contains a source not actually read/retrieved for this dimension. '
                             f'Valid source_ids: {valid}.')
        for source in value.source_ids:
            entry = self.ledger.entry(source)
            if entry.source_class == 'formal':
                self.ledger.evidence_candidate(source, retention_basis='cited')
            elif entry.source_class != 'external' or not entry.retainable or not entry.evidence_eligible:
                raise ValueError('Assessment contains a source that is not verified evidence.')
        if value.status in {'covered', 'conflicted'} and not value.source_ids:
            valid = valid_aliases()
            raise ValueError('Covered dimensions require actual eligible evidence. '
                             f'Use source_ids from this dimension: {valid}.')
        if value.status in {'partial', 'unsupported'} and not value.gap.strip():
            raise ValueError('Uncovered dimensions require an explicit gap.')
        if value.status == 'unsupported' and not any(op['dimension'] == dimension for op in self.operations):
            raise ValueError('An unsupported assessment requires an actual search/read attempt.')
        if value.status == 'conflicted':
            identities = set()
            for source in value.conflict_sources:
                entry = self.ledger.entry(source)
                identities.add(('formal', entry.page_id, entry.revision_id) if entry.source_class == 'formal'
                               else ('external', source))
            if len(identities) < 2 or not set(value.conflict_sources) <= set(value.source_ids):
                raise ValueError('A conflict requires at least two actual source identities.')
        self.assessments[dimension] = value.model_copy(update={'dimension_id': dimension})
        event = {'stage': self.stage, 'action': 'assessment',
                 'dimension_id': dimension, 'coverage': value.status}
        if reused:
            event['method'] = 'shared_read'
        self.events.append(event)

    def discover(self, dimension: ResearchDimension, parent_id: str, relevance: str):
        self.dimension(parent_id)
        if (self.stage != 'exploration' or len(self.dimensions) >= 8 or not relevance.strip()
                or len(self.operations) >= self.max_operations
                or time.monotonic() + self.synthesis_seconds >= self.deadline):
            raise ValueError('New dimension is outside the remaining research bounds.')
        if dimension.id in self.dimensions:
            raise ValueError('Dimension already exists.')
        self.plan = self.plan.model_copy(update={'dimensions': (*self.plan.dimensions, dimension)})
        self.events.append({'stage': self.stage, 'action': 'dimension-added', 'dimension_id': dimension.id})

    def complete(self):
        dimensions_complete = all(d.id in self.assessments and self.assessments[d.id].status in {'covered', 'conflicted'}
                                  and not self.assessments[d.id].gap for d in self.plan.dimensions if d.required)
        return (dimensions_complete
                and (not self.require_external_source or self.has_verified_external_source)
                and (not self.require_internal_source or self.has_verified_internal_source))

    @property
    def has_verified_external_source(self):
        return any(entry.source_class == 'external' and entry.retainable and entry.evidence_eligible
                   for entry in self.ledger.entries)

    @property
    def has_verified_internal_source(self):
        # Search snippets are only leads. Require a successfully read exact Page
        # or a Full Focus source that was actually injected into this Run.
        read_ids = {source for operation in self.operations if operation['method'] == 'read'
                    for source in operation['source_ids']}
        return any(entry.source_class == 'formal' and entry.retainable and entry.evidence_eligible
                   and (entry.source_id in read_ids or entry.origin == 'focus')
                   for entry in self.ledger.entries)

    def internal_source_next_action(self):
        """Return at most one internal search fallback, then one exact Page read."""
        if (not self.require_internal_source or self.has_verified_internal_source
                or self.internal_source_exhausted or self.internal_read_attempted):
            return None
        if self.required_internal_page_ids:
            return 'read_page'
        has_candidates = any(
            operation['method'] in {'keyword', 'semantic'} and operation['source_ids']
            for operation in self.operations
        )
        if has_candidates:
            return 'read_page'
        for tool_name in self.internal_search_tools:
            if tool_name not in self.attempted_internal_search_tools:
                return tool_name
        # One bounded browse fallback lets a frozen single-Page @ scope be read
        # even when the user's phrasing does not match its indexed keywords.
        if self.internal_search_tools and not self.internal_tree_browse_attempted:
            return 'browse_knowledge_tree'
        return None

    def external_source_next_action(self):
        """Return a bounded action while an explicitly requested source type is still missing."""
        if (not self.require_external_source or self.has_verified_external_source
                or self.public_read_exhausted):
            return None
        web_operations = [op for op in self.operations if op['method'] in {'web_search', 'web_read'}]
        if not web_operations:
            return 'search'
        has_hits = any(op['method'] == 'web_search' and op.get('candidate_count', 0) > 0
                       for op in web_operations)
        read_attempts = sum(op['method'] == 'web_read' for op in web_operations)
        if has_hits and read_attempts < MAX_REQUIRED_PUBLIC_READ_ATTEMPTS:
            return 'read'
        # Empty searches or three failed reads allow an honest partial result.
        return None

    def reject_assessment(self):
        """Bound malformed/provider-invalid assessments before they consume draft budget."""
        if self.stage != 'exploration':
            return False
        self.assessment_rejection_count += 1
        self.events.append({'stage': self.stage, 'action': 'assessment-rejected',
                            'attempt': self.assessment_rejection_count})
        if self.assessment_rejection_count >= self.max_assessment_rejections:
            self.synthesize('exploration_budget')
            return True
        return False

    def synthesize(self, reason):
        if reason not in {'sufficient_evidence', 'no_new_sources', 'scope_exhausted', 'exploration_budget'}:
            raise ValueError('Invalid research stop cause.')
        if self.stage == 'synthesis':
            if reason != self.stop_reason:
                raise ValueError('Research stop cause is already frozen.')
            return
        if reason == 'sufficient_evidence' and not self.complete():
            raise ValueError('Required dimensions have not been assessed with sufficient evidence.')
        if reason == 'no_new_sources' and (len(self.operations) < 2 or any(
                op['new_sources'] for op in self.operations[-2:])):
            raise ValueError('No-new-source stop is not supported by actual operations.')
        if reason == 'scope_exhausted' and not self.operations:
            raise ValueError('Scope exhaustion requires actual exploration.')
        self.stage, self.stop_reason = 'synthesis', reason
        self.events.append({'stage': self.stage, 'action': 'stopped', 'stop_reason': reason,
                            'outcome': 'complete' if self.complete() else 'partial'})

    def prepare_next_model_request(self):
        """Apply a soft stop before Pydantic AI prepares the next request's tools."""
        if self.stage == 'exploration':
            remaining = self.max_model_requests - self.request_count
            # 中文注释：探索请求额度为零时，清除强制工具并直接尝试一次综合；
            # 完整 Token 预算仍会在请求发送前复核，不能容纳就安全失败。
            if self.exploration_request_limit == 0:
                self._close_required_sources_at_budget_boundary()
                self.forced_internal_tool = None
                self.forced_external_action = None
                self.stop_before_next_request = None
                self.synthesize('exploration_budget')
                return
            if remaining <= 1 or self.final_request_due:
                self._close_required_sources_at_budget_boundary()
                self.forced_internal_tool = None
                self.forced_external_action = None
                self.stop_before_next_request = None
                self.synthesize('exploration_budget')
                return
        if self.stage == 'exploration' and self.require_internal_source:
            action = self.internal_source_next_action()
            if action is not None:
                self.forced_internal_tool = action
                return
            if not self.has_verified_internal_source:
                self.internal_source_exhausted = True
            self.forced_internal_tool = None
        if self.stage == 'exploration' and self.forced_internal_tool is not None:
            return
        if self.stage == 'exploration' and self.require_external_source and self.forced_external_action is None:
            # Start explicit public-source work before internal reading fills
            # the model context. Search leads are followed by one verified HTML read.
            action = self.external_source_next_action()
            if action in {'search', 'read'}:
                self.forced_external_action = action
                return
        if self.stage == 'exploration' and self.forced_external_action is not None:
            return
        if self.stage == 'exploration' and self.stop_before_next_request is not None:
            reason = self.stop_before_next_request
            # A planned Editing Run reserves one bounded search/read action
            # before freezing research. Otherwise synthesis hides web_read and
            # the section writer can repeat an impossible request to the limit.
            if self.request_count >= self.max_exploration_requests:
                action = self.external_source_next_action()
                if action in {'search', 'read'} and self.forced_external_action is None:
                    self.forced_external_action = action
                    return
            self.stop_before_next_request = None
            self.synthesize(reason)

    def _close_required_sources_at_budget_boundary(self):
        """让受限 Run 如实报告缺失来源，而不是用最后一轮重试已不可执行的工具。"""
        if self.require_internal_source and not self.has_verified_internal_source:
            self.internal_source_exhausted = True
        if self.require_external_source and not self.has_verified_external_source:
            self.public_read_exhausted = True

    def validate_output(self, answer: ResearchAnswer):
        # Core's structured final result is also an approved assessment seam. Validate on a
        # copy so a rejected result cannot leave partially accepted state behind.
        if answer.assessments:
            from dataclasses import replace
            staged = replace(self, assessments=dict(self.assessments), events=list(self.events))
            for assessment in answer.assessments:
                staged.assess(assessment, final=True)
            if staged.stage == 'exploration':
                staged.synthesize('sufficient_evidence' if staged.complete() else 'scope_exhausted')
            validated = staged.validate_output(answer.model_copy(update={'assessments': ()}))
            self.assessments, self.stage, self.stop_reason, self.events = (
                staged.assessments, staged.stage, staged.stop_reason, staged.events)
            self.events.append({'stage': 'synthesis', 'action': 'stopped', 'stop_reason': self.stop_reason,
                                'outcome': 'complete' if self.complete() else 'partial'})
            return validated
        if self.stage != 'synthesis':
            raise ValueError('Call assess_research_dimension for the evidence and finish_research before answering.')
        external_action = self.external_source_next_action()
        if external_action is not None:
            raise ValueError('The user explicitly requested a public source; perform the missing '
                             + ('Web Search' if external_action == 'search' else 'Web Read')
                             + ' before completing the answer.')
        internal_action = self.internal_source_next_action()
        if internal_action is not None:
            label = '内部知识搜索' if internal_action != 'read_page' else '阅读内部页面'
            raise ValueError('用户明确要求内部资料，请先执行' + label + '再完成任务。')
        expected = 'complete' if self.complete() else 'partial'
        if answer.outcome != expected:
            raise ValueError('Final outcome disagrees with actual dimension assessments.')
        assessed_gaps = {a.gap for a in self.assessments.values() if a.gap}
        assessed_gaps.update('未充分覆盖：' + d.objective for d in self.plan.dimensions
                             if d.required and d.id not in self.assessments)
        if self.require_external_source and not self.has_verified_external_source:
            assessed_gaps.add('用户要求的公开网页来源未能读取并验证。')
        if self.require_internal_source and not self.has_verified_internal_source:
            assessed_gaps.add('用户要求的 Folio 内部资料未能读取并验证。')
        gaps = tuple(dict.fromkeys((*answer.gaps, *sorted(assessed_gaps))))
        conflicts = tuple(dict.fromkeys((*answer.conflicts, *(a.consistency for a in self.assessments.values()
                                       if a.status == 'conflicted'))))
        cited = {s for citation in answer.citations for s in citation.source_ids}
        required = {s for a in self.assessments.values() if a.status in {'covered', 'conflicted'}
                    for s in (a.conflict_sources if a.status == 'conflicted' else a.source_ids)}
        if not required <= cited:
            raise ValueError('Supported or conflicting assessments require their actual Citations.')
        for source in cited:
            entry = self.ledger.entry(source)
            if entry.source_class == 'formal':
                self.ledger.evidence_candidate(source, retention_basis='cited')
            elif entry.source_class != 'external' or not entry.retainable or not entry.evidence_eligible:
                raise ValueError('Final Citations must reference verified formal or read external sources.')
        suffix = ''
        if gaps:
            suffix += '\n\n证据缺口：\n' + '\n'.join('- ' + gap for gap in gaps)
        if conflicts:
            suffix += '\n\n资料冲突（模型评估）：\n' + '\n'.join('- ' + item for item in conflicts)
        limitations = tuple(dict.fromkeys(item for a in self.assessments.values() for item in a.limitations))
        if limitations:
            suffix += '\n\n适用限制（不属于本题未解目标）：\n' + '\n'.join('- ' + item for item in limitations)
        reasons = {'sufficient_evidence': '证据覆盖所需目标', 'no_new_sources': '未发现有效新资料',
                   'scope_exhausted': '当前授权资料范围已查阅', 'exploration_budget': '已保留最终综合预算'}
        suffix += '\n\n研究状态：' + ('完成' if expected == 'complete' else '部分完成')
        suffix += '；' + reasons.get(self.stop_reason, '研究已停止') + '。'
        return answer.model_copy(update={'text': answer.text + suffix, 'gaps': gaps, 'conflicts': conflicts})

    def _exploration_buffer(self, budget):
        # 硬预留已覆盖一次最大输出。软缓冲只为后续输入增长留空间，
        # 不能让大输出配置把剩余输入窗口全部吃掉。
        reserve = budget.reserve_output_tokens + budget.safety_margin_tokens
        return self.planned_context_reserve_tokens or min(reserve, (budget.max_total_tokens - reserve) // 2)

    def soft_context_target(self, count, budget):
        if self.soft_compaction_attempts >= 4:
            return None
        reserve = budget.reserve_output_tokens + budget.safety_margin_tokens
        future = self._exploration_buffer(budget) if self.stage == 'exploration' else 0
        target = max(1, budget.max_total_tokens - reserve - max(future, self.settled_tokens))
        if count < target:
            return None
        # 新发现可能在先前整理后进入上下文；有限次数覆盖后续请求而不改变 Run 硬上限。
        self.soft_compaction_attempted = True
        self.soft_compaction_attempts += 1
        return target

    def before_model_request(self, complete_input_tokens, budget, *, messages=None, model_settings=None,
                             request_parameters=None, counter=None):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.request_count >= self.max_model_requests:
            raise RequestBudgetExceeded('Research Runtime hard resource limit reached.')
        # Reserve a further complete input envelope, output allowance and protocol margin.
        # The existing BudgetedModel still checks every actual outgoing request and calibrates usage.
        reserve = budget.reserve_output_tokens + budget.safety_margin_tokens
        token_stop = complete_input_tokens + reserve + self._exploration_buffer(budget) >= budget.max_total_tokens
        exploration_limit = self.exploration_request_limit
        if self.stage == 'exploration' and exploration_limit > 0 and (self.request_count + 1 >= exploration_limit
                or remaining <= self.synthesis_seconds or token_stop):
            # The budget guard runs after Pydantic AI has prepared this request's
            # tool definitions. Defer the state change until the next toolset
            # prepare hook so a stale-search response cannot consume synthesis.
            self.stop_before_next_request = 'exploration_budget'
        self.request_count += 1
        if counter is not None:
            self._request_context = (counter, model_settings, request_parameters, budget)
            self._pending_returns.clear()

    async def check_tool_result(self, ctx, value):
        """Measure complete accumulated tool returns with the same trusted request serializer.

        Unpredictable external results are never silently truncated to preserve a soft stop.
        If the actual complete synthesis request cannot fit, retain Runtime hard failure semantics.
        """
        if self._request_context is None:
            raise RequestBudgetExceeded('Research request budget has not been prepared.')
        from pydantic_ai.messages import ModelRequest, ToolReturnPart
        counter, settings, parameters, budget = self._request_context
        part = ToolReturnPart(ctx.tool_name, value, tool_call_id=ctx.tool_call_id)
        self._pending_returns[ctx.tool_call_id] = part

        async def complete_input_tokens():
            messages = [*ctx.messages, ModelRequest(parts=list(self._pending_returns.values()))]
            from .request_budget import fit_tool_result_history, protected_tool_names_for_mode
            measure_counter = counter
            if hasattr(counter, 'count_partial'):
                class PartialCounter:
                    count = staticmethod(counter.count_partial)
                measure_counter = PartialCounter()
            mode_id = getattr(getattr(ctx, 'deps', None), 'mode_id', 'research')
            _, measured = await fit_tool_result_history(
                messages, measure_counter, settings, parameters, budget,
                protected_tool_names=protected_tool_names_for_mode(mode_id))
            return measured

        try:
            count = await complete_input_tokens()
        except RequestBudgetExceeded:
            # 当前工具结果本身可能超出硬上限；尝试安全地丢弃该结果并保留已交付证据。
            # 后续仍重新计算完整请求，若已有上下文也无法容纳则继续硬失败。
            if self.stage != 'exploration':
                raise
            count = budget.max_total_tokens
        if type(count) is not int or count < 0:
            raise RequestBudgetExceeded('Complete tool context could not be measured safely.')
        hard_total = count + budget.reserve_output_tokens + budget.safety_margin_tokens
        # 在耗尽综合回答（或文档章节）的预留前停止探索；未交付来源由工具层撤销引用资格。
        future = max(self._exploration_buffer(budget), self.settled_tokens)
        # 大输出配置下软缓冲可能比最后一次正文还大。已有真实扣账时优先保留
        # 仍能随最后一次请求发出的正文，不挪用章节写作预留或硬额度。
        final_read_fits = (self.settled_tokens > 0 and not self.planned_context_reserve_tokens
                           and ctx.tool_name in {'read_page', 'web_read'}
                           and self.settled_tokens + hard_total <= budget.max_total_tokens)
        if self.stage == 'exploration' and hard_total + future >= budget.max_total_tokens and not final_read_fits:
            # 搜索结果先退化为可重新读取的身份索引，而不是直接丢弃整个发现过程。
            rows = value.get('candidates') if isinstance(value, dict) else None
            if (ctx.tool_name in {'search_keywords', 'search_semantic'} and isinstance(rows, list)
                    and rows and all(isinstance(row, dict) for row in rows)):
                keys = ('page_id', 'revision_id', 'source_id', 'title')
                sources = [{key: row[key] for key in keys if key in row} for row in rows]
                if all('page_id' in row for row in sources):
                    index = {'status': 'discovery_index', 'sources': sources,
                             'message': 'Search snippets omitted; read authorized Pages before citing.'}
                    self._pending_returns[ctx.tool_call_id] = ToolReturnPart(
                        ctx.tool_name, index, tool_call_id=ctx.tool_call_id)
                    try:
                        index_count = await complete_input_tokens()
                    except RequestBudgetExceeded:
                        index_count = budget.max_total_tokens
                    if (type(index_count) is int and index_count >= 0
                            and index_count + budget.reserve_output_tokens
                            + budget.safety_margin_tokens + future < budget.max_total_tokens):
                        return index
            self.synthesize('exploration_budget')
            compact = {
                'status': 'research_stopped',
                'message': ('Research stopped to preserve the remaining synthesis budget. '
                            'Synthesize from evidence already returned; report any uncovered objectives.'),
            }
            self._pending_returns[ctx.tool_call_id] = ToolReturnPart(
                ctx.tool_name, compact, tool_call_id=ctx.tool_call_id,
            )
            compact_count = await complete_input_tokens()
            compact_total = compact_count + budget.reserve_output_tokens + budget.safety_margin_tokens
            if (type(compact_count) is not int or compact_count < 0
                    or compact_total + self.settled_tokens > budget.max_total_tokens):
                raise RequestBudgetExceeded('Compact research stop cannot fit the hard request budget.')
            return compact
        if hard_total > budget.max_total_tokens:
            raise RequestBudgetExceeded('Actual complete tool context cannot fit the synthesis reserve.')
        # 能容纳最后一轮时仍交付这一条证据，不等同于还有两轮探索/综合的空间。
        if self.stage == 'exploration' and (
                self.settled_tokens + hard_total + count >= budget.max_total_tokens
                or hard_total + future >= budget.max_total_tokens):
            self.final_request_due = True
        if time.monotonic() >= self.deadline:
            raise RequestBudgetExceeded('Research Runtime deadline reached during a tool operation.')
        return value

    def instructions(self):
        return ('You are Folio Research, using only the frozen authorized Folio Knowledge Base '
                'and public web tools when enabled for this Run. '
                'Follow this research plan: ' + self.plan.model_dump_json() + '\n'
                'Historical tool operations belong to earlier Runs; they do not count as operations in '
                'this Run. Only current returned source IDs and this Run state establish actual progress. '
                'For each required dimension search/read exact sources, assess relevance, quality and consistency '
                'via assess_research_dimension. Use actual returned source_id values. A search hit count is not '
                'sufficient evidence. Pursue real gaps, identify source conflicts without unsupported arbitration. '
                'You may discover a relevant subdimension of an existing objective within the original goal. '
                'Do not run broad or repeated searches when the exact sources already answer the objective. '
                'Judge sufficiency against the requested question, not every imaginable implementation detail. '
                'Do not require production benchmarks, external authority or extra mechanisms unless requested. '
                'A source statement may support a documented-fact answer without proving its real-world truth. '
                'Assess each dimension promptly after reading. Call finish_research when sufficient, '
                'no new evidence, or scope is exhausted. Then produce the final brief with explicit gaps, '
                'conflicts and inline citations using the source aliases returned in this Run. '
                'Keep the brief concise (normally under 800 Chinese characters). Simple questions receive a '
                'short answer. Present a claim as a source fact only when the cited passage directly supports it; '
                'label inference and omit unsupported operational advice or causal connections. '
                'Use only the server-registered capabilities. Do not write Knowledge or generate Proposals. '
                'Stop exploration during synthesis.')
