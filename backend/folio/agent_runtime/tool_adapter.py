"""Pydantic AI tool adapter for Folio's authorized Run gateway."""

import asyncio
from dataclasses import dataclass, field
from hashlib import sha256
from functools import wraps
import json
import re
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.toolsets import FunctionToolset

from ..context_domain import SearchPolicy
from ..curator_domain import CuratorComparisonPage, CuratorRecommendation, CuratorSourceRef
from ..curation_domain import CurationActionCandidate, CurationActionRequest, CurationPlanCandidate
from ..curator_inspection import CuratorInspectionService
from ..evidence_domain import EvidenceCandidate, EvidenceSpan
from ..editing_draft_domain import (
    DraftDocumentCitation, DraftDocumentCitationInput, DraftDocumentCitationSource, DraftExternalQuote,
    EditingDraftSource, EditingPageDraftCandidate,
)
from ..proposal_domain import ProposalCandidate, ProposalSource
from ..run_tool_gateway import InvalidCurationDestination, RunToolGateway
from ..run_service import RunResourceLimitExceeded
from ..retrieval_embedding import EmbeddingUnavailable
from ..session_domain import FrozenEditableTarget, FrozenSource
from .editing_operations import (EditOperation, EditOperationRejected, EditScope, TextAnchor, TextAnchorSegment, apply_edit_operations,
                                 validate_generated_document)
from .editing_build import EditingBuildState
from .contracts import ActorIdentity
from .source_ledger import SourceLedger
from .tool_registry import ToolRegistry
from .document_markdown import (
    GeneratedMarkdownRejected,
    citation_marker_labels,
    convert_markdown_to_blocks,
)
from .diagnostics import emit_execution_diagnostic
from .web_research import model_visible_web_body


@dataclass
class ToolDependencies:
    actor: ActorIdentity
    context_id: UUID
    session_id: UUID
    run_id: UUID
    fence: int
    gateway: RunToolGateway
    ledger: SourceLedger
    evidence_candidates: list[EvidenceCandidate] = field(default_factory=list)
    proposal_candidates: list[ProposalCandidate] = field(default_factory=list)
    capability_ids: tuple[str, ...] = ()
    new_page_draft_candidate: EditingPageDraftCandidate | None = None
    candidate_tool_ids: tuple[str, ...] = ()
    research: object | None = None
    required_proposal_source_ids: tuple[UUID, ...] = ()
    web_enabled: bool = False
    web_searcher: object | None = None
    web_reader: object | None = None
    web_candidates: dict[UUID, object] = field(default_factory=dict)
    web_sources: dict[UUID, object] = field(default_factory=dict)
    editable_target: FrozenEditableTarget | None = None
    edit_scope: EditScope | None = None
    mode_id: str = "research"
    validate_research_answer: bool = False
    retain_research_answer: bool = True
    allow_research_strategy: bool = True
    editing_build: EditingBuildState | None = None
    curator_recommendations: list[CuratorRecommendation] = field(default_factory=list)
    frozen_sources: tuple[FrozenSource, ...] = ()
    curation_plan_candidate: CurationPlanCandidate | None = None
    curator_move_only: bool = False
    curator_coverage: object | None = None
    # 预算属于 Run 的冻结执行约束，工具调用在领域副作用前由服务端扣账。
    max_model_requests: int = 56
    max_tool_calls: int = 80
    max_input_tokens: int = 65536
    resource_accounting_enabled: bool = False

    def __post_init__(self):
        if self.mode_id == 'curator' and self.curator_coverage is None:
            from .curator_coverage import CuratorRunCoverage
            self.curator_coverage = CuratorRunCoverage(self.ledger)


async def budgeted_run_tool(ctx, function, *args, **kwargs):
    """在工具执行前持久化扣减 Run 预算，确保上限错误不会发生在领域副作用之后。"""
    deps = ctx.deps
    # 纯工具协议单测可能使用 Gateway stub；正式 CoreRun 只对真实 Gateway 开启该门禁。
    if not getattr(deps, "resource_accounting_enabled", False):
        return await function(ctx, *args, **kwargs)
    try:
        await asyncio.to_thread(
            deps.gateway.runs.consume_usage,
            deps.actor, deps.context_id, deps.session_id, deps.run_id,
            fence=deps.fence, tool_calls=1,
            max_model_requests=deps.max_model_requests,
            max_tool_calls=deps.max_tool_calls,
            max_input_tokens=deps.max_input_tokens,
        )
    except RunResourceLimitExceeded as error:
        # 数据库、授权与 fence 故障不属于预算拒绝，仍按原错误安全失败。
        from .request_budget import RequestBudgetExceeded
        raise RequestBudgetExceeded(str(error)) from None
    return await function(ctx, *args, **kwargs)


def _budget_tool(function):
    @wraps(function)
    async def wrapped(ctx, *args, **kwargs):
        return await budgeted_run_tool(ctx, function, *args, **kwargs)
    return wrapped


class PlannedSectionCitationInput(BaseModel):
    """Section-local citation label; Folio assigns the durable UUID itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: str = Field(
        min_length=1, max_length=80,
        description="Temporary label equal to the inline folioCitation documentCitationId.",
    )
    source_ids: tuple[UUID, ...] = Field(
        default=(), max_length=32,
        description="IDs returned by read_page or web_read that directly support this citation; never use browse/search IDs.",
    )
    source_id: UUID | None = None
    external_quotes: tuple[DraftExternalQuote, ...] = Field(default=(), max_length=32)
    # Display hints from a provider are ignored; verified ledger metadata is authoritative.
    title: str | None = Field(default=None, max_length=140, exclude=True)
    url: str | None = Field(default=None, max_length=2048, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def normalize_single_source(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        if "anchor_key" in normalized:
            # Providers sometimes echo the compatibility label beside the canonical
            # field. Labels are only temporary anchors; the server still replaces
            # them with a Run-scoped UUID after verifying the inline BlockNote nodes.
            anchor_key = normalized.pop("anchor_key")
            if "citation_id" not in normalized:
                normalized["citation_id"] = anchor_key
            elif normalized["citation_id"] != anchor_key:
                raise ValueError("citation_id and anchor_key must identify the same local anchor.")
        single = normalized.pop("source_id", None)
        if single is not None:
            # DeepSeek occasionally emits both the legacy scalar and canonical
            # array fields. 合并而不是消耗一次 Core 重试；后续仍会逐个校验
            # Run SourceLedger 身份，未知来源不会因此获得授权。
            existing = normalized.get("source_ids") or ()
            if not isinstance(existing, (list, tuple)):
                existing = (existing,)
            normalized["source_ids"] = tuple(dict.fromkeys((*existing, single)))
        return normalized

    @model_validator(mode="after")
    def require_sources(self):
        if not self.source_ids:
            raise ValueError("A Citation must reference at least one verified source.")
        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("A Citation cannot repeat a source.")
        return self


class GeneratedExternalQuote(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_id: UUID | str
    quote: str = Field(min_length=1, max_length=1200)


class GeneratedCitationManifestEntry(BaseModel):
    """Model-facing citation manifest; durable Citation identity is server-owned."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    marker: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    source_ids: tuple[UUID | str, ...] = Field(min_length=1, max_length=32)
    external_quotes: tuple[GeneratedExternalQuote, ...] = Field(default=(), max_length=32)


def _bounded(value, limit=100_000):
    if len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")) > limit:
        raise ValueError("Tool result exceeds the permitted size.")
    return value


def _safe_validation_summary(error: ValidationError) -> str:
    """Format only schema locations/messages; Pydantic's default string includes full input values."""
    issues = error.errors(include_input=False, include_context=False, include_url=False)
    return "; ".join(
        f"{'.'.join(str(part) for part in issue.get('loc', ())) or 'document'}: {issue['msg']}"
        for issue in issues
    )


def _safe_draft_validation_code(error: ValidationError) -> str:
    """Return a fixed diagnostic for known candidate invariants, without input values."""
    known_messages = {
        "A Citation cannot repeat a source.": "duplicate_citation_source",
        "Document citation references a Page outside the draft source set.": "citation_page_source_mismatch",
        "Document citation references a Web source outside the draft source set.": "citation_web_source_mismatch",
        "New Page drafts may retain only externally cited sources.": "external_source_without_citation",
        "Each folioCitation.props.documentCitationId must match a verified document_citations.citation_id.":
            "citation_anchor_missing_mapping",
        "Each document_citations.citation_id must exactly match one visible folioCitation.props.documentCitationId; remove unmatched mappings or anchors.":
            "citation_anchor_mapping_mismatch",
        "External document citations require verified attribution and a quote.": "external_citation_metadata_missing",
    }
    for issue in error.errors(include_input=False, include_context=True, include_url=False):
        nested = (issue.get("ctx") or {}).get("error")
        if nested is not None and str(nested) in known_messages:
            return known_messages[str(nested)]
    issues = error.errors(include_input=False, include_context=False, include_url=False)
    if issues:
        issue = issues[0]
        path = ".".join(str(item) for item in issue.get("loc", ()) if isinstance(item, (str, int)))
        return f"{path or 'document'}:{issue.get('type', 'invalid')}"
    return "unknown_validation"


def _reserve_source_ids(value, count: int, limit=100_000):
    # Check before mutating the ledger: rejected tool results never become sources.
    encoded = json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
    if len(encoded) + count * 100 > limit:
        raise ValueError("Tool result exceeds the permitted size.")


async def browse_knowledge_tree(ctx: RunContext[ToolDependencies]) -> list[dict]:
    """List scoped Pages and, for Curator, eligible destination Folders."""
    deps = ctx.deps
    rows = await asyncio.to_thread(deps.gateway.browse, deps.actor, deps.context_id,
                                   deps.session_id, deps.run_id, fence=deps.fence)
    _reserve_source_ids(rows, len(rows))
    results = []
    for row in rows:
        source = deps.ledger.register_formal(origin="tool", page_id=row["page_id"],
                                             revision_id=row["revision_id"], granularity="page",
                                             evidence_eligible=False)
        results.append({"page_id": str(row["page_id"]), "title": row["title"],
                        "path": row["path"], "source_id": str(source)})
    if deps.mode_id == "curator":
        folders = await asyncio.to_thread(
            deps.gateway.browse_curator_folders, deps.actor, deps.context_id,
            deps.session_id, deps.run_id, fence=deps.fence,
        )
        # 目录只提供名称和身份，不作为正文证据；限制单次工具返回量。
        for folder in folders[:80]:
            results.append({"kind": "folder", "folder_id": str(folder["folder_id"]),
                            "title": folder["title"], "path": folder["path"]})
        if len(folders) > 80:
            results.append({"kind": "folder_limit", "omitted_count": len(folders) - 80})
    return _bounded(results)


