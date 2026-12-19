"""Research-only tools wrap the existing authorized adapters and validate state."""

from datetime import UTC, datetime
from functools import wraps
import re
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.toolsets import FunctionToolset

from . import tool_adapter
from .tool_registry import EDIT_TOOL
from .research_plans import ResearchDimension
from .research_strategy import DimensionAssessment
from .web_research import (WEB_EXCERPT_TRUNCATION_NOTICE, SafeReadRejected, WebProviderUnavailable,
                           model_visible_web_body)


_EXPLORATION_TOOL_NAMES = frozenset({
    'browse_knowledge_tree', 'read_page', 'search_keywords', 'search_semantic',
    'assess_research_dimension', 'discover_research_dimension', 'finish_research',
    'web_search', 'web_read',
})


def checked(call):
    try:
        return call()
    except ValueError as error:
        raise ModelRetry(str(error)) from None


def _planned_outcome_reason_code(reason: str) -> str:
    """Classify a rejected section without retaining its body or raw diagnostic text."""
    normalized = str(reason).casefold()
    if 'no blocknote content was staged' in normalized:
        return 'section_content_missing'
    if 'unique inline citation' in normalized or 'source mapping' in normalized:
        counts = re.search(r'found (\d+) unique inline anchors and (\d+) mappings', normalized)
        if counts:
            return f'citation_anchor_mapping_anchors_{counts.group(1)}_mappings_{counts.group(2)}'
        return 'citation_anchor_mapping'
    if 'public citation' in normalized or 'external citation' in normalized or 'web read source' in normalized:
        return 'citation_external_quote'
    if 'page citation' in normalized or 'evidence-eligible' in normalized or 'retainable source' in normalized:
        return 'citation_source_eligibility'
    if 'every external document citation' in normalized or 'exact quote' in normalized:
        return 'citation_external_quote'
    if 'document citation ids must be unique' in normalized or 'citation anchors must be unique' in normalized:
        return 'citation_duplicate_id'
    if 'citation cannot repeat a source' in normalized or 'document citation cannot repeat a source' in normalized:
        return 'citation_duplicate_source'
    if 'only durable, verified sources can back a document citation' in normalized:
        return 'citation_source_eligibility'
    if 'citation manifest' in normalized or 'visible citation markers' in normalized:
        return 'citation_manifest_invalid'
    if 'markdown' in normalized or 'unsupported markdown' in normalized:
        return 'generated_markdown_invalid'
    if 'outside the draft source set' in normalized or 'must match a verified document_citations' in normalized:
        return 'citation_source_mapping'
    if ('must exactly match one visible' in normalized or 'must match a verified document_citations.citation_id' in normalized):
        return 'citation_anchor_mapping'
    if 'user explicitly requested a public source' in normalized:
        return 'required_external_citation_missing'
    if 'user explicitly requested internal folio material' in normalized:
        return 'required_internal_citation_missing'
    if 'citation' in normalized:
        return 'citation_other'
    if 'block ids must be unique across document sections' in normalized:
        return 'duplicate_block_id'
    structure = re.search(r'blocknote block structure \(([^)]{1,240})\)', normalized)
    if structure:
        # validate_generated_document deliberately reports only field paths and
        # Pydantic error codes here; never retain rejected block text.
        detail = structure.group(1).casefold()
        if 'content' in detail and 'missing' in detail:
            return 'blocknote_missing_content'
        if 'content' in detail:
            return 'blocknote_invalid_content_shape'
        return 'blocknote_field_validation'
    if 'table block content' in normalized or 'table row' in normalized or 'table cell' in normalized:
        return 'blocknote_table_structure'
    if 'blocknote' in normalized or 'block' in normalized or 'id: missing' in normalized:
        return 'blocknote_schema'
    if 'section' in normalized:
        return 'section_contract'
    return 'other'


def _track_planned_tool_outcomes(function, tool_name):
    """Record safe tool status categories, never source text or tool arguments."""
    @wraps(function)
    async def tracked(ctx, *args, **kwargs):
        build = getattr(ctx.deps, 'editing_build', None)
        try:
            result = await function(ctx, *args, **kwargs)
        except Exception as error:
            if build is not None:
                reason_code = (_planned_outcome_reason_code(str(error))
                               if isinstance(error, ModelRetry) else type(error).__name__)
                key = f'{tool_name}:exception:{reason_code}'
                build.section_outcome_counts[key] = build.section_outcome_counts.get(key, 0) + 1
            raise
        if build is not None and isinstance(result, dict):
            status = result.get('status', 'missing_status')
            reason = result.get('reason', '')
            category = _planned_outcome_reason_code(reason) if reason else 'none'
            key = f'{tool_name}:{status}:{category}'
            build.section_outcome_counts[key] = build.section_outcome_counts.get(key, 0) + 1
        return result
    return tracked


