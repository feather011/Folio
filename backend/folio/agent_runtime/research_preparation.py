"""Authorized bounded planning and admission without a durable preparation workflow."""

import asyncio
from copy import copy
from hashlib import sha256
import json
from threading import BoundedSemaphore

from pydantic_ai import Agent, UsageLimits
from ..run_service import AdmissionResult
from .request_budget import BudgetedModel, MAX_RUN_MODEL_REQUESTS
from .research_plans import (
    PlanStore, PlanUnavailable, PlanningDecision, ResearchPlan, basis_digest, classify_intent,
)


class ResearchPreparation:
    def __init__(self, runtime):
        self.runtime = runtime
        self.store = PlanStore()
        self.slots = BoundedSemaphore(2)

    def take_plan(self, run_id):
        with self.store.lock:
            for entry in self.store.entries.values():
                if entry.run_id == run_id:
                    # 直达任务仍可复用计划预览的授权/幂等记录，但不应伪装成研究规划任务。
                    return entry.plan if entry.intent == 'plan' else None
        return None

    def capture(self, actor, context_id, session_id, mentions=(), editable_target_page_id=None, editable_anchor=None, edit_scope=None):
        basis, frozen, history_version = self.runtime.runs.preparation_basis(
            actor, context_id, session_id, mentions=mentions,
            editable_target_page_id=editable_target_page_id, editable_anchor=editable_anchor, edit_scope=edit_scope,
        )
        return basis, frozen, basis_digest(basis, history_version)

    async def prepare(self, actor, context_id, session_id, prompt, *, preference=None, mentions=(),
                      editable_target_page_id=None, editable_anchor=None, edit_scope=None):
        basis, _, digest = await asyncio.to_thread(
            self.capture, actor, context_id, session_id, mentions, editable_target_page_id, editable_anchor, edit_scope,
        )
        if basis.mode not in {'research', 'editing'}:
            return {'decision': 'direct', 'handle': None}
        # Research 默认直接执行；仅由用户主动选择计划才进入深度研究准备。
        intent = preference or ('direct' if basis.mode == 'research' else classify_intent(prompt))
        # 单个冻结片段不能分章生成。保留显式规划和复杂意图，普通局部修改无需额外模型分类。
        if (basis.mode == 'editing' and basis.edit_scope in {'page_local', 'selection', 'cursor'}
                and intent == 'classify'):
            intent = 'direct'
        fallback = {}
        if intent == 'direct':
            plan = ResearchPlan(goal=prompt[:1000], dimensions=({'id': 'main', 'objective': prompt[:300]},))
        else:
            if not self.slots.acquire(blocking=False):
                raise PlanUnavailable('计划准备繁忙，请稍后重试。')
            try:
                async def preflight():
                    _, _, current = await asyncio.to_thread(
                        self.capture, actor, context_id, session_id, mentions, editable_target_page_id,
                        editable_anchor, edit_scope,
                    )
                    if current != digest:
                        raise PlanUnavailable('会话依据已变化，请重新准备。')

                model = self.runtime.model_factory()
                counter = copy(self.runtime.counter_factory())
                limits = self.runtime.resource_limits
                reserved_cost = 0

                async def reserve_preparation_cost(amount):
                    nonlocal reserved_cost
                    if limits.max_cost_micros is not None and reserved_cost + amount > limits.max_cost_micros:
                        from .request_budget import RequestBudgetExceeded
                        raise RequestBudgetExceeded('Preparation cost limit reached.')
                    reserved_cost += amount

                from .request_budget import OpenAIResponsesCounter
                if isinstance(counter, OpenAIResponsesCounter):
                    async def before_count():
                        await reserve_preparation_cost(self.runtime.budget.max_total_tokens * limits.input_cost_rate)
                        return True

                    async def after_count(_identity, _actual):
                        pass  # 准备阶段保守保留完整计数预留。

                    counter.before_remote_count = before_count
                    counter.after_remote_count = after_count

                async def guard(count, budget, **_kwargs):
                    await reserve_preparation_cost(count * limits.input_cost_rate
                                                   + budget.reserve_output_tokens * limits.output_cost_rate)

                guarded = BudgetedModel(model, counter, self.runtime.budget, request_guard=guard,
                                        preflight=preflight, diagnostic_context=lambda: {
                                            "stage": "preparation",
                                            "purpose": "editing_plan_classification" if basis.mode == "editing"
                                                       else "research_plan_classification",
                                            "max_model_requests": 1,
                                            "model_requests_used": 1,
                                            "model_requests_remaining": 0,
                                            "max_request_tokens": self.runtime.budget.max_total_tokens,
                                            "remaining_seconds": None,
                                        })
                agent = Agent(guarded, output_type=PlanningDecision, retries=0,
                              model_settings={'max_tokens': self.runtime.budget.reserve_output_tokens})
                async with asyncio.timeout(20):
                    mode_instruction = (
                        'Classify this Editing document task as direct or plan. Plan complex or multi-section '
                        'document work and fact-dependent drafting; wording-only or small local edits are direct. '
                        'For a planned document, treat each dimension as one document section: follow an explicit '
                        'chapter count and titles from the request, and do not invent extra sections for format, '
                        'research, or review steps. If no outline is requested, use a small set of major sections '
                        'and group related subtopics. Produce a concise structure/coverage checklist, not document '
                        'prose or unsupported facts. '
                        if basis.mode == 'editing' else
                        'Classify this Folio-only research request as direct or plan. For an explicit plan '
                        'request return plan. Do not answer the question or introduce facts/sources. '
                    )
                    result = await agent.run(
                        mode_instruction + ('Produce 1-4 short dimensions and deliverable. Request: ' + prompt
                                            if basis.mode == 'editing' else
                                            'Produce 1-8 short dimensions and deliverable. Request: ' + prompt),
                        usage_limits=UsageLimits(request_limit=1),
                    )
                plan = result.output.plan
                intent = 'plan' if intent == 'plan' else result.output.decision
            except PlanUnavailable:
                raise
            except Exception:
                # Do not log raw prompt/provider output or silently repeat a paid request.
                if basis.mode != 'editing':
                    return {'decision': 'choose', 'handle': None,
                            'message': '计划准备未完成。可直接执行，或重新选择准备计划。'}
                # 即使规划不可用，直达也必须消费绑定本次目标版本及范围的句柄。
                intent = 'direct'
                plan = ResearchPlan(goal=prompt[:1000], dimensions=({'id': 'main', 'objective': prompt[:300]},))
                fallback = {'message': '计划准备不可用，本次将按直接编辑继续。'}
            finally:
                self.slots.release()
        handle = self.store.put(actor.owner_id, actor.workspace_id, session_id, prompt, digest, plan,
                                intent=intent)
        entry = self.store.get(handle, actor.owner_id, actor.workspace_id, session_id, prompt)
        limits = None
        if basis.mode == 'research' and intent == 'plan':
            limits = {'max_model_requests': MAX_RUN_MODEL_REQUESTS, 'max_tool_calls': 20,
                      'max_context_tokens': self.runtime.budget.max_total_tokens,
                      'output_reserve_tokens': self.runtime.budget.reserve_output_tokens}
        return {**fallback, 'decision': intent, 'handle': str(handle), 'version': entry.version,
                'expires_at': entry.expires_at, 'plan': plan.model_dump(mode='json'),
                'auto_continue': basis.mode == 'editing' and intent == 'plan', 'limits': limits}

    def admit(self, actor, context_id, session_id, submission_id, prompt, handle, *, action,
              plan=None, version=1, mentions=(), web_enabled=None, editable_target_page_id=None,
              editable_anchor=None, edit_scope=None):
        # Capture first to authorize access even for an idempotent plan replay.
        self.capture(actor, context_id, session_id, mentions, editable_target_page_id, editable_anchor, edit_scope)
        with self.store.lock:
            entry = self.store.get(handle, actor.owner_id, actor.workspace_id, session_id, prompt)
            if action not in {'confirm', 'skip', 'direct'} or entry.version != version:
                raise PlanUnavailable('计划版本或操作无效。')
            effective = plan or entry.plan
            action_digest = sha256(json.dumps({'action': action, 'plan': effective.model_dump(mode='json')},
                                             sort_keys=True).encode()).hexdigest()
            if entry.run_id is not None:
                if action_digest != entry.action_digest:
                    raise PlanUnavailable('已确认计划不能再次修改。')
                status = self.runtime.runs.status(actor, context_id, session_id, entry.run_id)
                return AdmissionResult(entry.run_id, status.status, True)

            def guard(db, basis, frozen):
                current = basis_digest(basis, self.runtime.runs.history_version_in_uow(db, session_id))
                if current != entry.basis or self.store.clock() >= entry.expires_at:
                    raise PlanUnavailable('计划依据已变化或已过期，请重新准备。')

            result = self.runtime.runs.admit(actor, context_id, session_id, submission_id,
                                             capability_ids=None, basis_guard=guard, mentions=mentions,
                                             web_enabled=web_enabled,
                                             editable_target_page_id=editable_target_page_id,
                                             editable_anchor=editable_anchor, edit_scope=edit_scope)
            if result.duplicate_submission:
                # A submission used outside this preview cannot consume it.
                raise PlanUnavailable('submission ID 已被使用，请使用新请求。')
            entry.run_id = result.run_id
            entry.admission = result
            entry.submission_id = submission_id
            entry.action_digest = action_digest
            entry.plan = effective
            return result