async def inspect_knowledge(ctx: RunContext[ToolDependencies]) -> dict:
    """Run bounded deterministic checks without returning Page bodies to the model."""
    deps = ctx.deps
    report = await asyncio.to_thread(
        deps.gateway.inspect_knowledge, deps.actor, deps.context_id, deps.session_id,
        deps.run_id, fence=deps.fence,
    )
    if deps.curator_coverage is not None:
        deps.curator_coverage.prepare_inspection(getattr(ctx, 'tool_call_id', None), report.inspected_sources)
    payload = report.model_dump(mode="json", exclude={"scoped_page_ids"})
    for finding in payload["findings"]:
        for source in finding["sources"]:
            source_id = deps.ledger.register_formal(
                # Reports cross the tool boundary as JSON, so restore the UUID
                # value objects before placing their identities in the trusted ledger.
                origin="tool", page_id=UUID(source["page_id"]), revision_id=UUID(source["revision_id"]),
                granularity="page", evidence_eligible=False, metadata_only=True,
            )
            source["source_id"] = str(source_id)
    payload["scope_page_count"] = report.coverage.scope_page_count
    return _bounded(payload)


async def compare_pages(ctx: RunContext[ToolDependencies],
                        page_ids: Annotated[tuple[UUID, ...], Field(min_length=2, max_length=5)]) -> dict:
    """Compare a few pages by their current exact Run revisions, never by model-supplied excerpts."""
    deps = ctx.deps
    pages = await asyncio.to_thread(
        deps.gateway.compare_pages, deps.actor, deps.context_id, deps.session_id,
        deps.run_id, fence=deps.fence, page_ids=page_ids,
    )
    raw = [page.model_dump(mode="json", exclude={"source_id", "spans"}) for page in pages]
    _reserve_source_ids(raw, len(raw))
    results = []
    for page in pages:
        source_id = deps.ledger.register_formal(
            origin="tool", page_id=page.page_id, revision_id=page.revision_id,
            granularity="fragment" if page.spans else "page", spans=page.spans,
            evidence_eligible=bool(page.spans), metadata_only=not bool(page.spans),
        )
        results.append(page.model_copy(update={"source_id": source_id}).model_dump(mode="json", exclude={"spans"}))
    return _bounded({"pages": results})


async def recommend_organization(
    ctx: RunContext[ToolDependencies],
    kind: Annotated[Literal[
        "topic_cluster", "similar_pages", "suggested_tag", "suggested_folder",
        "suggested_link", "coverage_gap", "conflicting_content",
    ], Field(description="建议类型")],
    summary: Annotated[str, Field(min_length=1, max_length=500,
                                  description="简洁说明建议及其依据；明确表达不确定性")],
    source_ids: Annotated[tuple[UUID | str, ...], Field(min_length=1, max_length=8,
                                                  description="来自读取或检索结果的 Folio 来源 ID")],
    suggested_value: Annotated[str | None, Field(default=None, max_length=160,
                                                 description="建议的标签名或目标目录说明") ] = None,
    target_folder_id: UUID | None = None,
) -> dict:
    """Stage an evidence-backed, Run-local recommendation; this function never mutates Knowledge."""
    deps = ctx.deps
    if "recommend_organization" not in deps.capability_ids or deps.mode_id != "curator":
        raise PermissionError("Curator recommendations are not enabled for this Run.")
    sources = []
    for source_ref in dict.fromkeys(source_ids):
        try:
            source_id = deps.ledger.resolve_reference(source_ref)
        except ValueError:
            emit_execution_diagnostic({"kind": "curator_validation", "event": "recommendation_rejected",
                                       "reason": "unknown_source"})
            raise ModelRetry("来源不属于本次运行，请使用读取正文返回的 source_id。") from None
        entry = deps.ledger.entry(source_id)
        if (entry.source_class != "formal" or not entry.retainable or not entry.evidence_eligible or entry.metadata_only
                or entry.page_id is None or entry.revision_id is None):
            emit_execution_diagnostic({"kind": "curator_validation", "event": "recommendation_rejected",
                                       "reason": "source_ineligible"})
            raise ModelRetry("建议只能依据本次运行实际读取或检索到的有效页面内容。")
        sources.append(CuratorSourceRef(
            page_id=entry.page_id, revision_id=entry.revision_id,
            revision_number=deps.gateway.revision_number_for_source(
                deps.actor, deps.context_id, deps.session_id, deps.run_id,
                fence=deps.fence, page_id=entry.page_id, revision_id=entry.revision_id,
            ),
            spans=entry.spans,
        ))
    # 同一页面不同节选要保留全部实际选择的定位，不能以页面去重时丢失前一段。
    grouped = {}
    for source in sources:
        key = (source.page_id, source.revision_id)
        previous = grouped.get(key)
        if previous is None:
            grouped[key] = source
        elif not previous.spans or not source.spans:
            # 已明确读取并选择全文时，整页来源覆盖其余已选片段。
            grouped[key] = previous if not previous.spans else source
        else:
            spans = tuple(dict.fromkeys((*previous.spans, *source.spans)))
            if len(spans) > 32:
                raise ModelRetry('同一页面的选定片段过多，请缩小整理建议范围。')
            grouped[key] = previous.model_copy(update={'spans': spans})
    sources = list(grouped.values())
    for source in sources:
        if source.spans and not any(
            entry.page_id == source.page_id and entry.revision_id == source.revision_id
            and entry.spans == source.spans and entry.evidence_eligible for entry in deps.ledger.entries
        ):
            # 组合身份只包含模型本次明确选择的可信片段，供权威回执保留完整来源。
            deps.ledger.register_formal(origin='tool', page_id=source.page_id, revision_id=source.revision_id,
                                        granularity='fragment', spans=source.spans)
    verified_folder_id = target_folder_id
    folder_label = suggested_value
    if target_folder_id is not None:
        folder = await asyncio.to_thread(
            deps.gateway.verify_folder_target, deps.actor, deps.context_id, deps.session_id,
            deps.run_id, fence=deps.fence, folder_id=target_folder_id,
        )
        verified_folder_id = folder["folder_id"]
        folder_label = " / ".join(folder["path"])
    try:
        candidate = CuratorRecommendation(
            recommendation_id=uuid5(deps.run_id, json.dumps({
                "kind": kind, "summary": summary, "sources": sorted(
                    (str(item.page_id), str(item.revision_id),
                     json.dumps([span.model_dump(mode='json') for span in item.spans], sort_keys=True))
                    for item in sources),
                "suggested_value": folder_label, "target_folder_id": str(verified_folder_id or ""),
            }, ensure_ascii=False, sort_keys=True)),
            kind=kind, summary=summary, suggested_value=folder_label,
            target_folder_id=verified_folder_id, sources=tuple(sources),
        )
    except ValueError as error:
        emit_execution_diagnostic({"kind": "curator_validation", "event": "recommendation_rejected",
                                   "reason": "invalid_recommendation_shape"})
        raise ModelRetry("建议结构不完整：" + str(error)) from None
    existing = next((item for item in deps.curator_recommendations
                     if item.recommendation_id == candidate.recommendation_id), None)
    if existing is None:
        deps.curator_recommendations.append(candidate)
    else:
        candidate = existing
    # 建议仅存在当前 Run；只有显式暂存的方案才可在成功提交后审核。
    return _bounded({"status": "recommendation_staged", "recommendation_scope": "run_only",
                     "curation_plan_status": "staged" if deps.curation_plan_candidate else "not_staged",
                     "recommendation": candidate.model_dump(mode="json")})


def requests_move_only(prompt: str) -> bool:
    """仅收窄明确的单一移动请求。引号内是名称，混合或开放整理仍由模型提案、用户审核。"""
    request = re.sub(r'「[^」]*」|“[^”]*”|"[^"]*"', ' NAME ', prompt)
    if re.search(r'标签|标记|打标|命名|改名|更名|标题|其他|其它|顺便|建议|分类|不要|禁止|不移动|别移|'
                 r'\b(tags?|tagging|labels?|rename|title|suggest|also|other|not|and|then)\b', request, re.I):
        return False
    return bool(re.search(
        r'(?:移入|移动到|移动至|移至|搬到|放入)\s*NAME\s*[。.!！]?\s*$|'
        r'\bmove\b[^.!?\n]{1,160}\b(?:to|into)\b[^.!?\n]{1,160}[.!?]?\s*$', request, re.I))