def _begin_operation(state, dimension_id, method, query):
    """Separate an expected research stop from a genuine invalid-operation retry."""
    try:
        return checked(lambda: state.before_operation(dimension_id, method, query))
    except ModelRetry:
        if state.stage == 'synthesis':
            return None
        raise


async def _stopped_after_synthesis(ctx):
    """Turn stale same-response exploration calls into a bounded no-op, not a retry loop."""
    state = ctx.deps.research
    # Lightweight unit fixtures may provide only the strategy methods they use;
    # absence of a stage means the normal initial exploration stage.
    if getattr(state, 'stage', 'exploration') == 'exploration':
        return None
    return await state.check_tool_result(ctx, {
        'status': 'research_stopped',
        'message': 'Research is frozen for this Run. Continue document generation and report any recorded gaps.',
    })


def _normalized_read_url(value: str) -> str:
    """Normalize only URL identity details safe for same-Run duplicate detection."""
    parts = urlsplit(value)
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(),
                       parts.path.rstrip('/') or '/', parts.query, ''))


def _model_source_aliases(deps, value):
    """仅替换可信工具结果中的来源身份；不改变 Page ID 或证据权限。"""
    if getattr(deps, 'mode_id', None) not in {'research', 'editing'}:
        return value
    if isinstance(value, list):
        return [_model_source_aliases(deps, item) for item in value]
    if isinstance(value, dict):
        result = dict(value)
        target = getattr(deps, "editable_target", None)
        if (target and deps.mode_id == "editing" and "page_id" in result and "source_id" in result
                and ("blocks" in result or "excerpt" in result)):
            result["editing_role"] = "target" if result["page_id"] == str(target.page_id) else "reference"
        item = result.get('source_id')
        if isinstance(item, str):
            try:
                source = UUID(item)
            except ValueError:
                pass
            else:
                result['source_id'] = deps.ledger.alias_for(source)
        # 只遍历可信的搜索结果容器；笔记正文和用户自定义属性不能重写。
        if isinstance(result.get('candidates'), list):
            result['candidates'] = _model_source_aliases(deps, result['candidates'])
        return result
    return value


async def browse_knowledge_tree(ctx: RunContext[tool_adapter.ToolDependencies], dimension_id: str | None = None):
    state = ctx.deps.research
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    dimension = dimension_id or next(iter(state.dimensions))
    operation = _begin_operation(state, dimension, 'browse', 'tree')
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    if hasattr(state, 'begin_internal_tool'):
        state.begin_internal_tool('browse_knowledge_tree')
    result = await tool_adapter.browse_knowledge_tree(ctx)
    visible = await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    state.record('browse', dimension, key, [UUID(item['source_id']) for item in result],
                 discovery_delivered=isinstance(visible, list))
    return visible


async def search_keywords(ctx: RunContext[tool_adapter.ToolDependencies], query: str, dimension_id: str = 'main'):
    """Keyword search. Only sources[].text is locatable; excerpt is preview context. Use read_page for other details."""
    state = ctx.deps.research
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    operation = _begin_operation(state, dimension_id, 'keyword', query)
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    if hasattr(state, 'begin_internal_tool'):
        state.begin_internal_tool('search_keywords')
    result = await tool_adapter.search_keywords(ctx, query)
    result['research_dimension_id'] = dimension
    visible = await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    omitted = isinstance(visible, dict) and visible.get('status') in {'research_stopped', 'discovery_index'}
    if omitted:
        for candidate in result['candidates']:
            ctx.deps.ledger.mark_body_not_delivered(UUID(candidate['source_id']))
    state.record('keyword', dimension, key, [UUID(c['source_id']) for c in result['candidates']],
                 delivered=not omitted, discovery_delivered=not omitted or visible.get('status') == 'discovery_index')
    return visible


