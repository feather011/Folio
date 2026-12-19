"""Pydantic AI Core construction; domain persistence is handled elsewhere."""

import asyncio
from contextlib import asynccontextmanager, suppress
from functools import partial
import time

from pydantic_ai import Agent, CancellationToken, UsageLimits, ModelRetry, TextOutput

from ..context_domain import SearchPolicy
from .request_budget import (
    MAX_RUN_MODEL_REQUESTS, BudgetedModel, CompleteRequestCounter, DeepSeekResponsesCounter, RequestBudget,
    protected_tool_names_for_mode,
)
from ..run_tool_gateway import RunToolGateway
from .tool_adapter import ToolDependencies, build_toolset


def model_retry_limit(*, research_answer: bool, planned_editing: bool) -> int:
    """Keep corrections bounded while allowing structured Research/Editing repair."""
    return 3 if research_answer or planned_editing else 1


def curator_model_settings(settings, *, deepseek: bool):
    """Reserve the bounded response for actionable tool calls and the final answer."""
    result = dict(settings or {})
    if deepseek:
        result["openai_reasoning_effort"] = "none"
    return result


def validate_planned_editing_output(deps: ToolDependencies, answer, *, allow_unstarted=True):
    """章节构建未形成完整候选时，在提交事务前交由模型有限次纠正。"""
    build = deps.editing_build
    if build is None or (allow_unstarted and not build.sections):
        return answer
    if build.missing_required_sections():
        raise ModelRetry("Stage every required document section before returning the final answer.")
    if deps.new_page_draft_candidate is None and not deps.proposal_candidates:
        raise ModelRetry("Create the complete, source-verified document candidate before returning the final answer.")
    return answer


def validate_explicit_public_source_run(deps: ToolDependencies, answer):
    """Do not let a structured final answer bypass a requested source/research step."""
    research = deps.research
    if research is None or not research.require_external_source:
        return answer
    # 普通研究没有维度评估和 finish 工具；仍须通过下方的真实网页读取检查。
    # 深度研究与章节式编辑保持原有的完整研究阶段约束。
    if research.stage != "synthesis" and (deps.allow_research_strategy or deps.editing_build is not None):
        raise ModelRetry(
            "The requested public-source research is not finished. Search and read a public result, "
            "assess the evidence, and call finish_research before returning the final answer."
        )
    next_action = research.external_source_next_action()
    if next_action is not None:
        raise ModelRetry(
            "The user explicitly requested a public source. Perform the missing Web Search or Web Read "
            "before returning the final answer."
        )
    return validate_planned_editing_output(deps, answer, allow_unstarted=False)


def validate_explicit_internal_source_run(deps: ToolDependencies, answer):
    """Prevent a direct structured answer from bypassing requested Folio reading."""
    research = deps.research
    if research is None or not research.require_internal_source:
        return answer
    if research.internal_source_next_action() is not None:
        raise ModelRetry(
            "The user explicitly requested Folio material. Search the authorized internal scope and read a returned Page "
            "before answering. If the search tools are exhausted or disabled, state the evidence gap honestly."
        )
    if not research.has_verified_internal_source and not research.internal_source_exhausted:
        raise ModelRetry(
            "No internal source has been verified yet. Read an authorized search result or report that the requested "
            "internal material is unavailable."
        )
    return answer