async def stage_curation_plan(ctx: RunContext[ToolDependencies], summary: str,
                              actions: Annotated[tuple[CurationActionRequest, ...], Field(min_length=1, max_length=20)]) -> dict:
    """Prepare concrete tag, move, or rename actions for user review; this does not write to Knowledge."""
    deps = ctx.deps
    if deps.mode_id != "curator" or "stage_curation_plan" not in deps.capability_ids:
        raise PermissionError("Curator plan staging is not enabled for this Run.")
    if deps.curation_plan_candidate is not None:
        raise ModelRetry("本次运行只能暂存一个整理方案；请把所有待审核操作放入同一次提交。")
    if any(not entry.retainable for entry in deps.ledger.entries):
        raise ModelRetry("本次运行含不可持久化资料，不能为其暂存整理方案。")
    if getattr(deps, "curator_move_only", False) and any(action.action_type != "move_node" for action in actions):
        raise ModelRetry("用户只请求移动。请重新提交仅含 move_node 的方案，不要追加标签或改名。")
    frozen_by_id = {item.page_id: item for item in deps.frozen_sources}

    def source_hint(target_id):
        target = frozen_by_id.get(target_id)
        if target is None:
            return ""
        aliases = deps.ledger.evidence_aliases(page_id=target_id, revision_id=target.revision_id)
        if not aliases:
            return " 请先读取目标页面正文。"
        return " target_id 是节点，source_ids 请核对目标正文的短别名：" + ", ".join(aliases[-4:])

    try:
        resolved_actions = []
        for action in actions:
            resolved = tuple(deps.ledger.resolve_reference(item) for item in action.source_ids)
            if len(set(resolved)) != len(resolved):
                raise ValueError('duplicate source')
            resolved_actions.append(action.model_copy(update={'source_ids': resolved}))
        actions = tuple(resolved_actions)
    except ValueError:
        raise ModelRetry('来源不属于本次运行或重复，请使用实际读取或检索返回的 source_id。'
                         + source_hint(action.target_id)) from None
    # 理由中若带了引用标记，必须来自操作已选证据。方案中保存理由和正式来源，
    # 去除仅在当前 Run 有效的标记，禁止把原始身份展示为可点击引用。
    try:
        labels = citation_marker_labels(summary)
        selected = {source_id for request in actions for source_id in request.source_ids}
        if any(deps.ledger.resolve_reference(label) not in selected for label in labels):
            raise ValueError("summary source is not selected")
    except ValueError:
        raise ModelRetry("方案摘要中的引用必须来自操作已选来源；也可只写理由。") from None
    for label in labels:
        summary = summary.replace(f"[[cite:{label}]]", "")
    summary = summary.strip()
    if not 1 <= len(summary) <= 1000:
        raise ModelRetry("请提供简洁的整理理由。")
    candidates = []
    for request in actions:
        source_refs = []
        for source_id in request.source_ids:
            if not deps.ledger.contains(source_id):
                # 模型提供的未知身份属于可纠正输入，不能绕过后续来源与权限校验。
                raise ModelRetry('来源不属于本次运行，请使用实际读取或检索返回的 source_id。')
            entry = deps.ledger.entry(source_id)
            if (entry.source_class != "formal" or not entry.retainable or not entry.evidence_eligible or entry.metadata_only
                    or entry.page_id is None or entry.revision_id is None):
                raise ModelRetry("整理操作必须由本次运行实际读取或检索的正式页面资料支持。"
                                 + source_hint(request.target_id))
            frozen = frozen_by_id.get(entry.page_id)
            if frozen is None or frozen.revision_id != entry.revision_id:
                raise ModelRetry("整理来源必须属于本次冻结资料范围。")
            source_refs.append(CuratorSourceRef(
                page_id=entry.page_id, revision_id=entry.revision_id, revision_number=frozen.revision_number,
                spans=entry.spans,
            ))
        if request.target_id in frozen_by_id and request.target_id not in {item.page_id for item in source_refs}:
            raise ModelRetry("页面整理目标必须列为本次建议的真实来源之一。" + source_hint(request.target_id))
        try:
            prepared = await asyncio.to_thread(
                deps.gateway.prepare_curation_operation, deps.actor, deps.context_id, deps.session_id,
                deps.run_id, fence=deps.fence, action_type=request.action_type, target_id=request.target_id,
                value=request.value, present=request.present,
            )
        except InvalidCurationDestination:
            raise ModelRetry("目标文件夹不存在、不唯一或与当前位置相同；请使用知识树返回的目标 folder_id，根目录才使用空值。") from None
        descriptor = {
            "action_type": request.action_type, "target_id": str(request.target_id),
            "operation": prepared["operation"], "target_basis": prepared["target_basis"],
            "sources": sorted((str(item.page_id), str(item.revision_id), item.revision_number)
                              for item in source_refs),
        }
        action_id = uuid5(deps.run_id, json.dumps(descriptor, ensure_ascii=False, sort_keys=True))
        candidates.append(CurationActionCandidate(
            action_id=action_id, action_type=request.action_type, target_id=request.target_id,
            operation=prepared["operation"], target_basis=prepared["target_basis"],
            sources=tuple(source_refs),
        ))
    plan = CurationPlanCandidate(
        plan_id=uuid5(deps.run_id, "curator-plan-v1"), summary=summary,
        scope_basis=tuple(CuratorSourceRef(
            page_id=item.page_id, revision_id=item.revision_id, revision_number=item.revision_number,
        ) for item in deps.frozen_sources), actions=tuple(candidates),
    )
    deps.curation_plan_candidate = plan
    return _bounded({"status": "plan_staged_for_owner_review", "plan_id": str(plan.plan_id),
                     "action_count": len(plan.actions)})


async def read_page(ctx: RunContext[ToolDependencies], page_id: UUID, offset: int = 0) -> dict:
    """Read one authorized Page at the exact Revision frozen for this Run."""
    deps = ctx.deps
    page = await asyncio.to_thread(deps.gateway.read_page, deps.actor, deps.context_id,
                                   deps.session_id, deps.run_id, fence=deps.fence, page_id=page_id)
    value = page.model_dump(mode="json")
    if offset != 0 or len(json.dumps(value, ensure_ascii=False).encode("utf-8")) + 100 > 100_000:
        from ..run_tool_gateway import page_text_segment
        # 只把实际交付的原文片段登记为证据，不能把截断内容当成整页已读。
        try:
            excerpt, spans, next_offset = page_text_segment(value["blocks"], offset, limit=8000)
        except ValueError:
            raise ModelRetry("页面位置无效，请使用上次读取返回的 next_offset。") from None
        if not spans:
            raise ModelRetry("页面过大且没有可读取的文本片段，请用关键词搜索相关资料。")
        source = deps.ledger.register_formal(origin="tool", page_id=page.page_id,
                                             revision_id=page.revision_id, granularity="fragment", spans=spans)
        return _bounded({"page_id": str(page.page_id), "revision_id": str(page.revision_id),
                         "revision_number": page.revision_number, "title_snapshot": page.title_snapshot,
                         "excerpt": excerpt, "truncated": offset > 0 or next_offset is not None,
                         "next_offset": next_offset, "source_id": str(source),
                         "message": "仅本次原文片段可作为证据；如需继续读取请使用 next_offset。"})
    _reserve_source_ids(value, 1)
    source = deps.ledger.register_formal(origin="tool", page_id=page.page_id,
                                         revision_id=page.revision_id, granularity="page")
    value["source_id"] = str(source)
    return _bounded(value)


async def _search(ctx: RunContext[ToolDependencies], query: str, method: str) -> dict:
    deps = ctx.deps
    try:
        response = await asyncio.to_thread(deps.gateway.search, deps.actor, deps.context_id,
                                           deps.session_id, deps.run_id, fence=deps.fence,
                                           method=method, query=query)
    except EmbeddingUnavailable:
        if method != 'semantic':
            raise
        # 只将已确认的语义模型不可用降级，权限/版本等异常仍按原契约失败。
        return {"mode": "semantic_unavailable", "complete": False, "candidates": [],
                "message": "语义检索暂不可用；请使用仍获授权的其他工具或说明资料缺口。"}
    # 限制一次返回的来源数量与字节数；被省略的候选不进入账本，也不能成为证据。
    original = response["candidates"]
    response = {**response, "candidates": []}
    omitted = False
    for candidate in original:
        proposed = [*response["candidates"], candidate]
        size = len(json.dumps({**response, "candidates": proposed}, ensure_ascii=False, default=str).encode("utf-8"))
        if size + len(proposed) * 100 + 32 <= 100_000:
            response["candidates"].append(candidate)
        else:
            omitted = True
    if omitted:
        response["truncated"] = True
    _reserve_source_ids(response, len(response["candidates"]))
    prepared = []
    for candidate in response["candidates"]:
        spans = tuple(EvidenceSpan(
            block_id=item["block_id"], block_path=tuple(item["block_path"]),
            text_path=tuple(item["text_path"]), start_cp=item["start_cp"], end_cp=item["end_cp"],
            fragment_hash=sha256(item["text"].encode("utf-8")).hexdigest(),
        ) for item in candidate["sources"])
        identity = EvidenceCandidate(
            page_id=UUID(candidate["page_id"]), revision_id=UUID(candidate["revision_id"]),
            granularity="fragment" if spans else "page", spans=spans, retention_basis="cited",
        )
        prepared.append((candidate, identity))
    for candidate, identity in prepared:
        source = deps.ledger.register_formal(origin="tool", page_id=identity.page_id,
                                             revision_id=identity.revision_id,
                                             granularity=identity.granularity, spans=identity.spans,
                                             evidence_eligible=bool(identity.spans))
        candidate["source_id"] = str(source)
    return _bounded(response)


async def search_keywords(ctx: RunContext[ToolDependencies], query: str) -> dict:
    """Search by literal and keyword relevance within the frozen Run scope."""
    return await _search(ctx, query, "keyword")


async def search_semantic(ctx: RunContext[ToolDependencies], query: str) -> dict:
    """Search by semantic relevance within the frozen Run scope."""
    return await _search(ctx, query, "semantic")


async def create_evidence_candidate(ctx: RunContext[ToolDependencies], source_id: UUID | str,
                                    retention_basis: Literal["retained", "cited"] = "retained") -> dict:
    """Retain an eligible Folio Page source; public web sources use final Citation fields instead."""
    deps = ctx.deps
    if "create_evidence_candidate" not in deps.candidate_tool_ids:
        raise PermissionError("Evidence candidates are not enabled for this Run.")
    try:
        # 只解析本 Run 已登记的短别名或 UUID，后续证据资格校验保持不变。
        source_id = deps.ledger.resolve_reference(source_id)
        entry = deps.ledger.entry(source_id)
    except ValueError:
        if (deps.mode_id == "editing" and
                (deps.proposal_candidates or deps.new_page_draft_candidate is not None)):
            # 同一响应中编辑已暂存，下一轮无证据工具。拒绝无效身份，不再诱导重发。
            return {"status": "invalid_source",
                    "message": "No evidence saved. Do not retry this tool. Give the final review only."}
        raise ModelRetry("Use only a source_id returned by this Run's tools.") from None
    if entry.source_class != "formal":
        raise ModelRetry(
            "create_evidence_candidate accepts only eligible Folio Page sources. "
            "For a public web source, cite its actual source_id in the final structured Citation "
            "and include an exact external quote; do not register it as internal Evidence."
        )
    if not entry.retainable or not entry.evidence_eligible:
        # 搜索命中可能只有 Page 身份、没有可持久化的 Block/片段定位；这是业务拒绝，
        # 应反馈给模型改用精确读取或其他可定位来源。SourceLedger 的 ValueError 仍保留
        # 给未知身份、非法定位等内部不变量，不能用宽泛捕获把它们伪装成可恢复错误。
        raise ModelRetry(
            "This Folio source has no eligible durable locator for Evidence. "
            "Read the full Page or use a locatable source returned by a tool; do not retry this source_id."
        )
    candidate = deps.ledger.evidence_candidate(source_id, retention_basis=retention_basis)
    deps.evidence_candidates.append(candidate)
    return {"status": "candidate_saved_for_review"}


def _require_document_scope(deps: ToolDependencies, scope: str | None = None) -> None:
    # 分章与整篇共用同一份授权，规划器和模型参数均无权扩大范围。
    actual = deps.edit_scope
    target = getattr(deps, "editable_target", None)
    if (deps.mode_id != "editing" or actual not in {"create", "whole"}
            or (scope is not None and actual != scope)
            or (actual == "create" and target is not None)
            or (actual == "whole" and (target is None or target.anchor is not None))):
        raise PermissionError("Document generation outside the frozen edit scope.")


def _append_single_page_candidate(deps: ToolDependencies, candidate: ProposalCandidate) -> None:
    target = deps.editable_target
    if (target is None or candidate.target_page_id != target.page_id
            or candidate.base_revision_id != target.revision_id):
        raise PermissionError("Candidate differs from the frozen target.")
    # One Run owns one writable Page, so several divergent candidates would be
    # ambiguous at review and could race against the same base Revision.
    if deps.proposal_candidates:
        raise ModelRetry("This Run already has a Page candidate. Revise it into one complete candidate before finishing.")
    deps.proposal_candidates.append(candidate)