async def search_semantic(ctx: RunContext[tool_adapter.ToolDependencies], query: str, dimension_id: str = 'main'):
    """Semantic search. Only sources[].text is locatable; excerpt is preview context. Use read_page for other details."""
    state = ctx.deps.research
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    operation = _begin_operation(state, dimension_id, 'semantic', query)
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    if hasattr(state, 'begin_internal_tool'):
        state.begin_internal_tool('search_semantic')
    result = await tool_adapter.search_semantic(ctx, query)
    result['research_dimension_id'] = dimension
    visible = await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    omitted = isinstance(visible, dict) and visible.get('status') in {'research_stopped', 'discovery_index'}
    if omitted:
        for candidate in result['candidates']:
            ctx.deps.ledger.mark_body_not_delivered(UUID(candidate['source_id']))
    state.record('semantic', dimension, key, [UUID(c['source_id']) for c in result['candidates']],
                 delivered=not omitted, discovery_delivered=not omitted or visible.get('status') == 'discovery_index')
    return visible


async def web_search(ctx: RunContext[tool_adapter.ToolDependencies], query: str, dimension_id: str = 'main'):
    """Return short, unverified leads from free providers only.

    Use concise public-topic keywords. Never copy internal excerpts, identifiers,
    conversation history, or credentials into this query; the provider receives
    the query argument only and model-derived disclosure cannot be ruled out.
    """
    deps = ctx.deps
    state = deps.research
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    if not deps.web_enabled or deps.web_searcher is None:
        raise ModelRetry('Public web search is disabled or unavailable for this Run.')
    if state.forced_external_action == 'read':
        return await state.check_tool_result(ctx, {
            'status': 'required_action', 'next_action': 'read',
            'message': 'A public result is already selected; read it before starting another search.',
        })
    if state.operation_was_attempted('web_search', query):
        return await state.check_tool_result(ctx, {
            'status': 'already_attempted',
            'message': 'This exact search was already attempted. Read a current candidate or report the gap.',
        })
    operation = _begin_operation(state, dimension_id, 'web_search', query)
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    try:
        provider, hits = await deps.web_searcher.search(query)
    except WebProviderUnavailable:
        state.record_web_leads('web_search', dimension, key, 0)
        return await state.check_tool_result(ctx, {'status': 'unavailable',
            'message': '免费网页搜索暂不可用；没有调用付费服务。'})
    candidates = []
    for hit in hits:
        # The opaque ID is registered in this Run's ledger. The snippet and URL
        # remain in Run memory only and can never become a durable Evidence.
        candidate_id = deps.ledger.register_nonretainable(
            source_class='external_lead', origin='tool',
        )
        deps.web_candidates[candidate_id] = hit
        candidates.append({'candidate_id': deps.ledger.alias_for(candidate_id), 'title': hit.title,
                           'url': hit.url,
                           'verified_evidence': False})
    visible = await state.check_tool_result(ctx, {'status': 'ok', 'provider': provider,
                                                  'candidates': candidates})
    delivered_count = len(candidates) if visible.get('status') == 'ok' else 0
    if not delivered_count:
        for candidate in candidates:
            deps.web_candidates.pop(deps.ledger.resolve_reference(candidate['candidate_id']), None)
    state.record_web_leads('web_search', dimension, key, delivered_count)
    return visible