class CoreRun:
    def __init__(self, model, *, policy: SearchPolicy, deps: ToolDependencies,
                 counter: CompleteRequestCounter | None, budget: RequestBudget,
                 allow_candidates: bool = False, candidate_tool_ids: tuple[str, ...] = (), output_type=str,
                 history_groups=(), max_model_requests: int = MAX_RUN_MODEL_REQUESTS,
                 max_tool_calls: int = 20):
        self.deps = deps
        self.runtime_events: asyncio.Queue = asyncio.Queue(maxsize=512)
        self.request_budget = budget
        deps.resource_accounting_enabled = isinstance(deps.gateway, RunToolGateway)
        # 每个 Run 独占计数器回调，避免并发请求串到账本。
        from copy import copy
        from .request_budget import OpenAIResponsesCounter
        if deps.resource_accounting_enabled and isinstance(counter, OpenAIResponsesCounter):
            counter = copy(counter)
            async def before_remote_count():
                return await asyncio.to_thread(
                    deps.gateway.runs.reserve_count_request,
                    deps.actor, deps.context_id, deps.session_id, deps.run_id, fence=deps.fence,
                    max_requests=deps.max_model_requests * 8, max_input_tokens=budget.max_total_tokens,
                )

            async def after_remote_count(identity, actual):
                await asyncio.to_thread(
                    deps.gateway.runs.settle_count_request,
                    deps.actor, deps.context_id, deps.session_id, deps.run_id,
                    fence=deps.fence, identity=identity, actual=actual,
                )

            counter.before_remote_count = before_remote_count
            counter.after_remote_count = after_remote_count
        deps.max_model_requests = (deps.research.max_model_requests
                                   if deps.editing_build is not None and deps.research is not None
                                   else max_model_requests)
        deps.max_tool_calls = max_tool_calls
        deps.max_input_tokens = budget.max_total_tokens
        self.cancellation = CancellationToken()
        self.heartbeat_seconds = 10.0
        self.fence_lost = False

        async def preflight():
            await asyncio.to_thread(
                deps.gateway.revalidate_sources, deps.actor, deps.context_id,
                deps.session_id, deps.run_id, fence=deps.fence, ledger=deps.ledger,
            )

        self.preflight = preflight
        settings_transform = None
        if getattr(deps.research, "planned_section_output_tokens", None) is not None:
            deps.research.planned_editing_build = deps.editing_build
            settings_transform = partial(
                deps.research.model_settings_for_request,
                deepseek=isinstance(counter, DeepSeekResponsesCounter),
            )
        elif deps.validate_research_answer and isinstance(counter, DeepSeekResponsesCounter):
            def research_settings(settings):
                # 综合阶段要输出结构化报告；避免隐藏推理耗尽既定输出上限。
                result = dict(settings)
                if deps.research is not None and deps.research.stage == 'synthesis':
                    result['openai_reasoning_effort'] = 'none'
                return result
            settings_transform = research_settings
        elif deps.mode_id == "curator" and isinstance(counter, DeepSeekResponsesCounter):
            # 与 Editing 的文档输出阶段一致，为工具调用及最终结果保留输出预算。
            settings_transform = partial(curator_model_settings, deepseek=True)

        def diagnostic_context():
            research = deps.research
            if research is None:
                return {"run_id": str(deps.run_id), "stage": "execution", "purpose": "agent_request"}
            build = deps.editing_build
            stage = research.stage
            purpose = "research_exploration" if stage == "exploration" else "research_synthesis"
            if build is not None and stage == "synthesis":
                if build.candidate_staged:
                    purpose = "final_review"
                elif build.missing_required_sections():
                    purpose = "planned_section_generation"
                else:
                    purpose = "candidate_assembly"
            return {
                "run_id": str(deps.run_id), "stage": stage, "purpose": purpose,
                "max_model_requests": research.max_model_requests,
                "model_requests_used": research.request_count,
                "model_requests_remaining": max(0, research.max_model_requests - research.request_count),
                "max_request_tokens": budget.max_total_tokens,
                "remaining_seconds": max(0, round(research.deadline - time.monotonic(), 1)),
            }

        last_input = 0
        finish_curator = False

        async def request_guard(count, request_budget, **kwargs):
            nonlocal last_input
            last_input = count
            from ..run_service import RunResourceLimitExceeded
            output_reservation_id = kwargs.pop("output_reservation_id", None)
            output_reserve_tokens = kwargs.pop("output_reserve_tokens", 0)
            if deps.research:
                deps.research.before_model_request(count, request_budget, **kwargs)
            if deps.resource_accounting_enabled:
                try:
                    await asyncio.to_thread(
                        deps.gateway.runs.consume_usage, deps.actor, deps.context_id, deps.session_id, deps.run_id,
                        fence=deps.fence, model_requests=1, estimated_input_tokens=count,
                        reserved_output_tokens=output_reserve_tokens,
                        output_reservation_id=output_reservation_id,
                        max_model_requests=deps.max_model_requests,
                        max_tool_calls=max_tool_calls,
                        max_input_tokens=request_budget.max_total_tokens,
                    )
                except RunResourceLimitExceeded as error:
                    from .request_budget import RequestBudgetExceeded
                    raise RequestBudgetExceeded(str(error)) from None
            if deps.curator_coverage is not None:
                # 预算和来源预检均通过后，才从最终实际请求中确认交付。
                deps.curator_coverage.observe(kwargs['messages'])

        async def settle_output(reservation_id, actual_output_tokens):
            nonlocal finish_curator
            if not deps.resource_accounting_enabled:
                return
            usage = await asyncio.to_thread(
                deps.gateway.runs.settle_model_output, deps.actor, deps.context_id, deps.session_id, deps.run_id,
                fence=deps.fence, output_reservation_id=reservation_id,
                reserved_output_tokens=budget.reserve_output_tokens,
                actual_output_tokens=actual_output_tokens,
            )
            # 持久化账本包含准备、纠错和未释放预留。软停止只是预测，真正派发仍走原子扣账。
            spent = usage['estimated_input_tokens'] + usage['output_tokens'] + usage['reserved_output_tokens']
            room = budget.max_total_tokens - budget.reserve_output_tokens - budget.safety_margin_tokens - spent
            if deps.research is not None:
                deps.research.settled_tokens = spent
                if room <= 2 * last_input:
                    deps.research.final_request_due = True
            finish_curator = room <= 2 * last_input or usage['model_requests'] >= deps.max_model_requests - 1

        def observe_diagnostic(record):
            event = record.get("event") if isinstance(record, dict) else None
            if event not in {"request_recovery_scheduled", "request_recovery_completed"}:
                return
            attempt = record.get("recovery_attempt")
            if type(attempt) is not int or attempt < 1 or attempt > 2:
                return
            try:
                self.runtime_events.put_nowait({
                    "type": "run-recovering" if event == "request_recovery_scheduled" else "run-recovery-completed",
                    "attempt": attempt,
                })
            except asyncio.QueueFull:
                # UI progress is best-effort; it must never alter a bounded model recovery.
                return

        guarded = BudgetedModel(model, counter, budget, preflight=preflight,
                               history_groups=history_groups, history_ledger=deps.ledger,
                               request_guard=request_guard if (
                                   deps.resource_accounting_enabled or deps.research or deps.curator_coverage
                               ) else None,
                               soft_context_target=(deps.research.soft_context_target
                                                    if deps.research and deps.mode_id == 'research' else None),
                               protected_tool_names=protected_tool_names_for_mode(deps.mode_id),
                               settings_transform=settings_transform,
                               diagnostic_context=diagnostic_context,
                               diagnostic_observer=observe_diagnostic,
                               usage_settler=settle_output,
                               messages_transform=(deps.research.compact_model_messages
                                   if getattr(deps.research, "planned_section_output_tokens", None) is not None
                                   else None),
                               defer_messages_transform=deps.editing_build is not None)
        if budget.reserve_output_tokens <= 0:
            raise ValueError("A positive output-token reservation is required for a Run.")
        if deps.research is not None:
            from .research_tools import research_toolset
            toolset = research_toolset(policy, web_enabled=deps.web_enabled,
                                       editing_mode=deps.mode_id == "editing",
                                       candidate_tool_ids=deps.candidate_tool_ids,
                                       strategy_enabled=deps.allow_research_strategy,
                                       planned_build=deps.editing_build is not None)
        else:
            toolset = build_toolset(
                policy, allow_candidates=allow_candidates, candidate_tool_ids=candidate_tool_ids,
                curator_enabled=any(name in deps.capability_ids for name in ("inspect_knowledge", "compare_pages",
                                                                             "recommend_organization",
                                                                             "stage_curation_plan")),
            )
        if deps.mode_id == 'curator':
            async def prepare_curator(ctx, definitions):
                return [] if finish_curator else definitions
            toolset = toolset.prepared(prepare_curator)
        if deps.mode_id == 'editing':
            async def prepare_editing(ctx, definitions):
                # 完整候选已暂存后只允许最终说明，避免重复创建触发纠错耗尽。
                if deps.proposal_candidates or deps.new_page_draft_candidate is not None:
                    return []
                return definitions
            toolset = toolset.prepared(prepare_editing)
        # Research assessments may need a few schema/provenance corrections. Keep
        # retries inside Core's native tool/output protocol and within the existing
        # per-Run request limit; other modes retain Core's previous retry allowance.
        research_retries = model_retry_limit(
            research_answer=deps.validate_research_answer,
            planned_editing=deps.editing_build is not None,
        )
        from .final_output import (CuratorAnswer, InternalResearchAnswer, MissingVerifiedCitation,
                                   ResearchInlineAnswer, StructuredAnswer,
                                   allows_uncited_research_gap, finish_curator_answer,
                                   resolve_answer_citations, resolve_inline_research_answer)
        from .research_strategy import ResearchAnswer

        def curator_output(text: str) -> CuratorAnswer:
            try:
                answer = finish_curator_answer(
                    text, deps.curation_plan_candidate, deps.ledger, deps.curator_recommendations,
                )
                resolve_answer_citations(answer, deps.ledger)
            except ValueError:
                raise ModelRetry("For analysis, put [[cite:<source_id>]] after each finding using verified Page "
                                 "content read in this Run. If there is no supported recommendation, return "
                                 "NO_RECOMMENDATIONS or INSUFFICIENT_MATERIAL.") from None
            return answer

        curator = deps.mode_id == "curator"
        model_output = output_type
        if output_type is ResearchInlineAnswer and not deps.web_enabled:
            model_output = InternalResearchAnswer
        self.agent = Agent(guarded, deps_type=ToolDependencies,
                           toolsets=[toolset],
                           output_type=TextOutput(curator_output) if curator else model_output,
                           retries=research_retries,
                           model_settings={"max_tokens": budget.reserve_output_tokens})
        # 只有有章节计划的 Editing Run 使用有限扩展；简单任务仍保持原硬上限。
        request_limit = deps.max_model_requests
        self.limits = UsageLimits(request_limit=request_limit, tool_calls_limit=max_tool_calls)
        if output_type is ResearchInlineAnswer:
            def citation_hint():
                examples = ' '.join(f'[[cite:{alias}]]' for alias in deps.ledger.evidence_aliases()[-6:])
                return (' Recent internal markers (verify the passage before using): ' + examples
                        if examples else ' No eligible internal passage yet.')

            @self.agent.output_validator
            def validate_inline_research(ctx, answer):
                try:
                    resolved = resolve_inline_research_answer(answer, ctx.deps.ledger, ctx.deps.web_sources)
                except ValueError:
                    message = ('Use external_quotes only for actual Web Read excerpts. '
                               if deps.web_enabled else 'Omit external_quotes. ')
                    raise ModelRetry(message + 'Use only eligible inline aliases from this Run.'
                                     + citation_hint()) from None
                if ctx.deps.validate_research_answer:
                    # resolved 已通过模型结构、来源资格和摘录校验；保留服务端算出的 Unicode 偏移，
                    # 避免 ResearchAnswerCitation 的模型输入归零规则再次覆盖已验证位置。
                    deep_answer = ResearchAnswer.model_construct(
                        text=resolved.text, citations=resolved.citations,
                        outcome='complete' if ctx.deps.research.complete() else 'partial',
                        assessments=(), gaps=(), conflicts=(),
                    )
                    try:
                        resolved = ctx.deps.research.validate_output(deep_answer)
                    except ValueError as error:
                        raise ModelRetry(str(error)) from None
                if (ctx.deps.retain_research_answer and not resolved.citations
                        and any(source.source_class == "formal" for source in ctx.deps.ledger.entries)
                        and not allows_uncited_research_gap(resolved, ctx.deps.research)):
                    raise ModelRetry(
                        "This answer uses Folio material. Add inline citations with eligible source aliases. "
                        "If you have only search metadata, read the relevant page first." + citation_hint()
                    ) from MissingVerifiedCitation()
                return resolved
        # ResearchAnswer 继承 StructuredAnswer，必须在模型输出阶段执行同一来源校验，
        # 才能让模型在事务提交前修正无效引用。
        if not curator and isinstance(output_type, type) and issubclass(output_type, StructuredAnswer):
            @self.agent.output_validator
            def validate_citation_sources(ctx, answer):
                from .final_output import resolve_answer_source_aliases
                if isinstance(answer, ResearchAnswer):
                    from .final_output import normalize_research_citation_markers, resolve_research_source_aliases
                    try:
                        answer = resolve_research_source_aliases(answer, ctx.deps.ledger)
                    except ValueError:
                        raise ModelRetry('Use only source identities returned by this Run.') from None
                    try:
                        answer = normalize_research_citation_markers(answer)
                    except ValueError:
                        raise ModelRetry('In the text field, add [[cite:a]] after a supported claim and '
                                         'use anchor_key "a" in its citation; repeat for every citation. '
                                         'Markers must be outside code and match citation anchor_key values.') from None
                else:
                    try:
                        answer = resolve_answer_source_aliases(answer, ctx.deps.ledger)
                    except ValueError:
                        raise ModelRetry('Use only source identities returned by this Run.') from None
                try:
                    resolve_answer_citations(answer, ctx.deps.ledger, ctx.deps.web_sources)
                except ValueError as error:
                    # 在事务提交前反馈，允许模型改用本轮正文读取返回的来源；不放宽来源校验。
                    if str(error) == 'External quote identities must exactly match cited external sources.':
                        raise ModelRetry(
                            'For internal citations, external_quotes must be empty for formal sources. '
                            'Only cite external quotes for matching external sources read in this Run.'
                        ) from None
                    raise ModelRetry(
                        "A citation is not supported by an eligible source from this Run. "
                        "Use source IDs from actual Page reads or verified Web reads, and cite exact web quotes."
                    ) from None
                return answer
        if deps.validate_research_answer and output_type is not ResearchInlineAnswer:
            @self.agent.output_validator
            def validate(ctx, answer):
                try:
                    return deps.research.validate_output(answer)
                except ValueError as error:
                    raise ModelRetry(str(error)) from None

        if deps.editing_build is not None:
            @self.agent.output_validator
            def validate_planned_editing(ctx, answer):
                return validate_planned_editing_output(ctx.deps, answer)

        if deps.research is not None and deps.research.require_internal_source:
            @self.agent.output_validator
            def validate_requested_internal_source(ctx, answer):
                return validate_explicit_internal_source_run(ctx.deps, answer)

        if deps.research is not None and deps.research.require_external_source:
            @self.agent.output_validator
            def validate_requested_public_source(ctx, answer):
                return validate_explicit_public_source_run(ctx.deps, answer)

    async def run(self, prompt: str):
        async with self.heartbeat_scope():
            return await self.agent.run(prompt, deps=self.deps, usage_limits=self.limits,
                                        cancellation_token=self.cancellation)

    @asynccontextmanager
    async def heartbeat_scope(self):
        async def maintain():
            while True:
                await asyncio.sleep(self.heartbeat_seconds)
                try:
                    valid = await asyncio.to_thread(
                        self.deps.gateway.runs.heartbeat, self.deps.actor, self.deps.context_id,
                        self.deps.session_id, self.deps.run_id, fence=self.deps.fence,
                    )
                except Exception:
                    valid = False
                if not valid:
                    try:
                        status = await asyncio.to_thread(
                            self.deps.gateway.runs.status, self.deps.actor, self.deps.context_id,
                            self.deps.session_id, self.deps.run_id,
                        )
                        self.fence_lost = not status.cancel_requested
                    except Exception:
                        self.fence_lost = True
                    self.cancel()
                    return

        task = asyncio.create_task(maintain())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def cancel(self):
        self.cancellation.cancel()