def _assemble_planned_document(deps: ToolDependencies, blocks, source_ids, document_citations):
    """Planned Editing must pass through the bounded section builder, never raw full text."""
    if deps.editing_build is None:
        return blocks, source_ids, document_citations
    if blocks is not None:
        raise ModelRetry(
            "This Run has a frozen multi-section plan. Add every required planned section "
            "with add_editing_document_section, then omit blocks so Folio assembles the candidate."
        )
    try:
        blocks, section_sources, section_citations = deps.editing_build.assemble()
    except EditOperationRejected as error:
        raise ModelRetry(f"The complete planned document is not ready: {error}") from None
    source_ids = list(dict.fromkeys([*(source_ids or ()), *section_sources]))
    document_citations = [*(document_citations or ()), *section_citations]
    return blocks, source_ids, document_citations


async def create_page_proposal_candidate(ctx: RunContext[ToolDependencies], target_page_id: UUID,
                                         base_revision_id: UUID, blocks: list[dict] | None = None,
                                         source_ids: list[UUID] | None = None, rationale: str | None = None,
                                         document_citations: list[DraftDocumentCitationInput] | None = None) -> dict:
    deps = ctx.deps
    _require_document_scope(deps, "whole")
    if "create_page_proposal_candidate" not in deps.candidate_tool_ids:
        raise PermissionError("Page proposals are not enabled for this Run.")
    target = deps.editable_target
    if target is None or target.page_id != target_page_id or target.revision_id != base_revision_id:
        raise ModelRetry("The Proposal target must match this Run's separately frozen editable Page and Revision.")
    if deps.editing_build is not None:
        if blocks is not None:
            raise ModelRetry("This planned Proposal is assembled from staged sections; omit the full blocks payload.")
        missing = deps.editing_build.missing_required_sections()
        if missing:
            return {"status": "sections_incomplete", "missing_section_ids": list(missing)}
    if getattr(target, 'anchor', None) is None and not any(
        entry.source_class == 'formal' and entry.retainable and entry.evidence_eligible
        and not entry.metadata_only and entry.granularity == 'page'
        and entry.page_id == target.page_id and entry.revision_id == target.revision_id
        and entry.origin in {'focus', 'tool'} for entry in deps.ledger.entries
    ):
        # 服务端提交时读取目标只用于并发校验；模型生成前必须实际看过目标正文。
        raise ModelRetry(f"Please read the frozen target Page {target.page_id} before creating its Proposal; "
                         "reference Pages are not the editable target.")
    blocks, source_ids, document_citations = _assemble_planned_document(
        deps, blocks, source_ids, document_citations,
    )
    if blocks is None:
        raise ModelRetry("Provide a complete BlockNote candidate or finish every planned document section first.")
    verified_citations: list[DraftDocumentCitation] = []
    try:
        citation_refs = tuple(document_citations or ())
        if len({item.citation_id for item in citation_refs}) != len(citation_refs):
            raise ValueError("Document citation IDs must be unique.")
        for citation in citation_refs:
            source_records = []
            for source_id in citation.source_ids:
                entry = deps.ledger.entry(source_id)
                if entry.source_class == "formal" and entry.retainable and entry.evidence_eligible:
                    source_records.append(DraftDocumentCitationSource(
                        source_id=source_id, source_kind="internal", page_id=entry.page_id,
                        revision_id=entry.revision_id, granularity=entry.granularity, spans=entry.spans,
                    ))
                elif entry.source_class == "external" and entry.retainable:
                    quote = next((item.quote for item in citation.external_quotes if item.source_id == source_id), None)
                    page = deps.web_sources.get(source_id)
                    if (quote is None or page is None or quote not in page.text
                            or not entry.final_url or not entry.title or not entry.provider):
                        raise ValueError("A public Citation requires an exact quote from a verified Web Read source.")
                    source_records.append(DraftDocumentCitationSource(
                        source_id=source_id, source_kind="external", provider=entry.provider,
                        source_url=entry.final_url, title=entry.title, excerpt=quote,
                    ))
                else:
                    raise ValueError("Only durable, verified sources can back a document Citation.")
            external_ids = {source.source_id for source in source_records if source.source_kind == "external"}
            quote_ids = {item.source_id for item in citation.external_quotes}
            if external_ids != quote_ids:
                raise ValueError("Every external Citation requires exactly one verified quote.")
            verified_citations.append(DraftDocumentCitation(
                citation_id=citation.citation_id, sources=tuple(source_records),
            ))
    except (ValueError, TypeError) as error:
        raise ModelRetry(f"The Proposal Citations are invalid: {error}") from None

    cited_internal_ids = [source.source_id for citation in verified_citations
                          for source in citation.sources if source.source_kind == "internal"]
    # 模型允许省略可选 source_ids；空列表才是可迭代值，不能把 None 展开。
    source_ids = list(dict.fromkeys([*(source_ids or ()), *deps.required_proposal_source_ids,
                                     *cited_internal_ids]))
    target = await asyncio.to_thread(
        deps.gateway.read_page, deps.actor, deps.context_id, deps.session_id, deps.run_id,
        fence=deps.fence, page_id=target_page_id,
    )
    if target.revision_id != base_revision_id:
        raise ModelRetry("The editable Page changed after this Run was frozen; request a new Editing Run.")
    target_source = deps.ledger.register_formal(
        origin="tool", page_id=target.page_id, revision_id=target.revision_id,
        granularity="page", evidence_eligible=False,
    )
    # A Proposal always depends on its frozen editable base Page. Register that
    # server-verified source before validating provenance so the model does not
    # need to echo an opaque ID just to justify the required target dependency.
    if target_source not in source_ids:
        source_ids.append(target_source)
    deps.ledger.require_retainable_derivation(tuple(source_ids))
    entries = [deps.ledger.entry(source_id) for source_id in source_ids]
    if any(entry.source_class != "formal" or not entry.retainable or entry.page_id is None
           or entry.revision_id is None for entry in entries):
        raise ValueError("Proposal dependencies must be authorized formal sources.")
    # 模型可见的目录元数据也可能影响候选内容；服务端绑定全部正式来源，
    # 不把这些依赖伪装成 Citation。提交时仍会再次核验授权和完整性。
    visible = [entry for entry in deps.ledger.entries if entry.source_class == 'formal']
    deps.ledger.require_retainable_derivation(tuple(entry.source_id for entry in visible))
    required = tuple(ProposalSource(page_id=page_id, revision_id=revision_id)
                     for page_id, revision_id in dict.fromkeys(
                         (entry.page_id, entry.revision_id) for entry in visible))
    try:
        normalized_blocks = validate_generated_document(blocks)
    except EditOperationRejected as error:
        raise ModelRetry(f"The Proposal document is not valid Folio BlockNote content: {error}") from None
    try:
        candidate = ProposalCandidate(
            target_page_id=target_page_id, base_revision_id=base_revision_id,
            blocks=tuple(normalized_blocks), rationale=rationale, retention_class="source_bound",
            required_sources=required, document_citations=tuple(verified_citations),
        )
    except ValidationError as error:
        raise ModelRetry("The Proposal document or Citation mapping is invalid: "
                         + _safe_validation_summary(error)) from None
    except ValueError as error:
        raise ModelRetry(f"The Proposal document or Citation mapping is invalid: {error}") from None
    _append_single_page_candidate(deps, candidate)
    if deps.editing_build is not None:
        deps.editing_build.candidate_staged = True
    return {"status": "proposal_saved_for_review"}


async def create_page_draft_candidate(
    ctx: RunContext[ToolDependencies],
    title: str | None = None,
    blocks: list[dict] | None = None,
    source_ids: list[UUID] | None = None,
    document_citations: list[DraftDocumentCitationInput] | None = None,
) -> dict:
    """Stage a complete new Page; the Knowledge tree changes only after user confirmation."""
    deps = ctx.deps
    _require_document_scope(deps, "create")
    if "create_page_draft_candidate" not in deps.candidate_tool_ids:
        raise PermissionError("New Page drafts are not enabled for this Run.")
    if deps.editable_target is not None:
        raise ModelRetry("This Run edits an existing Page; create one complete Page Proposal instead.")
    if deps.new_page_draft_candidate is not None:
        raise ModelRetry("This Run already has a new Page draft; revise that complete draft before finishing.")
    if deps.editing_build is not None:
        title = title or deps.editing_build.title
        if blocks is not None:
            raise ModelRetry("This planned draft is assembled from staged sections; omit the full blocks payload.")
        missing = deps.editing_build.missing_required_sections()
        if missing:
            return {"status": "sections_incomplete", "missing_section_ids": list(missing)}
    if not isinstance(title, str) or not title.strip():
        raise ModelRetry("Provide a title for the new Page draft.")
    blocks, source_ids, document_citations = _assemble_planned_document(
        deps, blocks, source_ids, document_citations,
    )
    if blocks is None:
        raise ModelRetry("Provide a complete BlockNote document or finish every planned section first.")
    entries = deps.ledger.entries
    if any(not entry.retainable and entry.source_class != "external_lead" for entry in entries):
        raise ModelRetry("This Run used material that cannot be retained; do not create a Page from it.")
    requested = tuple(dict.fromkeys(source_ids or ()))
    requested_entries = [deps.ledger.entry(source_id) for source_id in requested]
    if any(entry.source_class not in {"formal", "external"} for entry in requested_entries):
        raise ModelRetry("Only retained Folio Pages and verified, cited Web Read sources may support a Page draft.")
    # 新 Page 的内容来源清单覆盖实际进入模型正文上下文的正式资料；纯目录浏览
    # 只提供标题和路径，evidence_eligible=False，不应强迫用户把它伪装成文档引用。
    formal_sources = tuple(sorted({
        EditingDraftSource(page_id=entry.page_id, revision_id=entry.revision_id)
        for entry in deps.ledger.entries if entry.source_class == "formal" and entry.evidence_eligible
        and entry.retainable and entry.page_id is not None and entry.revision_id is not None
    }, key=lambda item: (str(item.page_id), str(item.revision_id))))
    try:
        normalized = validate_generated_document(blocks)
        citation_refs = tuple(document_citations or ())
        if len({item.citation_id for item in citation_refs}) != len(citation_refs):
            raise ValueError("Document citation IDs must be unique.")
        verified_citations = []
        for citation in citation_refs:
            source_records = []
            for source_id in citation.source_ids:
                entry = deps.ledger.entry(source_id)
                if entry.source_class == "formal" and entry.retainable and entry.evidence_eligible:
                    source_records.append(DraftDocumentCitationSource(
                        source_id=source_id, source_kind="internal", page_id=entry.page_id,
                        revision_id=entry.revision_id, granularity=entry.granularity, spans=entry.spans,
                    ))
                elif entry.source_class == "external" and entry.retainable:
                    quote = next((item.quote for item in citation.external_quotes if item.source_id == source_id), None)
                    page = deps.web_sources.get(source_id)
                    if (quote is None or page is None or quote not in page.text
                            or not entry.final_url or not entry.title or not entry.provider):
                        raise ValueError("A public citation requires its exact quote and verified Web Read source.")
                    source_records.append(DraftDocumentCitationSource(
                        source_id=source_id, source_kind="external", provider=entry.provider,
                        source_url=entry.final_url, title=entry.title, excerpt=quote,
                    ))
                else:
                    raise ValueError("Only durable, verified sources can back a document citation.")
            external_ids = {source.source_id for source in source_records if source.source_kind == "external"}
            quote_ids = {item.source_id for item in citation.external_quotes}
            if external_ids != quote_ids:
                raise ValueError("Every external document citation requires exactly one verified quote.")
            verified_citations.append(DraftDocumentCitation(
                citation_id=citation.citation_id, sources=tuple(source_records),
            ))
        # Only visible, quote-verified Citation mappings make a Web Read source
        # part of the durable draft. Unused exploratory pages stay Run-local.
        external_source_ids = tuple(sorted({
            source.source_id for citation in verified_citations for source in citation.sources
            if source.source_kind == "external"
        }, key=str))
        candidate = EditingPageDraftCandidate(
            title=title, blocks=tuple(normalized), formal_sources=formal_sources,
            external_source_ids=external_source_ids,
            document_citations=tuple(verified_citations),
        )
    except ValidationError as error:
        if deps.editing_build is not None:
            code = _safe_draft_validation_code(error)
            key = f"candidate_validation:{code}"
            deps.editing_build.section_outcome_counts[key] = deps.editing_build.section_outcome_counts.get(key, 0) + 1
        raise ModelRetry("The new Page draft is invalid: " + _safe_validation_summary(error)) from None
    except (EditOperationRejected, ValueError) as error:
        raise ModelRetry(f"The new Page draft is invalid: {error}") from None
    deps.new_page_draft_candidate = candidate
    if deps.editing_build is not None:
        deps.editing_build.candidate_staged = True
    return {"status": "new_page_draft_saved_for_review", "draft_id": str(candidate.draft_id)}