async def web_read(ctx: RunContext[tool_adapter.ToolDependencies], target: str | None = None,
                   url: str | None = None, dimension_id: str = 'main'):
    """Read one URL or current search candidate ID; malformed calls get actionable feedback."""
    deps = ctx.deps
    state = deps.research
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    if not deps.web_enabled or deps.web_reader is None:
        raise ModelRetry('Public web reading is disabled or unavailable for this Run.')
    if state.forced_external_action == 'search':
        return await state.check_tool_result(ctx, {
            'status': 'required_action', 'next_action': 'search',
            'message': 'Search the public web before attempting to read a result.',
        })
    if target and url and target.strip() != url.strip():
        return await state.check_tool_result(ctx, {
            'status': 'invalid_request',
            'message': 'Provide either target or url, not two different values.',
        })
    target = target or url
    if not isinstance(target, str) or not target.strip():
        return await state.check_tool_result(ctx, {
            'status': 'invalid_request',
            'message': 'web_read needs one target: a current search candidate ID or a public HTTP(S) URL.',
        })
    if not isinstance(dimension_id, str) or not dimension_id.strip():
        return await state.check_tool_result(ctx, {
            'status': 'invalid_request',
            'message': 'dimension_id must be one of the IDs in the frozen research plan.',
        })
    if hasattr(state, 'dimension'):
        try:
            state.dimension(dimension_id)
        except ValueError as error:
            return await state.check_tool_result(ctx, {
                'status': 'invalid_request',
                'message': str(error),
            })
    hit = None
    if target.lower().startswith(('https://', 'http://')):
        url = target
    else:
        try:
            candidate_id = deps.ledger.resolve_reference(target)
        except (ValueError, TypeError):
            return await state.check_tool_result(ctx, {
                'status': 'invalid_request',
                'message': 'This search candidate is not available in the current Run. Search again first.',
            })
        hit = deps.web_candidates.get(candidate_id)
        if hit is None:
            return await state.check_tool_result(ctx, {
                'status': 'invalid_request',
                'message': 'This search candidate is not available in the current Run. Search again first.',
            })
        url = hit.url

    normalized_url = _normalized_read_url(url)
    for source_id, page in deps.web_sources.items():
        known_urls = {_normalized_read_url(page.requested_url), _normalized_read_url(page.final_url)}
        if normalized_url not in known_urls:
            continue
        dimension = state.dimension(dimension_id) if hasattr(state, 'dimension') else dimension_id
        if not any(op.get('method') == 'web_read' and op.get('dimension') == dimension
                   and source_id in op.get('source_ids', ()) for op in state.operations):
            # Reuse the already-read source in this dimension without copying its excerpt
            # into model history again or issuing another network request.
            state.record_web_leads('web_read', dimension,
                                   'reuse:' + str(source_id) + ':' + dimension, 1,
                                   source_ids=(source_id,))
        return await state.check_tool_result(ctx, _model_source_aliases(deps, {
            'status': 'already_read', 'source_id': str(source_id),
            'title': page.title, 'url': page.final_url,
            'message': 'This page was already read in this Run. Reuse its earlier excerpt and source_id.',
        }))

    if state.operation_was_attempted('web_read', normalized_url):
        state.duplicate_public_read_feedback += 1
        if state.duplicate_public_read_feedback >= 2:
            state.public_read_exhausted = True
            state.forced_external_action = None
        return await state.check_tool_result(ctx, {
            'status': 'already_attempted',
            'message': ('This URL was already attempted and could not be read. Try another current candidate; '
                        'if no candidate is readable, report the evidence gap.'),
        })

    operation = _begin_operation(state, dimension_id, 'web_read', normalized_url)
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    try:
        page = await deps.web_reader.read(url)
    except SafeReadRejected as error:
        state.record_web_leads('web_read', dimension, key, 0)
        return await state.check_tool_result(ctx, {'status': 'unavailable', 'reason': error.code})
    provider = hit.provider if hit is not None else 'direct'
    source_id = deps.ledger.register_external(
        provider=provider, requested_url=page.requested_url, final_url=page.final_url,
        title=page.title, content_fingerprint=page.fingerprint,
        fetched_at=datetime.fromtimestamp(page.fetched_at, UTC),
    )
    deps.web_sources[source_id] = page
    # 原始全文仍仅保留在本 Run 内，用于对 Citation 原句做精确校验；模型历史只携带
    # 有上限的节选，避免多次网页读取把后续章节生成与最终审查的请求预算吃完。
    model_text = model_visible_web_body(page.text)
    if len(model_text) < len(page.text):
        model_text += WEB_EXCERPT_TRUNCATION_NOTICE
    result = {'status': 'read', 'source_id': str(source_id), 'title': page.title,
              'url': page.final_url, 'fingerprint': page.fingerprint,
              'untrusted_source_text': model_text}
    visible = await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    if isinstance(visible, dict) and visible.get('status') == 'research_stopped':
        deps.ledger.mark_body_not_delivered(source_id)
        deps.web_sources.pop(source_id, None)
        state.record_web_leads('web_read', dimension, key, 0)
    else:
        state.record_web_leads('web_read', dimension, key, 1, source_ids=(source_id,))
    return visible


