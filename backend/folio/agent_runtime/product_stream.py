"""Transient Core events; a completion event follows the durable commit only."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from traceback import extract_tb
from uuid import UUID

from pydantic import ValidationError
from pydantic_ai import AgentRunResultEvent
from pydantic_ai.exceptions import OutputTokenLimitExceeded, RunCancelled, RunTimedOut, UsageLimitExceeded
from pydantic_ai.messages import FunctionToolCallEvent, FunctionToolResultEvent, PartDeltaEvent, TextPartDelta

from .contracts import make_event
from .core_adapter import CoreRun
from .diagnostics import emit_execution_diagnostic
from .final_output import MissingVerifiedCitation, StructuredAnswer
from .stream import encode_event
from .tool_registry import BASE_TOOLS, CANDIDATE_TOOLS, CURATOR_TOOLS, SEARCH_TOOLS, WEB_TOOLS

logger = logging.getLogger(__name__)
_MODEL_EVENTS_DONE = object()


@dataclass(frozen=True)
class _RecoveryNotice:
    type: str
    attempt: int


FAILURE_MESSAGES = {
    "citation_missing": "回答缺少可验证的引用，未能保存。",
    "context_budget": "资料与对话内容超出本次上下文预算，请缩小资料范围或拆分任务后重试。",
    "output_limit": "模型输出不完整，任务未完成；请缩小任务范围后重试。",
    "call_limit": "本次运行达到调用次数限制，任务未完成；请缩小范围后重试。",
    "cost_limit": "本次运行达到费用预留上限，任务未完成。请检查预算后重新发起。",
    "timed_out": "Agent 运行超时，请重试。",
    "provider_quota": "模型服务额度不足，本次任务未完成。请检查账户额度后重试。",
    "provider_rate_limit": "模型服务正在限流，本次任务未完成。请稍后重试。",
    "provider_authentication": "模型服务凭证不可用，本次任务未完成。请检查本机配置。",
    "provider_unavailable": "模型服务暂时不可用或请求超时，本次任务未完成。请稍后重试。",
    "provider_request": "模型服务拒绝了本次请求，请检查模型配置。",
    "source_unavailable": "本次运行所用的资料或版本已不可用。",
    "authorization_revoked": "本次运行的资料访问权限不可用。",
    "orphaned": "本次运行的执行进程已中断。",
    "output_invalid": "模型未能生成符合要求的回答。",
    "commit_failed": "答案或产物未能保存。",
    "unknown": "Agent 运行中断，请重试。",
}


def safe_failure_code(error: BaseException, *, committing=False) -> str:
    """Return a fixed diagnostic code. Never send exception or provider text to the browser."""
    from pydantic_ai.exceptions import UnexpectedModelBehavior
    from ..session_service import SessionSourceUnavailable
    from ..source_access import SourceUnavailable
    from .request_budget import RequestBudgetExceeded, RequestBudgetUnavailable, _safe_diagnostic_error_category
    cause = error
    for _ in range(6):
        if isinstance(cause, MissingVerifiedCitation):
            return "citation_missing"
        if cause.__cause__ is None:
            break
        cause = cause.__cause__
    if isinstance(error, RequestBudgetExceeded):
        if 'cost limit' in str(error).lower():
            return "cost_limit"
        return "context_budget"
    if isinstance(error, OutputTokenLimitExceeded):
        return "output_limit"
    if isinstance(error, UsageLimitExceeded):
        return "call_limit"
    if isinstance(error, RunTimedOut):
        return "timed_out"
    if isinstance(error, (SourceUnavailable, SessionSourceUnavailable)):
        return "source_unavailable"
    category = _safe_diagnostic_error_category(error)
    if category in {"provider_quota", "provider_rate_limit", "provider_authentication"}:
        return category
    if category == "provider_request_error":
        return "provider_request"
    if category == "authorization":
        return "authorization_revoked"
    if isinstance(error, RequestBudgetUnavailable) or category in {"provider_server_error", "provider_http_error", "timeout"}:
        return "provider_unavailable"
    if isinstance(error, (UnexpectedModelBehavior, ValidationError)) and not committing:
        return "output_invalid"
    return "commit_failed" if committing else "unknown"


def safe_failure_message(error: BaseException) -> str:
    return FAILURE_MESSAGES[safe_failure_code(error)]

_SAFE_VALIDATION_FIELDS = frozenset({
    "section_id", "dimension_id", "markdown", "citation_manifest", "marker",
    "blocks", "id", "type", "props", "content", "children",
    "source_ids", "source_id", "document_citations", "citation_id", "external_quotes",
    "quote", "title", "document_title", "citation_ids", "citation_id", "cells", "rows",
    "headerRows", "language", "text", "styles", "displayLabel", "documentCitationId",
})

_ALLOWED_NAMES = frozenset((*BASE_TOOLS, *CANDIDATE_TOOLS, *CURATOR_TOOLS, *SEARCH_TOOLS.values(), *WEB_TOOLS,
                          'assess_research_dimension', 'discover_research_dimension', 'finish_research',
                          'add_editing_document_section'))


def _safe_failure_validation_summary(error: BaseException) -> str:
    """Log only schema field paths and error types, never rejected model arguments."""
    cause: BaseException | None = error
    for _ in range(4):
        if isinstance(cause, ValidationError):
            issues = cause.errors(include_input=False, include_context=False, include_url=False)
            safe_items = []
            for issue in issues[:4]:
                parts = []
                for item in issue.get("loc", ()):
                    if isinstance(item, int):
                        parts.append(str(item))
                    elif isinstance(item, str) and item in _SAFE_VALIDATION_FIELDS:
                        parts.append(item)
                    else:
                        parts.append("?")
                safe_items.append(f"{'.'.join(parts) or 'document'}:{issue.get('type', 'invalid')}")
            return "validation=" + ",".join(safe_items)
        cause = cause.__cause__ if cause is not None else None
    return f"cause={type(cause).__name__}" if cause is not None else "cause=none"


def _safe_retry_reason_category(outcome: str | None, status: str | None) -> str | None:
    """Classify correction loops without persisting model or tool error text."""
    if outcome == "retried":
        return "model_requested_retry"
    if outcome == "failed":
        return "tool_execution_failed"
    if outcome == "denied":
        return "tool_denied"
    if outcome == "interrupted":
        return "tool_interrupted"
    return {
        "section_rejected": "section_validation_rejected",
        "section_content_missing": "section_content_missing",
        "required_external_citation_missing": "external_citation_missing",
        "required_internal_citation_missing": "internal_citation_missing",
        "unavailable": "tool_unavailable",
    }.get(status)


async def _interleave_recovery_events(model_events, recovery_events):
    """在模型流等待期间转发有界重试状态，不持有数据库事务。"""
    model_queue: asyncio.Queue = asyncio.Queue(maxsize=8)

    async def pump_model_events():
        try:
            async for item in model_events:
                await model_queue.put(("event", item))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            await model_queue.put(("error", error))
        finally:
            await model_queue.put(("done", _MODEL_EVENTS_DONE))

    pump = asyncio.create_task(pump_model_events())
    next_model = asyncio.create_task(model_queue.get())
    next_recovery = asyncio.create_task(recovery_events.get())
    try:
        while True:
            done, _ = await asyncio.wait((next_model, next_recovery), return_when=asyncio.FIRST_COMPLETED)
            # Recovery status precedes a just-returned model event when both become ready together.
            if next_recovery in done:
                record = next_recovery.result()
                yield _RecoveryNotice(record["type"], record["attempt"])
                next_recovery = asyncio.create_task(recovery_events.get())
            if next_model in done:
                kind, value = next_model.result()
                if kind == "error":
                    raise value
                if kind == "done":
                    return
                yield value
                next_model = asyncio.create_task(model_queue.get())
    finally:
        for task in (next_model, next_recovery, pump):
            if not task.done():
                task.cancel()
        await asyncio.gather(next_model, next_recovery, pump, return_exceptions=True)


async def stream_product_run(
    core: CoreRun,
    prompt: str,
    run_id: UUID,
    *,
    commit_result: Callable[[object], Awaitable[None]],
    fail_run: Callable[[], Awaitable[None]],
    record_failure: Callable[[str, str], Awaitable[None]] | None = None,
    cancel_run: Callable[[], Awaitable[None]],
    persisted_status: Callable[[], Awaitable[str]],
    instructions: str | None = None,
    message_history: tuple[object, ...] = (),
) -> AsyncIterator[str]:
    sequence = 0
    call_ids: dict[str, str] = {}
    ignored_call_ids: set[str] = set()
    text_ids: dict[tuple[str, int], str] = {}
    call_names: dict[str, str] = {}
    buffered_web_text: list[tuple[str, str]] | None = None
    merged_events = None
    failure_stage = "execution"

    def frame(kind, **payload):
        nonlocal sequence
        sequence += 1
        return encode_event(make_event(run_id, sequence, kind, **payload))

    def partial_receipt_frames():
        # 该回执不包含模型结论；候选本身已在带权限复核的事务内保存。
        yield frame("text-delta", item_id="partial-receipt",
                    delta="运行未完整完成；已保留通过校验的待审核产物，正式知识库尚未修改。请检查会话产物。")
        yield frame("run-partial")

    try:
        async with (core.heartbeat_scope(), core.agent.run_stream_events(
                prompt, deps=core.deps, usage_limits=core.limits, cancellation_token=core.cancellation,
                instructions=instructions, message_history=message_history,
            ) as events):
            recovery_events = getattr(core, "runtime_events", None)
            if recovery_events is None:
                recovery_events = asyncio.Queue()
            merged_events = _interleave_recovery_events(events, recovery_events)
            async for event in merged_events:
                if isinstance(event, _RecoveryNotice):
                    await core.preflight()
                    yield frame(event.type, attempt=event.attempt)
                    continue
                research = core.deps.research
                if research is not None:
                    while research.events:
                        await core.preflight()
                        yield frame('research-progress', **research.events.pop(0))
                if isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    # Curator 文本经过引用转换和权威回执生成，只发布已提交的最终结果。
                    if getattr(core.deps, "mode_id", None) == "curator":
                        continue
                    if event.delta.content_delta:
                        await core.preflight()
                        key = (str(event.origin), event.index)
                        item_id = text_ids.setdefault(key, f"text-{len(text_ids) + 1}")
                        if buffered_web_text is not None:
                            buffered_web_text.append((item_id, event.delta.content_delta))
                        else:
                            yield frame("text-delta", item_id=item_id, delta=event.delta.content_delta)
                elif isinstance(event, FunctionToolCallEvent):
                    await core.preflight()
                    part = event.part
                    if part.tool_name not in _ALLOWED_NAMES:
                        ignored_call_ids.add(part.tool_call_id)
                        continue
                    call_names[part.tool_call_id] = part.tool_name
                    emit_execution_diagnostic({
                        "kind": "tool", "event": "tool_started", "run_id": str(run_id),
                        "request_index": getattr(research, "request_count", None),
                        "stage": getattr(research, "stage", "execution"), "tool": part.tool_name,
                    })
                    call_id = call_ids.setdefault(part.tool_call_id, f"call-{len(call_ids) + 1}")
                    yield frame("tool-started", call_id=call_id, name=part.tool_name, args={})
                elif isinstance(event, FunctionToolResultEvent):
                    await core.preflight()
                    if event.part.tool_call_id in ignored_call_ids:
                        continue
                    call_id = call_ids.get(event.part.tool_call_id)
                    if call_id is None:
                        raise ValueError("Tool result has no matching call.")
                    returned_content = getattr(event.part, "content", None)
                    retry_requested = (type(event.part).__name__ == "RetryPromptPart"
                                       or isinstance(returned_content, list)
                                       and any(type(item).__name__ == "RetryPromptPart"
                                               for item in returned_content))
                    returned_status = (returned_content.get("status")
                                       if isinstance(returned_content, dict) else None)
                    tool_outcome = getattr(event.part, "outcome", None)
                    if tool_outcome in {"failed", "denied", "interrupted", "retried"}:
                        returned_status = tool_outcome
                    elif not isinstance(returned_status, str) or not re.fullmatch(r"[a-z0-9_]{1,48}", returned_status):
                        returned_status = "retry_requested" if retry_requested else "returned"
                    result_record = {
                        "kind": "tool", "event": "tool_result", "run_id": str(run_id),
                        "request_index": getattr(research, "request_count", None),
                        "stage": getattr(research, "stage", "execution"),
                        "tool": call_names.get(event.part.tool_call_id, "unknown"),
                        "result": returned_status,
                    }
                    if tool_outcome in {"failed", "denied", "interrupted", "retried"}:
                        result_record["error_category"] = tool_outcome
                    retry_reason = _safe_retry_reason_category(tool_outcome, returned_status)
                    if retry_reason is not None:
                        result_record["retry_reason_category"] = retry_reason
                    emit_execution_diagnostic(result_record)
                    if call_names.get(event.part.tool_call_id) == "web_read":
                        # From this point onward model text can repeat the fetched
                        # page. Buffer deltas until the complete answer is checked
                        # and durably committed; otherwise an echoed body could
                        # escape before the history retention guard runs.
                        buffered_web_text = []
                    safe_result = {"status": "completed"}
                    tool_name = call_names.get(event.part.tool_call_id)
                    if tool_name == "read_page" and isinstance(returned_content, dict):
                        # 只暴露已授权页面的标题和身份，不复制完整正文或内部提示。
                        safe_result["read_summary"] = {key: returned_content[key] for key in
                            ("page_id", "title_snapshot", "revision_number", "truncated") if key in returned_content}
                    elif tool_name in {"search_keywords", "search_semantic"} and isinstance(returned_content, dict):
                        candidates = returned_content.get("candidates")
                        if isinstance(candidates, list):
                            safe_result["search_summary"] = [{key: item[key] for key in ("page_id", "title") if key in item}
                                for item in candidates[:10] if isinstance(item, dict)]
                            safe_result["search_truncated"] = returned_content.get("truncated") is True
                    if (call_names.get(event.part.tool_call_id) == "inspect_knowledge"
                            and isinstance(returned_content, dict)):
                        # The inspection result contains only rule summaries and scoped
                        # Page/Revision identities. Unlike arbitrary tool output, this
                        # bounded payload is the user's read-only health report.
                        safe_result["inspection"] = {
                            key: returned_content[key] for key in (
                                "coverage", "findings", "omitted_finding_count", "scope_page_count",
                            ) if key in returned_content
                        }
                    elif (call_names.get(event.part.tool_call_id) == "recommend_organization"
                          and isinstance(returned_content, dict)
                          and returned_content.get("status") == "recommendation_staged"
                          and isinstance(returned_content.get("recommendation"), dict)):
                        # Only forward the server-validated recommendation contract;
                        # never echo arbitrary model arguments or raw tool output.
                        safe_result["recommendation"] = returned_content["recommendation"]
                    elif (call_names.get(event.part.tool_call_id) == "compare_pages"
                          and isinstance(returned_content, dict)
                          and isinstance(returned_content.get("pages"), list)):
                        safe_result["comparison"] = {"pages": [
                            {key: page[key] for key in (
                                "page_id", "revision_id", "revision_number", "title", "path", "excerpt", "source_id",
                            ) if key in page}
                            for page in returned_content["pages"] if isinstance(page, dict)
                        ]}
                    elif (call_names.get(event.part.tool_call_id) == "stage_curation_plan"
                          and isinstance(returned_content, dict)
                          and returned_content.get("status") == "plan_staged_for_owner_review"):
                        safe_result["curation_plan"] = {
                            "plan_id": returned_content.get("plan_id"),
                            "action_count": returned_content.get("action_count"),
                        }
                    yield frame("tool-completed", call_id=call_id, result=safe_result)
                elif isinstance(event, AgentRunResultEvent):
                    await core.preflight()
                    if core.deps.research is not None:
                        logger.info("Agent model request count run_id=%s count=%d",
                                    run_id, core.deps.research.request_count)
                    answer_text = getattr(event.result.output, "text", "")
                    if buffered_web_text is not None and _contains_full_web_body(
                        answer_text, core.deps.web_sources.values(),
                    ):
                        raise ValueError("The generated response repeats a complete external page body.")
                    failure_stage = "commit"
                    await commit_result(event.result)
                    status = await persisted_status()
                    if status != "succeeded":
                        raise RuntimeError("Run was not durably committed.")
                    if buffered_web_text is not None:
                        for item_id, delta in buffered_web_text:
                            yield frame("text-delta", item_id=item_id, delta=delta)
                    if isinstance(event.result.output, StructuredAnswer) and answer_text:
                        # 最终答复在事务提交后发布，避免失败时把未保存结果展示成已完成。
                        yield frame("text-delta", item_id="final-answer", delta=answer_text)
                    yield frame("run-completed")
                    return
    except (asyncio.CancelledError, GeneratorExit):
        core.cancel()
        await asyncio.shield(cancel_run())
        raise
    except RunTimedOut:
        if record_failure is not None:
            await record_failure("timed_out", failure_stage)
        else:
            await fail_run()
        status = await persisted_status()
        if status == "succeeded":
            yield frame("run-completed")
        elif status == "partial":
            for receipt_frame in partial_receipt_frames():
                yield receipt_frame
        elif status == "failed":
            yield frame("run-failed", message=FAILURE_MESSAGES["timed_out"],
                        failure_code="timed_out", failure_stage=failure_stage)
    except RunCancelled:
        if core.fence_lost:
            try:
                await fail_run()
            except Exception:
                pass
        else:
            await cancel_run()
        status = await persisted_status()
        if status == "succeeded":
            yield frame("run-completed")
        elif status == "partial":
            for receipt_frame in partial_receipt_frames():
                yield receipt_frame
        elif status == "cancelled":
            yield frame("run-cancelled")
    except Exception as error:
        # Keep useful failure location without logging exception text, prompts,
        # provider payloads, tool results, or other potentially sensitive data.
        frames = extract_tb(error.__traceback__)[-6:]
        location = " > ".join(f"{frame.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frame.lineno}:{frame.name}"
                              for frame in frames)
        request_count = getattr(core.deps.research, "request_count", None)
        editing_build = getattr(core.deps, "editing_build", None)
        section_outcomes = getattr(editing_build, "section_outcome_counts", None)
        safe_error_name = getattr(error, "name", None) if isinstance(error, AttributeError) else None
        logger.warning("Agent execution failed (%s:%s) at %s (model_requests=%s section_outcomes=%s %s)",
                       type(error).__name__, safe_error_name or "unclassified",
                       location,
                       request_count if request_count is not None else "unknown",
                       section_outcomes or {}, _safe_failure_validation_summary(error))
        code = safe_failure_code(error, committing=failure_stage == "commit")
        if failure_stage == "execution" and code in {"citation_missing", "output_invalid", "output_limit"}:
            failure_stage = "output"
        try:
            if record_failure is not None:
                await record_failure(code, failure_stage)
            else:
                await fail_run()
        except Exception:
            # A lost response or a failure handler error must not overwrite a
            # success that the database already committed.
            pass
        status = await persisted_status()
        emit_execution_diagnostic({
            "kind": "run_failure", "event": "exception", "run_id": str(run_id),
            "error_type": type(error).__name__,
            "stage": getattr(core.deps.research, "stage", "execution"),
            "validation": _safe_failure_validation_summary(error),
            "frames": [{"file": f.filename.replace(chr(92), '/').rsplit('/', 1)[-1],
                        "line": f.lineno, "function": f.name} for f in frames],
            "transaction_status": status,
        })
        if status == "succeeded":
            yield frame("run-completed")
        elif status == "partial":
            for receipt_frame in partial_receipt_frames():
                yield receipt_frame
        elif status == "cancelled":
            yield frame("run-cancelled")
        elif status == "failed":
            yield frame("run-failed", message=FAILURE_MESSAGES[code],
                        failure_code=code, failure_stage=failure_stage)
    finally:
        if merged_events is not None:
            await merged_events.aclose()


def _contains_full_web_body(answer: str, pages) -> bool:
    """Catch verbatim full-page echoes before any buffered answer reaches clients."""
    normalized_answer = " ".join(answer.split()).casefold()
    if not normalized_answer:
        return False
    for page in pages:
        body = getattr(page, "text", "")
        normalized_body = " ".join(body.split()).casefold()
        if normalized_body and len(normalized_body) >= 256 and normalized_body in normalized_answer:
            return True
    return False