async def finalize_planned_page_draft(ctx: RunContext[ToolDependencies], title: str | None = None) -> dict:
    """Narrow planned-draft schema: staged sections are the only body source."""
    _require_document_scope(ctx.deps, "create")
    if ctx.deps.new_page_draft_candidate is not None:
        return {"status": "candidate_already_staged", "message": "The draft is already ready for user review."}
    return await create_page_draft_candidate(ctx, title=title)


async def finalize_planned_page_proposal(ctx: RunContext[ToolDependencies]) -> dict:
    """Use the Run-frozen Page/Revision; the model cannot substitute a target."""
    _require_document_scope(ctx.deps, "whole")
    if ctx.deps.editing_build is not None and ctx.deps.editing_build.candidate_staged:
        return {"status": "candidate_already_staged", "message": "The Proposal candidate is already ready for user review."}
    target = ctx.deps.editable_target
    if target is None:
        raise ModelRetry("No editable Page was frozen for this planned Proposal.")
    return await create_page_proposal_candidate(
        ctx, target.page_id, target.revision_id,
    )


async def apply_frozen_edit(ctx: RunContext[ToolDependencies], operation_kind: Literal["replace_text", "insert_blocks"],
                            replacement_text: str | None = None,
                            replacement_blocks: list[dict] | None = None,
                            source_ids: list[UUID | str] | None = None) -> dict:
    """Use replace_text with replacement_text only (insert at cursor or replace selection).
    For new blocks at a cursor use insert_blocks with replacement_blocks only.
    """
    deps = ctx.deps
    if deps.mode_id != "editing" or "apply_frozen_edit" not in deps.candidate_tool_ids:
        raise PermissionError("Selection editing is not enabled for this Run.")
    target, anchor = deps.editable_target, deps.editable_target.anchor if deps.editable_target else None
    if target is None or anchor is None or deps.edit_scope != anchor.kind:
        raise PermissionError("This operation requires the matching frozen edit scope.")
    try:
        source_ids = [deps.ledger.resolve_reference(source) for source in (source_ids or ())]
    except ValueError:
        raise ModelRetry("Use only source identities returned in this Run.") from None
    return await _apply_anchored_edit(ctx, anchor, operation_kind, replacement_text, replacement_blocks, source_ids)


async def _apply_anchored_edit(ctx, anchor, operation_kind, replacement_text, replacement_blocks, source_ids):
    deps = ctx.deps
    target = deps.editable_target
    page = await asyncio.to_thread(
        deps.gateway.read_page, deps.actor, deps.context_id, deps.session_id, deps.run_id,
        fence=deps.fence, page_id=target.page_id,
    )
    if page.revision_id != target.revision_id:
        raise ModelRetry("The editable Page Revision is no longer available; request a new Edit Run.")
    try:
        operation = EditOperation(
            anchor=anchor,
            kind=operation_kind,
            replacement_text=replacement_text,
            replacement_blocks=tuple(replacement_blocks) if replacement_blocks is not None else None,
        )
        blocks = apply_edit_operations(
            list(page.blocks), page_id=target.page_id, revision_id=target.revision_id,
            operations=(operation,),
        )
    except EditOperationRejected as error:
        raise ModelRetry(f"The frozen selection could not be applied: {error}") from None
    except ValidationError as error:
        # 原样校验互斥载荷，只反馈契约错误，不回显锚点原文或模型提交的内容。
        raise ModelRetry("The edit operation is malformed: " + _safe_validation_summary(error)) from None

    requested_sources = list(dict.fromkeys([*(source_ids or []), *deps.required_proposal_source_ids]))
    if requested_sources:
        deps.ledger.require_retainable_derivation(tuple(requested_sources))
    entries = [deps.ledger.entry(source_id) for source_id in requested_sources]
    if any(entry.source_class != "formal" or not entry.retainable or entry.page_id is None
           or entry.revision_id is None for entry in entries):
        raise ValueError("Proposal dependencies must be authorized formal sources.")
    # Gateway 在服务端读取基准版本用于构建候选，未向模型返回正文。
    deps.ledger.register_formal(
        origin="tool", page_id=target.page_id, revision_id=target.revision_id, granularity="page",
        evidence_eligible=False,
    )
    visible = [entry for entry in deps.ledger.entries if entry.source_class == 'formal']
    deps.ledger.require_retainable_derivation(tuple(entry.source_id for entry in visible))
    candidate = ProposalCandidate(
        target_page_id=target.page_id, base_revision_id=target.revision_id,
        blocks=tuple(blocks), retention_class="source_bound",
        required_sources=tuple(ProposalSource(page_id=page_id, revision_id=revision_id)
                               for page_id, revision_id in dict.fromkeys(
                                   (entry.page_id, entry.revision_id) for entry in visible)),
    )
    _append_single_page_candidate(deps, candidate)
    return {"status": "proposal_saved_for_review", "operation": operation.kind}