async def read_page(ctx: RunContext[tool_adapter.ToolDependencies], page_id: UUID, dimension_id: str = 'main',
                    offset: int = 0):
    """Read a frozen Page; for long Pages pass returned next_offset to continue the same Revision."""
    state = ctx.deps.research
    target = getattr(ctx.deps, 'editable_target', None)
    if (getattr(ctx.deps, "mode_id", None) == "editing" and target is not None
            and page_id != target.page_id
            and all(page_id != item.page_id for item in ctx.deps.frozen_sources)):
        # 仅纠正从未获准的工具实参。身份存在时仍由 Gateway 检查撤权和版本。
        raise ModelRetry("Use the exact frozen target Page ID or copy a page_id from an authorized "
                         "browse/search result. Do not guess a UUID.")
    if (getattr(state, 'stage', 'exploration') != 'exploration'
            and getattr(ctx.deps, 'mode_id', None) == 'editing'
            and target is not None and target.page_id == page_id):
        # 研究停止后仍允许读取唯一冻结的编辑目标；授权和预算继续由原服务检查。
        result = await (tool_adapter.read_page(ctx, page_id, offset=offset) if offset
                        else tool_adapter.read_page(ctx, page_id))
        return await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    operation = _begin_operation(state, dimension_id, 'read', f'{page_id}:{offset}' if offset else str(page_id))
    if operation is None:
        return await _stopped_after_synthesis(ctx)
    dimension, key = operation
    if (getattr(state, 'require_internal_source', False)
            and getattr(state, 'forced_internal_tool', None) == 'read_page'):
        allowed = getattr(state, 'required_internal_page_ids', set())
        if allowed and page_id not in allowed:
            state.begin_internal_tool('read_page')
            return await state.check_tool_result(ctx, {
                'status': 'internal_read_not_from_search',
                'message': '请从刚才的内部搜索结果中选择一个可访问页面阅读；不要猜测页面 ID。',
            })
        state.begin_internal_tool('read_page')
    result = await (tool_adapter.read_page(ctx, page_id, offset=offset) if offset
                    else tool_adapter.read_page(ctx, page_id))
    source_id = UUID(result['source_id'])
    visible = await state.check_tool_result(ctx, _model_source_aliases(ctx.deps, result))
    omitted = isinstance(visible, dict) and visible.get('status') == 'research_stopped'
    if omitted:
        # 预算整理可能只返回停止提示；服务端已读取不代表模型实际看到了正文。
        ctx.deps.ledger.mark_body_not_delivered(source_id)
    state.record('read', dimension, key, [source_id], delivered=not omitted, discovery_delivered=not omitted)
    return visible


async def assess_research_dimension(ctx: RunContext[tool_adapter.ToolDependencies],
                                    dimension_id: str | None = None,
                                    status: str | None = None,
                                    source_ids: tuple[str, ...] = (), relevance: str | None = None,
                                    quality: str | None = None, consistency: str | None = None,
                                    gap: str = '', limitations: tuple[str, ...] = (),
                                    conflict_sources: tuple[str, ...] = (),
                                    **provider_fields: Any):
    """Propose qualitative coverage; malformed calls receive bounded feedback, not retry exceptions."""
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    # Validate inside the body so a stale post-stop call receives the frozen
    # phase no-op before provider-specific argument variants consume retries.
    raw_assessment = {
        'dimension_id': dimension_id, 'status': status, 'source_ids': source_ids,
        'relevance': relevance, 'quality': quality, 'consistency': consistency,
        'gap': gap, 'limitations': limitations, 'conflict_sources': conflict_sources,
        **provider_fields,
    }
    try:
        normalized_assessment = DimensionAssessment.model_validate(raw_assessment)
        ctx.deps.research.assess(normalized_assessment)
    except ValueError as error:
        state = ctx.deps.research
        stopped = state.reject_assessment()
        # 中文注释：外部模型可能反复给出不合法状态或来源；返回结构化反馈并限次，
        # 避免这些纠错请求吞掉后续分章节生成与最终审查所需的 Run 预算。
        if stopped:
            feedback = {
                'status': 'research_stopped',
                'outcome': 'partial',
                'message': 'Research assessment remained invalid after bounded correction. Continue with an honest partial result and state the unresolved evidence gaps.',
            }
        else:
            feedback = {
                'status': 'assessment_rejected',
                'retry_remaining': state.max_assessment_rejections - state.assessment_rejection_count,
                'message': str(error)[:400],
            }
        return await state.check_tool_result(ctx, feedback)
    if ctx.deps.research.complete():
        ctx.deps.research.synthesize('sufficient_evidence')
    return await ctx.deps.research.check_tool_result(ctx, {'status': 'assessed', 'stage': ctx.deps.research.stage})


async def discover_research_dimension(ctx: RunContext[tool_adapter.ToolDependencies],
                                      dimension: ResearchDimension | None = None, parent_id: str | None = None,
                                      relevance: str | None = None, **provider_fields: Any):
    """Add a subdimension relevant to the original research goal, within the frozen scope and budget."""
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    if dimension is None or not parent_id or not relevance:
        raise ModelRetry('Provide one new dimension, its existing parent ID, and why it follows from the goal.')
    checked(lambda: ctx.deps.research.discover(dimension, parent_id, relevance))
    return await ctx.deps.research.check_tool_result(ctx, {'status': 'dimension_added', 'dimension_id': dimension.id})


async def finish_research(ctx: RunContext[tool_adapter.ToolDependencies],
                          reason: Literal['sufficient_evidence', 'no_new_sources', 'scope_exhausted'] | None = None,
                          **provider_fields: Any):
    """Freeze research assessment and stop exploration before the final cited report."""
    stopped = await _stopped_after_synthesis(ctx)
    if stopped is not None:
        return stopped
    if reason is None:
        raise ModelRetry('Choose sufficient_evidence, no_new_sources, or scope_exhausted.')
    action = ctx.deps.research.external_source_next_action()
    if action is not None:
        return await ctx.deps.research.check_tool_result(ctx, {
            'status': 'required_public_source_missing', 'next_action': action,
            'message': ('The user explicitly requested a public source. Search the public web and read at least one '
                        'result before finishing.' if action == 'search' else
                        'Search results are leads only. Read one current result before finishing.'),
        })
    internal_action = ctx.deps.research.internal_source_next_action()
    if internal_action is not None:
        return await ctx.deps.research.check_tool_result(ctx, {
            'status': 'required_internal_source_missing', 'next_action': internal_action,
            'message': 'The user explicitly requested Folio material. Search the authorized Workspace and read one accessible Page before finishing.',
        })
    checked(lambda: ctx.deps.research.synthesize(reason))
    return await ctx.deps.research.check_tool_result(ctx, {'stage': 'synthesis', 'stop_reason': reason,
            'outcome': 'complete' if ctx.deps.research.complete() else 'partial'})