_CALENDAR_DATE = re.compile(r"(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def _reject_spliced_date(ctx, original, replacement):
    """只拦截同句校订中拼出的第三个日期，不替模型选来源或改写候选。"""
    from pydantic_ai.messages import ToolReturnPart, UserPromptPart

    def date_in(sentence):
        dates = _CALENDAR_DATE.findall(sentence)
        if len(dates) == 1 and _CALENDAR_DATE.sub("<date>", sentence) == stem:
            return tuple(map(int, dates[0]))

    if not _CALENDAR_DATE.search(replacement):
        return
    stem = _CALENDAR_DATE.sub("<date>", original)
    before, after = date_in(original), date_in(replacement)
    if not before or not after or before == after or not any(a == b for a, b in zip(before, after)):
        return
    parts = [p for m in getattr(ctx, "messages", ()) for p in m.parts]
    start = next((i for i in reversed(range(len(parts))) if isinstance(parts[i], UserPromptPart)), None)
    if start is None:
        return
    prompt = str(parts[start].content)
    if not re.search(r"更正|纠正|校正|勘误|纠错|\bcorrect\b", prompt, re.I) or _CALENDAR_DATE.search(prompt):
        return
    references = set()
    for part in parts[start + 1:]:
        if not isinstance(part, ToolReturnPart) or part.tool_name != "read_page":
            continue
        value = part.content
        if not isinstance(value, dict) or value.get("editing_role") != "reference":
            continue
        for block in value.get("blocks", ()):
            content = block.get("content")
            if (isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
                    and content[0].get("type") == "text" and isinstance(content[0].get("text"), str)):
                date = date_in(content[0]["text"])
                if date:
                    references.add(date)
    if len(references) != 1:
        return
    reference, = references
    if after != reference and all(a in (b, r) for a, b, r in zip(after, before, reference)):
        raise ModelRetry("The replacement date differs from the same sentence in the reference. "
                         "Verify year, month and day together or report the discrepancy.")


async def replace_exact_page_text(ctx: RunContext[ToolDependencies], original_text: str,
                                  replacement_text: str) -> dict:
    """Replace one uniquely matching text span in the frozen editable Page, preserving other Blocks."""
    deps = ctx.deps
    target = deps.editable_target
    if (deps.mode_id != 'editing' or 'replace_exact_page_text' not in deps.candidate_tool_ids
            or target is None or target.anchor is not None or deps.edit_scope != "page_local"):
        raise PermissionError('This Run does not permit a Page-local text operation.')
    if not original_text or len(original_text) > 20_000 or len(replacement_text) > 20_000:
        raise ModelRetry('Provide a nonempty original text and a bounded replacement.')
    if not any(entry.source_class == 'formal' and entry.retainable and entry.evidence_eligible
               and not entry.metadata_only and entry.granularity == 'page' and entry.page_id == target.page_id
               and entry.revision_id == target.revision_id and entry.origin in {'focus', 'tool'}
               for entry in deps.ledger.entries):
        raise ModelRetry(f'Please read the frozen target Page {target.page_id} first.')
    page = await asyncio.to_thread(deps.gateway.read_page, deps.actor, deps.context_id,
                                   deps.session_id, deps.run_id, fence=deps.fence, page_id=target.page_id)
    if page.revision_id != target.revision_id:
        raise ModelRetry('The editable Page Revision is no longer available; request a new Editing Run.')
    matches = []

    def visit_inline(value, block_path, block_id, path=()):
        if isinstance(value, list):
            for index, item in enumerate(value):
                visit_inline(item, block_path, block_id, (*path, index))
        elif isinstance(value, dict):
            if value.get('type') == 'text' and isinstance(value.get('text'), str):
                text = value['text']
                start = text.find(original_text)
                while start >= 0:
                    matches.append((block_path, block_id, (*path, 'text'), start))
                    start = text.find(original_text, start + 1)
            else:
                for key, child in value.items():
                    if key not in {'props', 'styles'}:
                        visit_inline(child, block_path, block_id, (*path, key))

    def visit_blocks(blocks, prefix=()):
        for index, block in enumerate(blocks):
            path = (*prefix, index)
            if isinstance(block, dict) and isinstance(block.get('id'), str):
                visit_inline(block.get('content'), path, block['id'], ('content',))
                visit_blocks(block.get('children', []), (*path, 'children'))

    visit_blocks(list(page.blocks))
    if len(matches) != 1:
        raise ModelRetry('The original text must match one unique text span in the frozen target; refine it or select text.')
    _reject_spliced_date(ctx, original_text, replacement_text)
    block_path, block_id, text_path, start = matches[0]
    try:
        segment = TextAnchorSegment(block_path=block_path, block_id=block_id, text_path=text_path,
                                    start_cp=start, end_cp=start + len(original_text), expected_text=original_text,
                                    expected_hash=sha256(original_text.encode('utf8')).hexdigest())
        anchor = TextAnchor(page_id=target.page_id, revision_id=target.revision_id,
                            kind='selection', segments=(segment,))
    except ValueError:
        raise ModelRetry('The matching span cannot be safely represented; select a supported text range.') from None
    return await _apply_anchored_edit(ctx, anchor, 'replace_text', replacement_text, None, None)


async def add_editing_document_section(
    ctx: RunContext[ToolDependencies], *, section_id: str | None = None,
    blocks: Annotated[list[dict] | None, Field(description=(
        "The complete, non-empty BlockNote block list for this planned section. A call without it receives "
        "one bounded correction request; include every block in the first complete attempt."
    ))] = None,
    title: str | None = None, document_title: str | None = None,
    dimension_id: str | None = None,
    source_ids: list[UUID] | None = None,
    document_citations: list[PlannedSectionCitationInput] | None = None,
    citation_id: str | None = None,
    citation_ids: list[str] | None = None,
    external_quotes: list[DraftExternalQuote] | None = None,
) -> dict:
    """Stage a complete BlockNote section after research has been frozen."""
    deps = ctx.deps
    _require_document_scope(deps)
    if deps.editing_build is None:
        raise PermissionError("Section building is available only for Editing Runs.")
    if deps.editing_build.candidate_staged:
        return {"status": "candidate_already_staged", "message": "The complete draft is already ready for user review."}
    research = getattr(deps, "research", None)
    if research is not None and research.require_external_source:
        next_action = research.external_source_next_action()
        if next_action is not None:
            return {
                "status": "required_public_source_missing", "next_action": next_action,
                "message": ("The user explicitly requested a public source. Search the web and read a result "
                            "before staging document sections." if next_action == "search" else
                            "Search results are leads only. Read a result before staging document sections."),
            }
        if research.stage != "synthesis":
            return {"status": "research_not_finished", "message": (
                "Finish the source and evidence assessment before staging document sections.")}
    missing = deps.editing_build.missing_required_sections()
    if section_id is None:
        # A model may omit the identifier; bind it to the next required section
        # deterministically instead of spending a request on schema repair.
        if not missing:
            return {"status": "all_required_sections_staged"}
        section_id = missing[0]
    # Providers sometimes emit both aliases with different generated strings.
    # Prefer the canonical field and never discard an otherwise valid section.
    title_alias_ignored = bool(title and document_title and
                               " ".join(title.split()) != " ".join(document_title.split()))
    title = title or document_title
    valid_section_ids = tuple(item.id for item in deps.editing_build.plan.dimensions)
    if section_id not in valid_section_ids:
        # 中文注释：章节 ID 错误是可恢复的模型输出，不是工具或权限异常；直接给出
        # 冻结计划中的合法 ID 和尚缺章节，避免 Core 为同一错误额外启动 Schema 重试。
        return {"status": "section_rejected", "reason": "Section ID is outside the frozen plan.",
                "valid_section_ids": list(valid_section_ids),
                "missing_required_section_ids": list(missing)}
    if section_id in deps.editing_build.sections:
        # 中文注释：章节提交按 section_id 幂等。重复调用不覆盖已经校验通过的正文，
        # 避免模型重放写入造成内容重复或消耗额外章节修复请求。
        return {'status': 'section_already_staged', 'section_id': section_id,
                'missing_required_section_ids': list(missing)}
    if blocks is None:
        # 中文注释：真实模型曾先调用章节工具但漏传正文；先返回一次结构化反馈，
        # 让模型按普通工具结果补正文，避免把这类可修复输出直接变成 Core 重试异常。
        # 同一章节再次漏正文时仍快速失败，不会无限吞耗全 Run 的模型请求预算。
        if section_id not in deps.editing_build.section_body_feedback_issued:
            deps.editing_build.section_body_feedback_issued.add(section_id)
            return {
                "status": "section_content_missing",
                "section_id": section_id,
                "reason": "No BlockNote content was staged; submit the complete section now.",
            }
        raise ModelRetry(
            "This section already received its one correction. Submit its complete BlockNote content now."
        )
    try:
        if dimension_id is not None and dimension_id != section_id:
            return {"status": "section_rejected", "reason": "Section and dimension IDs must match.",
                    "missing_required_section_ids": list(missing)}
        alias_ids = list(citation_ids or ())
        if citation_id is not None:
            alias_ids.insert(0, citation_id)
        if alias_ids:
            # 兼容模型把引用映射标签放在顶层的常见变体；每个标签都绑定
            # 显式 source_ids，之后仍由 SourceLedger 和原文摘录逐项验证。
            if document_citations:
                mapped_labels = {item.citation_id for item in document_citations}
                if len(alias_ids) != len(set(alias_ids)) or not set(alias_ids) <= mapped_labels:
                    return {"status": "section_rejected",
                            "reason": "Top-level Citation labels must match the supplied document_citations."}
                # The detailed mappings are authoritative. Do not duplicate them
                # or union redundant top-level labels into the source ledger.
            else:
                if not source_ids:
                    return {"status": "section_rejected", "reason": "Citation labels require verified source_ids."}
                if len(alias_ids) != len(set(alias_ids)):
                    return {"status": "section_rejected", "reason": "Citation labels must be unique."}
                document_citations = [PlannedSectionCitationInput(
                    citation_id=label, source_ids=tuple(source_ids),
                    external_quotes=tuple(external_quotes or ()),
                ) for label in alias_ids]
        validated_blocks = validate_generated_document(blocks)
        normalized_blocks, normalized_citations = _bind_planned_section_citations(
            deps.run_id, section_id, validated_blocks, document_citations or (),
        )
        normalized_blocks = _ensure_unique_planned_block_ids(
            deps.run_id, section_id, normalized_blocks, deps.editing_build.sections,
        )
        referenced_ids = set(source_ids or ())
        referenced_ids.update(source_id for citation in normalized_citations for source_id in citation.source_ids)
        referenced_ids.update(quote.source_id for citation in normalized_citations
                              for quote in citation.external_quotes)
        if any(not deps.ledger.contains(source_id) for source_id in referenced_ids):
            # 中文注释：未知 ID 是模型引用格式错误，不能伪造或猜测来源；结构化反馈让模型
            # 只重试这一节，并确保未登记的身份不会进入章节缓存或持久化候选。
            return {"status": "section_rejected",
                    "reason": "A Citation source must come from this Run's actual tool results."}
        # 目录身份不能自动升级为正文来源，仍由后续证据资格校验拒绝。
        normalized_citations = _resolve_planned_section_read_sources(normalized_citations, deps.ledger)
        source_ids = [deps.ledger.citable_formal_source(source_id) or source_id
                      for source_id in (source_ids or ())]
        normalized_citations = _resolve_planned_section_external_quotes(
            normalized_citations, deps.web_sources,
        )
        _validate_planned_section_citations(normalized_citations, deps)
        remaining_required_sections = [
            item.id for item in deps.editing_build.plan.dimensions
            if item.required and item.id not in deps.editing_build.sections and item.id != section_id
        ]
        if not remaining_required_sections:
            staged_citations = [
                citation
                for staged in deps.editing_build.sections.values()
                for citation in staged.document_citations
            ] + list(normalized_citations)
            cited_ids = {source_id for citation in staged_citations for source_id in citation.source_ids}
            if deps.editing_build.require_external_source and any(
                entry.source_class == "external" and entry.retainable and entry.evidence_eligible
                for entry in deps.ledger.entries
            ) and not any(
                (entry := deps.ledger.entry(source_id)).source_class == "external"
                for source_id in cited_ids
            ):
                # 中文注释：在最后一节入库前检查显式要求的公开来源。若等到章节工具被
                # 隐藏后才由最终组装器拒绝，模型将无处补上 Citation，整次 Run 只能失败。
                available_public_sources = [
                    {"source_id": deps.ledger.alias_for(entry.source_id), "title": entry.title, "url": entry.final_url}
                    for entry in deps.ledger.entries
                    if entry.source_class == "external" and entry.retainable and entry.evidence_eligible
                    and entry.source_id in deps.web_sources
                ]
                return {
                    "status": "section_rejected",
                    "reason": (
                        "The user explicitly requested a public source; add a verified Web Read Citation "
                        "to this section before staging it. Use one of the available source IDs and quote "
                        "the exact supporting passage from its Web Read result."
                    ),
                    "available_public_sources": available_public_sources,
                }
            internal_was_read = any(
                entry.source_class == "formal" and entry.retainable and entry.evidence_eligible
                for entry in deps.ledger.entries
            )
            if (deps.editing_build.require_internal_source and internal_was_read and not any(
                (entry := deps.ledger.entry(source_id)).source_class == "formal"
                and entry.evidence_eligible for source_id in cited_ids
            )):
                return {"status": "section_rejected", "reason": (
                    "The user explicitly requested internal Folio material; add a read Page Citation "
                    "to this section before staging it."
                )}
        mapped_sources = tuple(source_id for citation in normalized_citations
                               for source_id in citation.source_ids)
        title_was_ignored = title_alias_ignored or bool(
            title and deps.editing_build.title and " ".join(title.split()) != deps.editing_build.title
        )
        deps.editing_build.add_section(
            section_id, normalized_blocks,
            tuple(dict.fromkeys([*(source_ids or ()), *mapped_sources])),
            normalized_citations, title=title,
        )
    except EditOperationRejected as error:
        # A malformed section is an expected draft-state outcome, not a runtime
        # invariant failure. Return a bounded correction contract and leave the
        # run-local builder untouched rather than burning Core retry budget.
        return {"status": "section_rejected", "reason": str(error)}
    except ValueError as error:
        raise ModelRetry(f"The document section was rejected: {error}") from None
    result = {"status": "section_staged", "section_id": section_id,
              "staged_sections": len(deps.editing_build.sections)}
    if title_was_ignored:
        result["title_note"] = "The first accepted document title remains authoritative."
    return result


def _bind_planned_section_citations(run_id, section_id, blocks, citations):
    """Bind first-seen inline labels to verified citation mappings in document order.

    Provider labels are only transport handles, not identities. Folio assigns
    UUIDs and requires a one-to-one ordered mapping between unique inline
    anchors and the source-backed mappings; it never trusts a provider URL.
    """
    mapping_labels = [citation.citation_id for citation in citations]
    if len(mapping_labels) != len(set(mapping_labels)):
        raise EditOperationRejected("Section Citation mapping labels must be unique.")

    anchor_labels: list[str] = []
    seen_anchors: set[str] = set()

    def collect(value):
        if isinstance(value, list):
            for item in value:
                collect(item)
            return
        if not isinstance(value, dict):
            return
        if value.get("type") == "folioCitation":
            props = value.get("props")
            label = None
            if isinstance(props, dict):
                label = next((props.get(key) for key in
                              ("documentCitationId", "document_citation_id", "citationId", "citation_id")
                              if isinstance(props.get(key), str) and props.get(key).strip()), None)
            if not isinstance(label, str) or not label.strip():
                raise EditOperationRejected("Each inline Citation needs a local anchor label.")
            if label not in seen_anchors:
                seen_anchors.add(label)
                anchor_labels.append(label)
        for child in value.values():
            collect(child)

    collect(blocks)
    if len(anchor_labels) < len(citations) and set(anchor_labels) <= set(mapping_labels):
        # 中文注释：真实模型有时提交了真实来源映射，却漏掉可见的行内锚点。
        # 只在现有锚点与映射没有矛盾时补齐遗漏标记；映射的来源 ID 仍会经过
        # SourceLedger、授权和摘录校验，不能凭空创造任何来源或 Citation 内容。
        missing_labels = [label for label in mapping_labels if label not in seen_anchors]
        if missing_labels:
            anchor_block = {
                "id": str(uuid5(run_id, f"section-citation-anchors:{section_id}")),
                "type": "paragraph",
                "props": {},
                "content": [{
                    "type": "folioCitation",
                    "props": {
                        "documentCitationId": label,
                        "displayLabel": str(mapping_labels.index(label) + 1),
                    },
                } for label in missing_labels],
                "children": [],
            }
            blocks.append(anchor_block)
            anchor_labels.extend(missing_labels)
            seen_anchors.update(missing_labels)
    if len(anchor_labels) != len(citations):
        raise EditOperationRejected(
            "Each unique inline Citation needs exactly one source mapping in the same order; "
            f"found {len(anchor_labels)} unique inline anchors and {len(citations)} mappings."
        )

    labels = {
        anchor_label: uuid5(run_id, f"section-citation:{section_id}:{index}")
        for index, anchor_label in enumerate(anchor_labels)
    }
    if set(mapping_labels) == set(anchor_labels):
        mapping_by_label = {citation.citation_id: citation for citation in citations}
        paired = [(anchor, mapping_by_label[anchor]) for anchor in anchor_labels]
    else:
        # Some providers emit different opaque labels in the inline node and
        # mapping despite preserving order. The durable identity is ours, and
        # source authorization still validates every mapped source ID.
        paired = list(zip(anchor_labels, citations, strict=True))
    normalized = [DraftDocumentCitationInput(
        citation_id=labels[anchor_label],
        source_ids=citation.source_ids,
        external_quotes=citation.external_quotes,
    ) for anchor_label, citation in paired]

    def rewrite(value):
        if isinstance(value, list):
            for item in value:
                rewrite(item)
            return
        if not isinstance(value, dict):
            return
        if value.get("type") == "folioCitation":
            props = value.get("props")
            label = None
            if isinstance(props, dict):
                label = next((props.get(key) for key in
                              ("documentCitationId", "document_citation_id", "citationId", "citation_id")
                              if isinstance(props.get(key), str) and props.get(key).strip()), None)
            if not isinstance(label, str) or label not in labels:
                raise EditOperationRejected("Each inline Citation must have a known local anchor label.")
            props["documentCitationId"] = str(labels[label])
            display = next((props.get(key) for key in
                            ("displayLabel", "citationTitle", "citation_title")
                            if isinstance(props.get(key), str) and props.get(key).strip()), None)
            props["displayLabel"] = display[:80] if display else str(anchor_labels.index(label) + 1)
            for key in ("document_citation_id", "citationId", "citation_id", "citationTitle", "citation_title"):
                props.pop(key, None)
        for child in value.values():
            rewrite(child)

    rewrite(blocks)
    return blocks, tuple(normalized)


def _ensure_unique_planned_block_ids(run_id, section_id, blocks, staged_sections):
    """Give new-document blocks unique stable identities within the Run."""
    used: set[str] = set()

    def collect(items):
        for block in items:
            used.add(block["id"])
            collect(block.get("children") or [])

    for section in staged_sections.values():
        collect(section.blocks)

    def rewrite(items, path=()):
        for index, block in enumerate(items):
            block_id = block["id"]
            if block_id in used:
                # 中文注释：不同章节的生成器常复用 p1、heading 等临时 ID。
                # 新页面中这些 ID 只承担 BlockNote 节点身份；服务端按 Run、章节和
                # 树路径稳定重映射重复项，不改变正文、层级或 Citation 来源身份。
                suffix = 0
                while True:
                    candidate = str(uuid5(
                        run_id,
                        f"planned-block:{section_id}:{'.'.join(map(str, (*path, index)))}:{block_id}:{suffix}",
                    ))
                    if candidate not in used:
                        break
                    suffix += 1
                block["id"] = candidate
                block_id = candidate
            used.add(block_id)
            rewrite(block.get("children") or [], (*path, index))

    rewrite(blocks)
    return blocks


def _validate_planned_section_citations(citations, deps: ToolDependencies) -> None:
    """Reject invalid mappings while the model can still repair the current section.

    Finalizer-only validation discarded the Run after all chapters were staged.
    This checks the same SourceLedger and Web Read facts before mutating the
    run-local builder, without relaxing source or quote authorization.
    """
    for citation in citations:
        external_ids = set()
        for source_id in citation.source_ids:
            entry = deps.ledger.entry(source_id)
            if entry.source_class == "formal":
                if not entry.retainable or not entry.evidence_eligible:
                    raise EditOperationRejected(
                        "A Page Citation requires a read, evidence-eligible content source; "
                        "directory browsing and search leads cannot support an inline Citation."
                    )
            elif entry.source_class == "external" and entry.retainable:
                quote = next((item.quote for item in citation.external_quotes if item.source_id == source_id), None)
                page = deps.web_sources.get(source_id)
                if (quote is None or page is None or resolve_verbatim_web_quote(quote, model_visible_web_body(page.text)) is None
                        or not entry.final_url or not entry.title or not entry.provider):
                    raise EditOperationRejected(
                        "A public Citation requires its exact quote from a verified Web Read source."
                    )
                external_ids.add(source_id)
            else:
                raise EditOperationRejected(
                    "Only readable Folio content or a verified Web Read source can back a document Citation."
                )
        quote_ids = [item.source_id for item in citation.external_quotes]
        if len(quote_ids) != len(set(quote_ids)) or set(quote_ids) != external_ids:
            raise EditOperationRejected(
                "Each external Citation needs exactly one verified quote for each cited Web Read source."
            )


def _resolve_planned_section_read_sources(citations, ledger):
    """保留模型选择的来源身份，发现身份仍由证据校验拒绝。"""
    resolved = []
    for citation in citations:
        source_ids = tuple(dict.fromkeys(
            ledger.citable_formal_source(source_id) or source_id
            for source_id in citation.source_ids
        ))
        resolved.append(citation.model_copy(update={'source_ids': source_ids})
                        if source_ids != citation.source_ids else citation)
    return tuple(resolved)


def resolve_verbatim_web_quote(candidate: str, source_text: str) -> str | None:
    """Return an exact source slice when only whitespace normalization differs."""
    normalized_candidate = " ".join(candidate.split())
    if not normalized_candidate:
        return None
    chars: list[str] = []
    offsets: list[int] = []
    in_whitespace = False
    for index, char in enumerate(source_text):
        if char.isspace():
            if chars and not in_whitespace:
                chars.append(" ")
                offsets.append(index)
            in_whitespace = True
            continue
        chars.append(char)
        offsets.append(index)
        in_whitespace = False
    normalized_source = "".join(chars)
    start = normalized_source.find(normalized_candidate)
    if start < 0:
        return None
    end = start + len(normalized_candidate)
    original = source_text[offsets[start]:offsets[end - 1] + 1]
    return original if " ".join(original.split()) == normalized_candidate else None


def _resolve_planned_section_external_quotes(citations, web_sources):
    resolved = []
    for citation in citations:
        quotes = []
        for item in citation.external_quotes:
            page = web_sources.get(item.source_id)
            exact = resolve_verbatim_web_quote(item.quote, model_visible_web_body(page.text)) if page is not None else None
            quotes.append(item.model_copy(update={'quote': exact}) if exact is not None else item)
        resolved.append(citation.model_copy(update={'external_quotes': tuple(quotes)})
                        if tuple(quotes) != citation.external_quotes else citation)
    return tuple(resolved)


def _prepare_model_markdown(deps: ToolDependencies, markdown: str,
                            citation_manifest: list[GeneratedCitationManifestEntry] | None,
                            identity_scope: str):
    """Verify a compact model manifest, then create server-owned anchors and blocks."""
    labels = citation_marker_labels(markdown)
    manifest = tuple(GeneratedCitationManifestEntry.model_validate(item)
                     for item in (citation_manifest or ()))
    manifest_by_marker = {item.marker: item for item in manifest}
    if len(manifest_by_marker) != len(manifest):
        raise GeneratedMarkdownRejected("Citation manifest markers must be unique.")
    if set(manifest_by_marker) != set(labels):
        raise GeneratedMarkdownRejected(
            "Visible Citation markers and manifest entries must match exactly. "
            "For example, write [[cite:water]] in Markdown and provide one manifest entry "
            "with marker 'water' and source_ids from a real Page read. "
            "Use each marker once in the manifest; do not use [water] as a citation."
        )

    citation_ids: dict[str, UUID] = {}
    citation_inputs: list[DraftDocumentCitationInput] = []
    for marker in labels:
        item = manifest_by_marker[marker]
        try:
            selected = tuple(deps.ledger.resolve_reference(ref) for ref in item.source_ids)
            quotes = tuple(DraftExternalQuote(source_id=deps.ledger.resolve_reference(quote.source_id),
                                              quote=quote.quote) for quote in item.external_quotes)
        except ValueError:
            raise GeneratedMarkdownRejected("Citation source identity is not part of this Run's actual results.") from None
        if len(selected) != len(set(selected)):
            raise GeneratedMarkdownRejected("Citation source identities must be unique.")
        normalized_sources: list[UUID] = []
        external_quotes: list[DraftExternalQuote] = []
        external_source_ids: set[UUID] = set()
        for source_id in selected:
            if not deps.ledger.contains(source_id):
                raise GeneratedMarkdownRejected("Citation source identity is not part of this Run's actual results.")
            entry = deps.ledger.entry(source_id)
            if entry.source_class == "formal" and entry.retainable:
                citable = deps.ledger.citable_formal_source(source_id)
                if citable is None:
                    raise GeneratedMarkdownRejected("Internal Citation requires an exact authorized Page read.")
                normalized_sources.append(citable)
            elif entry.source_class == "external" and entry.retainable:
                page = deps.web_sources.get(source_id)
                quote = next((candidate.quote for candidate in quotes
                              if candidate.source_id == source_id), None)
                exact = resolve_verbatim_web_quote(quote, model_visible_web_body(page.text)) if quote and page is not None else None
                if (exact is None or not entry.final_url or not entry.title or not entry.provider):
                    raise GeneratedMarkdownRejected("External Citation requires an exact quote from a verified Web Read.")
                normalized_sources.append(source_id)
                external_quotes.append(DraftExternalQuote(source_id=source_id, quote=exact))
                external_source_ids.add(source_id)
            else:
                raise GeneratedMarkdownRejected("Citation must use a retainable formal Page or verified Web Read.")
        if external_source_ids != {quote.source_id for quote in quotes}:
            raise GeneratedMarkdownRejected("External Citation quotes must match its external sources exactly.")
        normalized_sources = list(dict.fromkeys(normalized_sources))
        if not normalized_sources:
            raise GeneratedMarkdownRejected("Citation must include at least one verified source.")
        deps.ledger.require_retainable_derivation(tuple(normalized_sources))
        citation_id = uuid5(deps.run_id, f"generated-document-citation:{identity_scope}:{marker}")
        citation_ids[marker] = citation_id
        citation_inputs.append(DraftDocumentCitationInput(
            citation_id=citation_id, source_ids=tuple(normalized_sources),
            external_quotes=tuple(external_quotes),
        ))

    block_namespace = uuid5(deps.run_id, f"generated-document-blocks:{identity_scope}")
    blocks = convert_markdown_to_blocks(markdown, citation_ids=citation_ids,
                                        identity_namespace=block_namespace)
    return blocks, tuple(citation_inputs)


async def stage_markdown_section(
    ctx: RunContext[ToolDependencies], *,
    markdown: Annotated[str, Field(min_length=1, max_length=2_000_000,
                                   description="The complete Markdown body of the next planned section.")],
    citation_manifest: Annotated[tuple[GeneratedCitationManifestEntry, ...], Field(max_length=64,
        description="One entry per visible [[cite:marker]], with actual Run source IDs and exact Web Read quotes.")] = (),
    title: str | None = None,
) -> dict:
    """Model-facing, compact Markdown tool; section identity follows the frozen plan."""
    _require_document_scope(ctx.deps)
    deps = ctx.deps
    if deps.editing_build is None:
        return {"status": "document_rejected", "reason": "No frozen section plan is available."}
    missing = [item.id for item in deps.editing_build.plan.dimensions
               if item.required and item.id not in deps.editing_build.sections]
    if not missing:
        return {"status": "all_required_sections_staged"}
    section_id = missing[0]
    from .request_budget import STAGED_SECTION_MARKER
    if markdown.strip() == STAGED_SECTION_MARKER:
        # 上下文整理的内部占位符不是正文，不能进入候选或正式 Revision。
        return {"status": "document_rejected",
                "reason": "This is a history marker, not section content; supply the actual section text."}
    try:
        blocks, citations = _prepare_model_markdown(
            deps, markdown, citation_manifest, f"section:{section_id}",
        )
        planned = [PlannedSectionCitationInput(
            citation_id=str(item.citation_id), source_ids=item.source_ids,
            external_quotes=item.external_quotes,
        ) for item in citations]
    except GeneratedMarkdownRejected as error:
        return {"status": "document_rejected", "reason": str(error)}
    return await add_editing_document_section(
        ctx, section_id=section_id, blocks=blocks, document_citations=planned, title=title,
    )


async def stage_markdown_page_draft(
    ctx: RunContext[ToolDependencies], *,
    title: Annotated[str, Field(min_length=1, max_length=120)],
    markdown: Annotated[str, Field(min_length=1, max_length=2_000_000,
                                   description="The complete Markdown body for the new Page draft.")],
    citation_manifest: Annotated[tuple[GeneratedCitationManifestEntry, ...], Field(max_length=64,
        description="For each [[cite:marker]] in Markdown, supply one entry with that marker and verified source_ids.")] = (),
) -> dict:
    """Stage a new Page from Markdown; only the user confirmation writes Knowledge."""
    _require_document_scope(ctx.deps, "create")
    deps = ctx.deps
    if deps.editing_build is not None:
        return {"status": "document_rejected", "reason": "Use the planned section tool for this Run."}
    if "create_page_draft_candidate" not in deps.candidate_tool_ids:
        raise PermissionError("New Page drafts are not enabled for this Run.")
    try:
        blocks, citations = _prepare_model_markdown(deps, markdown, citation_manifest, "new-page")
    except GeneratedMarkdownRejected as error:
        return {"status": "document_rejected", "reason": str(error)}
    source_ids = list(dict.fromkeys(source_id for citation in citations for source_id in citation.source_ids))
    return await create_page_draft_candidate(
        ctx, title=title, blocks=blocks, source_ids=source_ids, document_citations=list(citations),
    )


async def stage_markdown_page_proposal(
    ctx: RunContext[ToolDependencies], *,
    markdown: Annotated[str, Field(min_length=1, max_length=2_000_000,
                                   description="The complete replacement document in Markdown.")],
    citation_manifest: Annotated[tuple[GeneratedCitationManifestEntry, ...], Field(max_length=64,
        description="For each [[cite:marker]] in Markdown, supply one entry with that marker and verified source_ids.")] = (),
    rationale: str | None = None,
) -> dict:
    """Stage a whole-page Proposal bound to the server-frozen editable Page."""
    _require_document_scope(ctx.deps, "whole")
    deps = ctx.deps
    target = deps.editable_target
    if target is None:
        return {"status": "document_rejected", "reason": "No editable Page was frozen for this Run."}
    if deps.editing_build is not None:
        return {"status": "document_rejected", "reason": "Use the planned section tool for this Run."}
    if "create_page_proposal_candidate" not in deps.candidate_tool_ids:
        raise PermissionError("Page Proposals are not enabled for this Run.")
    try:
        blocks, citations = _prepare_model_markdown(deps, markdown, citation_manifest, "page-proposal")
    except GeneratedMarkdownRejected as error:
        return {"status": "document_rejected", "reason": str(error)}
    formal_source_ids = list(dict.fromkeys(
        source_id for citation in citations for source_id in citation.source_ids
        if deps.ledger.entry(source_id).source_class == "formal"
    ))
    return await create_page_proposal_candidate(
        ctx, target.page_id, target.revision_id, blocks=blocks, source_ids=formal_source_ids,
        rationale=rationale, document_citations=list(citations),
    )


def curator_budget_instruction(ctx):
    """披露框架已有硬限额，避免重复探索耗尽整理与审核空间。"""
    limits = ctx.usage_limits
    if limits is None or limits.tool_calls_limit is None:
        return None
    remaining = max(0, limits.tool_calls_limit - ctx.usage.tool_calls)
    frozen = getattr(getattr(ctx, 'deps', None), 'frozen_sources', None)
    scope = (f"This Run authorizes {len({s.page_id for s in frozen})} frozen Page(s). "
             "This count implies neither full Workspace coverage nor reading. " if frozen is not None else "")
    if getattr(getattr(ctx, "deps", None), "curator_move_only", False):
        scope += "Only move_node is requested. Do not propose tag or rename actions. "
    return (scope + f"Tool calls remaining in this Run: {remaining}. Reuse earlier inspection and Page results; "
            "avoid duplicate reads. Reserve calls for required review candidates. "
            "Describe only the inspected scope. Metadata and preservation instructions do not prove "
            "that content has been corrected. Separate the user's requested action from verified facts. "
            "If the available budget cannot cover the scope, report the unexamined scope and uncertainty; "
            "do not claim full coverage or changes that were not approved.")


def model_source_view(ledger, name, value):
    """只转换可信工具结果的固定来源字段，绝不遍历笔记正文。"""
    def row(item):
        copy = dict(item)
        if isinstance(copy.get('source_id'), str):
            copy['source_id'] = ledger.alias_for(UUID(copy['source_id']))
        return copy

    if name == 'browse_knowledge_tree':
        return [row(item) for item in value]
    result = dict(value)
    if name == 'read_page':
        return row(result)
    if name in {'search_keywords', 'search_semantic'}:
        result['candidates'] = [row(item) for item in result['candidates']]
    elif name == 'compare_pages':
        result['pages'] = [row(item) for item in result['pages']]
    elif name == 'inspect_knowledge':
        result['findings'] = [{**item, 'sources': [row(source) for source in item['sources']]}
                              for item in result['findings']]
    return result


def build_toolset(policy: SearchPolicy, *, allow_candidates: bool = False,
                  candidate_tool_ids: tuple[str, ...] = (), curator_enabled: bool = False) -> FunctionToolset[ToolDependencies]:
    approved = {
        "browse_knowledge_tree": browse_knowledge_tree,
        "inspect_knowledge": inspect_knowledge,
        "compare_pages": compare_pages,
        "recommend_organization": recommend_organization,
        "stage_curation_plan": stage_curation_plan,
        "read_page": read_page,
        "search_keywords": search_keywords,
        "search_semantic": search_semantic,
        "create_evidence_candidate": create_evidence_candidate,
        "create_page_proposal_candidate": stage_markdown_page_proposal,
        "create_page_draft_candidate": stage_markdown_page_draft,
        "apply_frozen_edit": apply_frozen_edit,
        "replace_exact_page_text": replace_exact_page_text,
    }
    selected = ToolRegistry(approved).resolve(policy, allow_candidates=allow_candidates,
                                               curator_enabled=curator_enabled,
                                               candidate_tool_ids=candidate_tool_ids)
    result: FunctionToolset[ToolDependencies] = FunctionToolset(
        sequential=True, instructions=curator_budget_instruction if curator_enabled else None,
    )
    for name, function in selected.items():
        if (curator_enabled or policy.mode_id == 'editing') and name in {
            'browse_knowledge_tree', 'inspect_knowledge', 'compare_pages',
            'read_page', 'search_keywords', 'search_semantic',
        }:
            def model_view(tool, tool_name):
                @wraps(tool)
                async def wrapped(ctx, *args, **kwargs):
                    value = await tool(ctx, *args, **kwargs)
                    visible = model_source_view(ctx.deps.ledger, tool_name, value)
                    if ctx.deps.curator_coverage is not None:
                        ctx.deps.curator_coverage.prepare(tool_name, ctx.tool_call_id, visible)
                    return visible
                return wrapped
            function = model_view(function, name)
        result.tool(_budget_tool(function), name=name)
    return result