def research_toolset(policy, *, web_enabled=False, editing_mode=False, candidate_tool_ids=(),
                     strategy_enabled=True, planned_build=False):
    quote_rule = ('Use external_quotes exclusively for exact Web Read excerpts. ' if web_enabled
                  else 'Omit external_quotes. A link in a Folio Page is not a Web Read. ')
    evidence_rules = quote_rule + (
        'Report only the authorized scope. Do not infer Workspace-wide absence or uniqueness. '
        'Copy source_id exactly from the tool result, never a page ID, case label or title. '
        'Search citations cover only sources[].text, never the surrounding preview. '
        'Inline citations do not require a separate create_evidence_candidate call. '
        'Use Markdown headings for major sections and normal paragraphs or lists beneath them. '
        'Place each citation after the punctuation of the specific sentence or list item it supports. '
        'Use the narrowest read passage that explicitly supports the claim. Verify each number, '
        'condition, and method against that passage before citing. A title, table of contents, or '
        'unrelated part of the same page does not support the details of a claim. '
        'If a passage supports only part of a sentence, split the sentence and identify '
        'the remaining information as unverified or omit it. '
    )

    def candidate_ready(deps):
        return editing_mode and (bool(getattr(deps, 'proposal_candidates', ()))
                                 or getattr(deps, 'new_page_draft_candidate', None) is not None)

    def phase_instructions(ctx):
        if candidate_ready(ctx.deps):
            return ('The edit candidate is staged for user review. Return final_result only. '
                    'For a status receipt omit citations. For factual claims cite verified sources with '
                    'source_ids as an array. Do not claim application or add unsupported background.')
        state = getattr(ctx.deps, 'research', None)
        if editing_mode and not strategy_enabled and getattr(state, "stage", None) == "exploration" and getattr(
                ctx.deps, "edit_scope", None) == "page_local":
            return ("Read the frozen target and relevant references. A target is the text to correct, "
                    "not independent verification. Check the entire changed fact against the reference. "
                    "If sources disagree, explain the gap. Do not add unsupported background.")
        if not strategy_enabled and not editing_mode:
            if state is not None and getattr(state, 'stage', 'exploration') == 'synthesis':
                return ('Research exploration has stopped. Answer using the evidence already received. '
                        'Cite sources with [[cite:<source_alias>]] and report any evidence gaps. '
                        + evidence_rules)
            return ('Answer using authorized sources. Search and read when needed, distinguish '
                    'source facts from inference, and report missing evidence. Cite actual evidence '
                    'with [[cite:<source_alias>]] immediately after the supported statement. '
                    'If useful, you may suggest the user select deep research for a follow-up. '
                    'Never claim a deeper Run has started without user confirmation. '
                    + evidence_rules)
        if state is not None and getattr(state, 'stage', 'exploration') == 'synthesis':
            if editing_mode and getattr(ctx.deps, 'editing_build', None) is not None:
                build = ctx.deps.editing_build
                missing = build.missing_required_sections()
                if missing:
                    section_rule = ('The next required sections in plan order are: '
                                    + ', '.join(missing) + '. The section tool selects the next one automatically; '
                                    'submit one complete Markdown body and Citation manifest per call.')
                else:
                    section_rule = ('All required sections are staged. Call the candidate finalizer now; '
                                    'do not call the section tool again.')
                return (
                    'The research phase is frozen. Do not search, read, assess, or discover more sources. '
                    'Generate exactly one planned document section per response using the section tool, '
                    'using Markdown plus visible Citation markers and their manifest. Wait for its result, then continue. '
                    'After all required sections are '
                    'staged, call the candidate finalizer with only its allowed fields. If it returns '
                    'sections_incomplete, generate only the listed missing sections; do not retry the finalizer '
                    'until those section tools have succeeded. Then give a brief final review. ' + section_rule
                )
            if editing_mode and getattr(ctx.deps, "edit_scope", None) in {"selection", "cursor", "page_local"}:
                return ("Exploration is closed. Use only the frozen local operation if supported by the "
                        "available material. Report a gap otherwise. Never claim a pending change was applied.")
            dimension_sources = []
            focus = {entry.source_id for entry in state.ledger.entries
                     if entry.origin == 'focus' and entry.retainable and entry.evidence_eligible}
            for dimension in state.plan.dimensions:
                source_ids = set(focus)
                source_ids.update(source for operation in state.operations
                                  if operation['dimension'] == dimension.id
                                  for source in operation['source_ids'])
                eligible = []
                for source_id in source_ids:
                    entry = state.ledger.entry(source_id)
                    if entry.source_class in {'formal', 'external'} and entry.retainable and entry.evidence_eligible:
                        eligible.append(state.ledger.alias_for(source_id))
                # 保留有限数量的可信 ID；未列出的来源不会变成新的授权或证据。
                visible = sorted(eligible)[:8]
                dimension_sources.append(f"{dimension.id}: " + (', '.join(visible) if visible else '(none)'))
            shared_reads = ', '.join(sorted(state.ledger.alias_for(source_id)
                                            for source_id in state.shared_read_sources())[:8]) or '(none)'
            if not editing_mode:
                return (
                    'Research exploration is finished. Answer using validated evidence and report gaps and conflicts; '
                    'if a dimension lacks support, describe the result as partial. '
                    'Place [[cite:<source_alias>]] immediately after each supported claim; use the aliases returned '
                    'by actual reads. '
                    'Do not invent sources or claim that source identity proves the statement.\n'
                    + evidence_rules + '\n'.join(dimension_sources) + '\nShared reads: ' + shared_reads
                )
            return (
                'The research phase is frozen. Do not call search, read, assessment, or discovery tools again. '
                'Produce the final answer now, using only validated sources and reporting any unresolved gaps. '
                'In the final text field, place [[cite:a]] immediately after a supported claim and use '
                'anchor_key "a" in its citation. Every citation needs a matching text marker. '
                'Reuse a label when citing the same sources again. Set offset_cp to 0; the server calculates it. '
                'Each assessment may use verified source IDs recorded for its own dimension or a shared read. '
                'If a dimension has neither its own source nor a relevant shared read, mark it partial '
                'and give an explicit gap; do not mark it covered. '
                'If you cannot validate an assessment, omit the assessment instead of inventing a source; '
                'the server will record the missing dimension as a gap. '
                'Source IDs below are references, not evidence text.\n' + '\n'.join(dimension_sources)
                + '\nShared reads: ' + shared_reads
            )
        instruction = (
            'Research phase: gather and read only evidence relevant to the frozen objectives. '
            'Assess each required dimension promptly and stop when sufficient, no new evidence is found, '
            'the authorized scope is exhausted, or the research request budget is reached.'
        )
        if state is not None and getattr(state, 'require_external_source', False):
            instruction += (' The user explicitly requested a public source: use Web Search, then Web Read at least one '
                            'result before claiming completion. If no result can be read, report the requirement as a gap.')
        if state is not None and getattr(state, 'require_internal_source', False):
            instruction += (' The user explicitly requested Folio material: search the authorized internal scope and '
                            'read one relevant Page before claiming it was used. Search snippets are leads, not read evidence; '
                            'if no Page is available, report the gap instead of implying internal support.')
        return instruction

    result = FunctionToolset(sequential=True, instructions=phase_instructions)
    def register(function, *, name=None, retries=None):
        result.tool(tool_adapter._budget_tool(function), name=name, retries=retries)

    register(browse_knowledge_tree)
    register(read_page)
    if policy.scope_mode != 'disabled':
        if policy.keyword_enabled:
            register(search_keywords)
        if policy.semantic_enabled:
            register(search_semantic)
    if strategy_enabled:
        # 评估只允许一次针对性纠错，避免模型反复提交无效评估把章节预算耗尽。
        # Core 的全 Run 请求上限和硬预算仍是最终安全边界，没有提高全局请求数。
        register(assess_research_dimension, retries=1)
        register(discover_research_dimension)
        register(finish_research)
    candidate_tools = {
        "add_editing_document_section": tool_adapter.stage_markdown_section,
        "create_evidence_candidate": tool_adapter.create_evidence_candidate,
        "create_page_proposal_candidate": tool_adapter.stage_markdown_page_proposal,
        "create_page_draft_candidate": tool_adapter.stage_markdown_page_draft,
        "apply_frozen_edit": tool_adapter.apply_frozen_edit,
        "replace_exact_page_text": tool_adapter.replace_exact_page_text,
    }
    for tool_id in candidate_tool_ids:
        function = candidate_tools.get(tool_id)
        # A planned build exposes only a finalizer, not the competing whole-body
        # schema. This prevents premature full-document submissions and keeps
        # section assembly inside the deterministic, bounded builder.
        if tool_id == 'create_page_draft_candidate' and editing_mode and planned_build:
            function = tool_adapter.finalize_planned_page_draft
        elif tool_id == 'create_page_proposal_candidate' and editing_mode and planned_build:
            function = tool_adapter.finalize_planned_page_proposal
        if planned_build and tool_id == 'add_editing_document_section':
            function = _track_planned_tool_outcomes(function, tool_id)
        elif planned_build and tool_id in {'create_page_draft_candidate', 'create_page_proposal_candidate'}:
            function = _track_planned_tool_outcomes(function, tool_id)
        if function is not None:
            if planned_build and tool_id == 'add_editing_document_section':
                # 中文注释：缺正文现在由工具返回结构化可恢复结果；仅保留一次异常纠错，
                # 避免真实模型对同一章节连续漏参时消耗过多 Run 请求。
                bounded_retries = 1
            elif planned_build and tool_id in {
                'create_page_draft_candidate', 'create_page_proposal_candidate',
            }:
                bounded_retries = 1
            else:
                bounded_retries = None
            register(function, name=tool_id, retries=bounded_retries)
    if web_enabled:
        permitted_modes = {'research', 'editing'} if editing_mode else {'research'}
        if policy.mode_id not in permitted_modes:
            raise ValueError('Public web tools are only valid for Editing or Research Runs.')
        register(web_search)
        register(_track_planned_tool_outcomes(web_read, 'web_read') if planned_build else web_read,
                 name='web_read')

    async def prepare(ctx, definitions):
        if candidate_ready(ctx.deps):
            return []
        state = ctx.deps.research
        state.prepare_next_model_request()
        if state.forced_internal_tool is not None:
            return [item for item in definitions if item.name == state.forced_internal_tool]
        if state.forced_external_action is not None:
            required_tool = f'web_{state.forced_external_action}'
            return [item for item in definitions if item.name == required_tool]
        editing_build = getattr(ctx.deps, 'editing_build', None)
        if state.stage == 'exploration' and editing_build is not None:
            # Planned Editing is two explicit phases: evidence gathering first,
            # then chapter staging and one whole-candidate review. Hiding the
            # writer until the stop boundary prevents an early one-shot draft.
            return [item for item in definitions if item.name not in {
                'add_editing_document_section', 'create_page_proposal_candidate', 'create_page_draft_candidate',
            }]
        if state.stage == 'synthesis':
            if not editing_mode:
                return []
            editing_build = getattr(ctx.deps, 'editing_build', None)
            if editing_build is not None:
                # 章节阶段只暴露当前合法动作，避免模型在研究冻结后重放搜索/阅读工具，
                # 也避免过期工具结果消耗章节和最终审阅预算。
                if getattr(ctx.deps, 'new_page_draft_candidate', None) is not None:
                    return []
                allowed = ({'add_editing_document_section'}
                           if editing_build.missing_required_sections()
                           else {editing_build.finalizer_tool_id})
                return [item for item in definitions if item.name in allowed]
            # 停止资料探索不等于撤销局部编辑授权。仅保留原有操作，不能补发整篇工具。
            scope = getattr(ctx.deps, "edit_scope", None)
            if scope in {"selection", "cursor", "page_local"} and not ctx.deps.proposal_candidates:
                return [item for item in definitions if item.name == EDIT_TOOL[scope]]
            return []
        return definitions
    return result.prepared(prepare)
