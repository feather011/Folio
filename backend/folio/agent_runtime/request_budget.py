"""Fail-closed request boundary for pinned Pydantic AI Core."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import replace
from hashlib import sha256
import json
import logging
import os
import inspect
import random
from pathlib import Path
from time import perf_counter
from typing import Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from tokenizers import Tokenizer

from .diagnostics import emit_execution_diagnostic

logger = logging.getLogger(__name__)


class RequestBudgetUnavailable(Exception):
    pass


class RequestBudgetExceeded(Exception):
    pass


def _is_pre_dispatch_connect_failure(error: BaseException) -> bool:
    """Retry only connection-establishment failures; read/write failures may already be billed."""
    cause: BaseException | None = error
    for _ in range(8):
        if cause is None:
            return False
        module = type(cause).__module__
        if module.startswith(("httpx", "httpx2")) and type(cause).__name__ in {
            "ConnectError", "ConnectTimeout",
        }:
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def _connection_retry_delay(retry_index: int) -> float:
    """Small bounded jitter for the two extra pre-dispatch attempts."""
    return (0.25, 0.5)[retry_index] * random.uniform(0.8, 1.2)


def _rejected_rate_limit_delay(error, retry_index):
    """仅明确的 429 拒绝可重发。过长或无法解析的 Retry-After 交由用户稍后重试。"""
    from pydantic_ai.exceptions import ModelHTTPError, ModelRateLimitError
    if not (isinstance(error, ModelRateLimitError)
            or isinstance(error, ModelHTTPError) and error.status_code == 429):
        return None
    if getattr(error, 'in_stream', False):
        return None
    retry_after = getattr(error, 'retry_after', None)
    if retry_after is not None:
        return retry_after if isinstance(retry_after, (float, int)) and 0 <= retry_after <= 10 else None
    headers = getattr(error, 'headers', None) or {}
    if 'retry-after' in headers:
        try:
            seconds = float(headers['retry-after'])
        except (TypeError, ValueError):
            return None
        return seconds if 0 <= seconds <= 10 else None
    cause = error.__cause__
    for _ in range(6):
        response = getattr(cause, 'response', None)
        headers = getattr(response, 'headers', {})
        if 'retry-after' in headers:
            try:
                seconds = float(headers['retry-after'])
            except (TypeError, ValueError):
                return None
            return seconds if 0 <= seconds <= 10 else None
        cause = getattr(cause, '__cause__', None)
    return (2.0, 4.0)[retry_index]


def protected_tool_names_for_mode(mode_id):
    """工具结果试算与最终请求采用同一保护名单。"""
    if mode_id == 'research':
        return frozenset({'read_page', 'web_read', 'web_search', 'browse_knowledge_tree',
                          'search_keywords', 'search_semantic'})
    if mode_id == 'editing':
        return frozenset({'read_page'})
    return frozenset()


async def fit_tool_result_history(messages, counter, settings, parameters, budget, *, protected_tool_names=frozenset(),
                                  initial_count=None):
    """压缩请求副本的旧工具结果；保留调用/返回配对和最近一次结果。"""
    from pydantic_ai.messages import ModelRequest, ToolReturnPart

    current = list(messages)
    count = (await counter.count(current, settings, parameters) if initial_count is None else initial_count)
    limit = budget.max_total_tokens - budget.reserve_output_tokens - budget.safety_margin_tokens
    if type(count) is not int or count < 0:
        raise RequestBudgetUnavailable("Complete request counter returned an invalid result.")
    if count <= limit:
        return current, count
    candidates = [(i, j) for i, message in enumerate(current) if isinstance(message, ModelRequest)
                  for j, part in enumerate(message.parts) if isinstance(part, ToolReturnPart)
                  and part.tool_name not in protected_tool_names
                  and part.tool_name in {'browse_knowledge_tree', 'search_keywords', 'search_semantic',
                                         'read_page', 'inspect_knowledge', 'compare_pages'}]
    # 最近一次工具结果用于当前任务；旧正文仍可按授权重新读取。
    for index, part_index in candidates[:-1]:
        message = current[index]
        parts = list(message.parts)
        parts[part_index] = replace(parts[part_index], content={
            'status': 'omitted_from_context',
            'message': 'Earlier tool result omitted from context; reread authorized sources when needed.',
        })
        current[index] = replace(message, parts=parts)
        count = await counter.count(current, settings, parameters)
        if type(count) is not int or count < 0:
            raise RequestBudgetUnavailable('Complete request counter returned an invalid result.')
        if count <= limit:
            return current, count
    raise RequestBudgetExceeded('Complete model request exceeds the configured budget.')


async def compact_research_discovery(messages, counter, settings, parameters, target, *, initial_count=None):
    """仅压缩旧发现结果；正文和最近结果原样保留，身份索引来自原结果。"""
    from pydantic_ai.messages import ModelRequest, ToolReturnPart

    current = list(messages)
    initial = (await counter.count(current, settings, parameters) if initial_count is None else initial_count)
    if type(initial) is not int or initial < 0:
        raise RequestBudgetUnavailable('Complete request counter returned an invalid result.')
    if initial < target:
        return current, initial
    returns = [(i, j) for i, message in enumerate(current) if isinstance(message, ModelRequest)
               for j, part in enumerate(message.parts) if isinstance(part, ToolReturnPart)]
    count = initial
    attempts = 0
    for i, j in returns[:-1]:
        message = current[i]
        part = message.parts[j]
        if part.tool_name not in {'browse_knowledge_tree', 'search_keywords', 'search_semantic'}:
            continue
        value = part.content
        rows = value if isinstance(value, list) else value.get('candidates') if isinstance(value, dict) else None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            continue
        keys = ('page_id', 'source_id', 'title', 'revision_id', 'source_alias')
        index = [{key: row[key] for key in keys if key in row} for row in rows]
        if any(not row for row in index):
            continue
        if attempts >= 4:
            break
        attempts += 1
        parts = list(message.parts)
        parts[j] = replace(part, content={'status': 'discovery_index', 'sources': index,
                                         'message': 'Earlier discovery details omitted; reread authorized Pages if needed.'})
        current[i] = replace(message, parts=parts)
        count = await counter.count(current, settings, parameters)
        if type(count) is not int or count < 0:
            raise RequestBudgetUnavailable('Complete request counter returned an invalid result.')
        if count < target:
            break
    return (current, count) if count < initial else (list(messages), initial)


def _tool_content_fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8')).digest()


def _has_compactable_discovery(messages):
    from pydantic_ai.messages import ToolReturnPart
    returns = [part for message in messages for part in getattr(message, 'parts', ())
               if isinstance(part, ToolReturnPart)]
    for part in returns[:-1]:
        if part.tool_name not in {'browse_knowledge_tree', 'search_keywords', 'search_semantic'}:
            continue
        content = part.content
        rows = content if isinstance(content, list) else content.get('candidates') if isinstance(content, dict) else None
        if isinstance(rows, list) and rows and all(isinstance(row, dict) for row in rows):
            return True
    return False


# Core and ResearchState share this cap so a soft stage reserve cannot drift
# away from the hard Pydantic AI UsageLimits boundary.
MAX_RUN_MODEL_REQUESTS = 12
# Long, explicitly planned document builds get a finite ceiling for chapter
# staging and final review. Ordinary Runs retain the smaller cap above.
MAX_PLANNED_EDITING_MODEL_REQUESTS = 24
STAGED_SECTION_MARKER = ("[Earlier section content is omitted only in model context; "
                         "the complete section and citations remain stored on the server. "
                         "This is not document content and must not be submitted as a new section.]")


def compact_planned_section_history(messages):
    """Keep completed section-call protocol, but not its already-staged document body."""
    from pydantic_ai.messages import ToolReturnPart

    completed_calls = {
        part.tool_call_id
        for message in messages
        for part in getattr(message, "parts", ())
        if isinstance(part, ToolReturnPart) and part.tool_name == "add_editing_document_section"
        and isinstance(part.content, dict) and part.content.get("status") == "section_staged"
    }
    compacted = []
    for message in messages:
        if not isinstance(message, ModelResponse):
            compacted.append(message)
            continue
        parts = []
        changed = False
        for part in message.parts:
            if (isinstance(part, ToolCallPart) and part.tool_name == "add_editing_document_section"
                    and part.tool_call_id in completed_calls):
                try:
                    args = part.args_as_dict()
                except (TypeError, ValueError):
                    parts.append(part)
                    continue
                markdown = args.get("markdown") if isinstance(args, dict) else None
                if not isinstance(markdown, str):
                    parts.append(part)
                    continue
                # 已暂存章节正文只存在于 Run 内构建状态；后续请求无需重复携带
                # 完整 Markdown、来源 UUID 或 Citation 清单，避免浪费输入预算。
                parts.append(replace(part, args={
                    "markdown": STAGED_SECTION_MARKER, "citation_manifest": [],
                }))
                changed = True
            else:
                parts.append(part)
        compacted.append(replace(message, parts=parts) if changed else message)
    return compacted


class CompleteRequestCounter(Protocol):
    """Server-owned counter for complete messages, tools, framing and protocol overhead."""

    validated_model_id: str
    protocol_version: str

    async def count(self, messages, model_settings, model_request_parameters) -> int: ...


@dataclass(frozen=True)
class RequestBudget:
    max_total_tokens: int
    reserve_output_tokens: int
    safety_margin_tokens: int

    def __post_init__(self):
        if (self.max_total_tokens <= 0 or self.reserve_output_tokens < 0
                or self.safety_margin_tokens < 0
                or self.reserve_output_tokens + self.safety_margin_tokens >= self.max_total_tokens):
            raise ValueError("Invalid complete request budget.")


class OpenAIResponsesCounter:
    """Use Core 2.77.0's Responses input-token endpoint for stateless requests."""

    protocol_version = "pydantic-ai-2.77.0-responses-input-tokens"

    def __init__(self, model: OpenAIResponsesModel):
        if not isinstance(model, OpenAIResponsesModel):
            raise TypeError("A pinned Core OpenAI Responses model is required.")
        # Core's OpenAI model class is also used for OpenAI-compatible services.
        # That does not imply that the configured service implements the input-
        # token endpoint that count_tokens calls. Only the official endpoint has
        # been verified for this counter; other providers need their own counter.
        endpoint = urlsplit(str(model.client.base_url))
        if (endpoint.scheme != "https" or endpoint.hostname != "api.openai.com"
                or endpoint.port not in (None, 443)
                or endpoint.path.rstrip("/") != "/v1"
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
            raise RequestBudgetUnavailable(
                "No validated complete-request counter is available for this provider."
            )
        self.model = model
        self.validated_model_id = model.model_name

    async def count(self, messages, model_settings, model_request_parameters) -> int:
        settings = model_settings or {}
        if settings.get("openai_previous_response_id") or settings.get("openai_conversation_id"):
            raise RequestBudgetUnavailable("Remote conversation state is outside the complete-request budget.")
        if (settings.get("extra_body") or settings.get("openai_context_management")
                or settings.get("openai_native_tools")
                or settings.get("openai_truncation") not in (None, "disabled")):
            raise RequestBudgetUnavailable("Unvalidated provider options cannot be used for budgeted Runs.")
        for attempt in range(3):
            identity = await self.before_remote_count() if getattr(self, "before_remote_count", None) else None
            try:
                usage = await self.model.count_tokens(messages, model_settings, model_request_parameters)
            except Exception as error:
                from pydantic_ai.exceptions import ModelRateLimitError
                delay = _rejected_rate_limit_delay(error, attempt) if attempt < 2 else None
                if identity is not None and (_is_pre_dispatch_connect_failure(error)
                                             or isinstance(error, ModelRateLimitError)):
                    await self.after_remote_count(identity, 0)
                if (identity is None or attempt == 2
                        or not (_is_pre_dispatch_connect_failure(error) or delay is not None)):
                    raise
                await asyncio.sleep(delay if delay is not None else _connection_retry_delay(attempt))
                continue
            if identity is not None:
                await self.after_remote_count(identity, usage.input_tokens)
            break
        return usage.input_tokens


class MiniMaxResponsesCounter(OpenAIResponsesCounter):
    """MiniMax 官方完整请求预检；服务估算有偏差，须保留余量并校验实际用量。"""

    protocol_version = 'pydantic-ai-2.77.0-minimax-responses-input-tokens-v1'
    protocol_allowance_tokens = 512

    def __init__(self, model: OpenAIResponsesModel):
        if not isinstance(model, OpenAIResponsesModel):
            raise TypeError('A pinned Core OpenAI Responses model is required.')
        endpoint = urlsplit(str(model.client.base_url))
        if (endpoint.scheme != 'https' or endpoint.hostname != 'api.minimax.cn'
                or endpoint.port not in (None, 443) or endpoint.path.rstrip('/') != '/v1'
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
                or model.model_name != 'MiniMax-M2.7'):
            raise RequestBudgetUnavailable('No validated MiniMax counter is available for this endpoint or model.')
        self.model = model
        self.validated_model_id = model.model_name
        self.invalidated = False

    async def count(self, messages, model_settings, model_request_parameters) -> int:
        if self.invalidated:
            raise RequestBudgetUnavailable('MiniMax request estimate could not be validated.')
        count = await super().count(messages, model_settings, model_request_parameters)
        if type(count) is not int or count < 0:
            raise RequestBudgetUnavailable('MiniMax token counter returned an invalid result.')
        return count + self.protocol_allowance_tokens

    async def count_partial(self, messages, model_settings, model_request_parameters) -> int:
        """逐个测量工具返回时仅在计数副本补齐未完成项；实际派发前仍会完整预检。"""
        from pydantic_ai.messages import ModelRequest, ToolReturnPart
        current = list(messages)
        last = next((i for i in range(len(current) - 1, -1, -1)
                     if isinstance(current[i], ModelResponse)), None)
        if last is None or not current or not isinstance(current[-1], ModelRequest):
            raise RequestBudgetUnavailable('Cannot safely measure a partial tool batch.')
        call_parts = [part for part in current[last].parts if isinstance(part, ToolCallPart)]
        calls = {part.tool_call_id: part.tool_name for part in call_parts}
        results = [part for message in current[last + 1:]
                   for part in getattr(message, 'parts', ()) if isinstance(part, ToolReturnPart)]
        returned = [part.tool_call_id for part in results]
        if (not calls or len(calls) != len(call_parts) or any(not key for key in calls)
                or len(returned) != len(set(returned)) or not set(returned) <= set(calls)
                or any(calls[part.tool_call_id] != part.tool_name for part in results)):
            raise RequestBudgetUnavailable('Partial tool results do not match their calls.')
        missing = [ToolReturnPart(tool_name=name, tool_call_id=identity,
                                  content='Pending result; full request is checked before dispatch.')
                   for identity, name in calls.items() if identity not in returned]
        if missing:
            current[-1] = replace(current[-1], parts=[*current[-1].parts, *missing])
        # 工具预检不经过 Agent 的请求准备步骤。仅在计数副本中投影原生纠错消息。
        prepared = self.model.prepare_messages(current, model_request_parameters)
        return await self.count(prepared, model_settings, model_request_parameters)

    def verify_reported_usage(self, estimate: int, usage, *, budget: RequestBudget | None = None) -> None:
        actual = getattr(usage, 'input_tokens', None)
        if type(actual) is not int or actual <= 0 or getattr(usage, 'unmeasured_requests', 0) or actual > estimate:
            self.invalidated = True
            raise RequestBudgetUnavailable('MiniMax usage did not validate the complete request estimate.')
        if budget is not None and actual + budget.reserve_output_tokens + budget.safety_margin_tokens > budget.max_total_tokens:
            raise RequestBudgetExceeded('MiniMax actual request usage exceeds the configured hard budget.')


class DeepSeekResponsesCounter:
    """Conservative local estimate over Core's complete Responses request body.

    DeepSeek publishes this tokenizer as an estimate, not an exact billing
    counter. The request budget therefore adds a fixed protocol allowance and
    the configured safety margin. The Core request builder is pinned to 2.77.0
    and is also used by the outbound request itself.
    """

    tokenizer_sha256 = "89085f12ef79460ac5f66d1119325ddfc694b4ab209d80bbd81d35f081dc9614"
    protocol_version = "pydantic-ai-2.77.0-deepseek-v4-tokenizer-json-v1"
    protocol_allowance_tokens = 1024
    supported_models = frozenset({"deepseek-flash", "deepseek-v4-pro"})

    def __init__(self, model: OpenAIResponsesModel, tokenizer_json: str | Path, *,
                 expected_sha256: str | None = None):
        if not isinstance(model, OpenAIResponsesModel):
            raise TypeError("A pinned Core OpenAI Responses model is required.")
        endpoint = urlsplit(str(model.client.base_url))
        if (endpoint.scheme != "https" or endpoint.hostname != "api.deepseek.com"
                or endpoint.port not in (None, 443) or endpoint.path not in ("", "/")
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
            raise RequestBudgetUnavailable("No validated complete-request counter is available for this provider.")
        if model.model_name not in self.supported_models:
            raise RequestBudgetUnavailable("No validated tokenizer is available for this DeepSeek model.")
        path = Path(tokenizer_json)
        try:
            digest = sha256(path.read_bytes()).hexdigest()
            pinned_digest = expected_sha256 or self.tokenizer_sha256
            if digest != pinned_digest:
                raise RequestBudgetUnavailable("The DeepSeek tokenizer does not match the pinned artifact.")
            tokenizer = Tokenizer.from_file(str(path))
        except RequestBudgetUnavailable:
            raise
        except Exception as error:
            raise RequestBudgetUnavailable("The pinned DeepSeek tokenizer is unavailable.") from error
        self.model = model
        self.tokenizer = tokenizer
        self.validated_model_id = model.model_name
        self.invalidated = False
        self.calibration_adjustment_tokens = 0

    async def count(self, messages, model_settings, model_request_parameters) -> int:
        if self.invalidated:
            raise RequestBudgetUnavailable("DeepSeek request estimator failed live usage calibration.")
        settings = model_settings or {}
        if (settings.get("openai_previous_response_id") or settings.get("openai_conversation_id")
                or settings.get("openai_context_management") or settings.get("openai_native_tools")
                or settings.get("extra_body")
                or settings.get("openai_truncation") not in (None, "disabled")):
            raise RequestBudgetUnavailable("Unvalidated provider options cannot be used for budgeted Runs.")
        try:
            # This locked Core 2.77.0 builder produces the same request mapping
            # later passed to responses.create; count every field, including
            # tool/output schemas and protocol parameters.
            request, _ = await self.model._prepare_responses_create(
                messages, settings, model_request_parameters,
            )
            canonical = json.dumps(
                _remove_openai_omit(request), ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            )
            estimated = len(self.tokenizer.encode(canonical, add_special_tokens=False).ids)
            return estimated + self.protocol_allowance_tokens + self.calibration_adjustment_tokens
        except RequestBudgetUnavailable:
            raise
        except Exception as error:
            raise RequestBudgetUnavailable("The complete DeepSeek request cannot be estimated safely.") from error

    def verify_reported_usage(self, estimate: int, usage, *, budget: RequestBudget | None = None) -> None:
        """Calibrate small tokenizer gaps while preserving the hard input/output envelope."""
        actual = getattr(usage, "input_tokens", None)
        if type(actual) is not int or actual <= 0 or getattr(usage, "unmeasured_requests", 0):
            self.invalidated = True
            raise RequestBudgetUnavailable("DeepSeek usage could not validate the preflight estimate.")
        if actual > estimate:
            # Provider input accounting can exceed the local serialization estimate by a small
            # protocol/tokenizer delta. Learn a conservative high-water adjustment for later
            # requests instead of permanently disabling all Runs after one measured response.
            shortfall = actual - estimate
            margin = max(256, (actual + 9) // 10)
            self.calibration_adjustment_tokens += shortfall + margin
            logger.info("DeepSeek input estimate calibrated: estimate=%d actual=%d shortfall=%d next_margin=%d",
                        estimate, actual, shortfall, self.calibration_adjustment_tokens)
        if (budget is not None
                and actual + budget.reserve_output_tokens + budget.safety_margin_tokens > budget.max_total_tokens):
            raise RequestBudgetExceeded("DeepSeek actual request usage exceeds the configured hard budget.")


def _remove_openai_omit(value):
    """Remove SDK omission sentinels while rejecting unknown objects and bytes."""
    if type(value).__name__ == "Omit" and type(value).__module__.startswith("openai"):
        return _OMIT
    if value is _OMIT:
        return _OMIT
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {key: normalized for key, item in value.items()
                if (normalized := _remove_openai_omit(item)) is not _OMIT}
    if isinstance(value, (list, tuple)):
        return [normalized for item in value if (normalized := _remove_openai_omit(item)) is not _OMIT]
    if hasattr(value, "model_dump"):
        return _remove_openai_omit(value.model_dump(mode="json", exclude_none=True))
    raise TypeError("Unsupported value in complete provider request.")


_OMIT = object()


class BudgetedModel(WrapperModel):
    """Guard every Core request and stream; never substitute a partial message group."""

    def __init__(self, wrapped, counter: CompleteRequestCounter | None, budget: RequestBudget, *, preflight,
                 request_guard=None, settings_transform=None, messages_transform=None, soft_context_target=None,
                 defer_messages_transform=False,
                 protected_tool_names=frozenset(),
                 diagnostic_context=None, diagnostic_observer=None, history_groups=(), history_ledger=None,
                 usage_settler=None):
        super().__init__(wrapped)
        self.counter = counter
        self.budget = budget
        self.preflight = preflight
        self.request_guard = request_guard
        self.usage_settler = usage_settler
        self.soft_context_target = soft_context_target
        self.protected_tool_names = protected_tool_names
        self._research_discovery_compacted = {}
        self.settings_transform = settings_transform
        self.messages_transform = messages_transform
        self.defer_messages_transform = defer_messages_transform
        self.diagnostic_context = diagnostic_context
        self.diagnostic_observer = diagnostic_observer
        self._diagnostic_started_at = perf_counter()
        self._diagnostic_sequence = 0
        self._diagnostic_recovery_count = 0
        self._diagnostic_estimated_input_total = 0
        self._diagnostic_provider_input_total = 0
        self._diagnostic_provider_output_total = 0
        self._history_groups = history_groups
        self._history_ledger = history_ledger
        self._selected_history = None

    @staticmethod
    def _with_history(groups, current):
        if not groups:
            return current
        if not groups[-1].messages:
            # 只附加读取线索，不把上一轮正文、引用别名或工具结果伪装成本轮证据。
            first, *rest = current
            page, _ = groups[-1].sources[0]
            hint = f"\nPrevious internal reference (not evidence): Page {page}. Read again before citing."
            return [replace(first, instructions=(first.instructions or "") + hint), *rest]
        from pydantic_ai.messages import ModelRequest
        prefix = [replace(m, instructions=None) if isinstance(m, ModelRequest) else m
                  for group in groups for m in group.messages]
        return [*prefix,*current]

    async def _fit_history(self, current, settings, params):
        from ..run_history import register_selected_history
        if self._selected_history is not None:
            return self._with_history(self._selected_history, current)
        limit = self.budget.max_total_tokens-self.budget.reserve_output_tokens-self.budget.safety_margin_tokens

        async def fits(messages):
            size = await self.counter.count(messages, settings, params)
            if type(size) is not int or size < 0:
                raise RequestBudgetUnavailable("Invalid complete request measurement.")
            return size <= limit

        if not await fits(current):
            raise RequestBudgetExceeded("Mandatory request exceeds the configured budget.")
        # 用真实 Schema 和工具协议计量完整后缀。先试全量，不合适时按整轮二分退让。
        groups = self._history_groups
        low, high = 0, len(groups)
        while low < high:
            n = high if high == len(groups) else (low+high+1)//2
            if await fits(self._with_history(groups[-n:],current)):
                low = n
            else:
                high = n - 1
        self._selected_history = groups[-low:] if low else ()
        register_selected_history(self._selected_history, self._history_ledger)
        await self.preflight()
        return self._with_history(self._selected_history,current)

    def _emit_diagnostic(self, event, *, estimated_input_tokens=None, started_at=None,
                         result=None, error=None, usage=None, tool_names=(), recovery_attempt=None):
        """Emit only bounded execution metadata; never serialize messages or tool arguments."""
        if self.diagnostic_observer is None and not os.getenv("FOLIO_AGENT_DIAGNOSTICS_PATH"):
            return
        context = self.diagnostic_context() if self.diagnostic_context is not None else {}
        safe_context = {
            key: value for key, value in context.items()
            if key in {"run_id", "stage", "purpose", "max_model_requests", "max_request_tokens",
                       "model_requests_used", "model_requests_remaining", "remaining_seconds"}
            and isinstance(value, (str, int, float, bool, type(None)))
        }
        safe_context.setdefault("stage", "unclassified")
        safe_context.setdefault("purpose", "unclassified_request")
        self._diagnostic_sequence += event == "model_request_started"
        if event == "request_recovery_scheduled":
            self._diagnostic_recovery_count += 1
        if estimated_input_tokens is not None:
            self._diagnostic_estimated_input_total += estimated_input_tokens
        record = {
            "event": event,
            "request_index": self._diagnostic_sequence,
            **safe_context,
            "estimated_input_tokens": estimated_input_tokens,
            "cumulative_estimated_input_tokens": self._diagnostic_estimated_input_total,
            "output_reserve_tokens": self.budget.reserve_output_tokens,
            "safety_margin_tokens": self.budget.safety_margin_tokens,
            "elapsed_ms": round((perf_counter() - self._diagnostic_started_at) * 1000),
            "recovery_count": self._diagnostic_recovery_count,
        }
        if recovery_attempt is not None:
            record["recovery_attempt"] = recovery_attempt
        if started_at is not None:
            record["request_elapsed_ms"] = round((perf_counter() - started_at) * 1000)
        if result is not None:
            record["result"] = result
        if error is not None:
            record["error_category"] = _safe_diagnostic_error_category(error)
        if usage is not None:
            provider_input = _safe_usage_value(usage, "input_tokens")
            provider_output = _safe_usage_value(usage, "output_tokens")
            record["provider_input_tokens"] = provider_input
            record["provider_output_tokens"] = provider_output
            if provider_input is not None:
                self._diagnostic_provider_input_total += provider_input
            if provider_output is not None:
                self._diagnostic_provider_output_total += provider_output
        record["cumulative_provider_input_tokens"] = self._diagnostic_provider_input_total
        record["cumulative_provider_output_tokens"] = self._diagnostic_provider_output_total
        if tool_names:
            record["tool_names"] = [name for name in tool_names if isinstance(name, str)][:20]
        emit_execution_diagnostic({"kind": "model_request", **record})
        if self.diagnostic_observer is not None:
            self.diagnostic_observer(record)

    async def _check(self, messages, model_settings, model_request_parameters):
        if self.preflight is None:
            raise RequestBudgetUnavailable("Run source authorization is not configured.")
        await self.preflight()
        effective_messages = messages
        if self.messages_transform is not None and not self.defer_messages_transform:
            try:
                transformed = self.messages_transform(messages)
                if not isinstance(transformed, (list, tuple)):
                    raise TypeError("Messages transform must return a sequence.")
                effective_messages = list(transformed)
            except Exception as error:
                raise RequestBudgetUnavailable("Complete request messages could not be prepared safely.") from error
        if self._research_discovery_compacted:
            from pydantic_ai.messages import ModelRequest, ToolReturnPart
            restored = []
            for message in effective_messages:
                if isinstance(message, ModelRequest):
                    parts = []
                    for part in message.parts:
                        cached = (self._research_discovery_compacted.get((part.tool_name, part.tool_call_id))
                                  if isinstance(part, ToolReturnPart) else None)
                        if cached and cached[0] == _tool_content_fingerprint(part.content):
                            part = replace(part, content=cached[1])
                        parts.append(part)
                    message = replace(message, parts=parts)
                restored.append(message)
            effective_messages = restored
        effective_settings = model_settings
        if self.settings_transform is not None:
            effective_settings = self.settings_transform(dict(model_settings or {}))
            if not isinstance(effective_settings, dict):
                raise RequestBudgetUnavailable("Request settings transform returned an invalid value.")
        counter = self.counter
        if (counter is None or not counter.protocol_version
                or counter.validated_model_id != self.wrapped.model_name
                or getattr(counter, "invalidated", False)):
            raise RequestBudgetUnavailable("No validated complete-request counter for this model.")
        if isinstance(counter, (OpenAIResponsesCounter, DeepSeekResponsesCounter)):
            max_output = (effective_settings or {}).get("max_tokens")
            if (counter.model is not self.wrapped or type(max_output) is not int or max_output <= 0
                    or max_output > self.budget.reserve_output_tokens):
                raise RequestBudgetUnavailable("Provider output limit is missing or exceeds the reserved budget.")
        try:
            count = None
            if self._history_groups:
                effective_messages = await self._fit_history(effective_messages, effective_settings, model_request_parameters)
            if self.messages_transform is not None and self.defer_messages_transform:
                # 先计量完整消息；预算足够时保留已写章节，避免模型误判正文丢失。
                count = await counter.count(effective_messages, effective_settings, model_request_parameters)
                if type(count) is not int or count < 0:
                    raise RequestBudgetUnavailable('Complete request counter returned an invalid result.')
                limit = self.budget.max_total_tokens - self.budget.reserve_output_tokens - self.budget.safety_margin_tokens
                if count > limit:
                    transformed = self.messages_transform(effective_messages)
                    if not isinstance(transformed, (list, tuple)):
                        raise RequestBudgetUnavailable('Messages transform must return a sequence.')
                    effective_messages = list(transformed)
                    count = None
            if self.soft_context_target is not None:
                if count is None:
                    count = await counter.count(effective_messages, effective_settings, model_request_parameters)
                if type(count) is not int or count < 0:
                    raise RequestBudgetUnavailable('Complete request counter returned an invalid result.')
                target = (self.soft_context_target(count, self.budget)
                          if _has_compactable_discovery(effective_messages) else None)
                if target is not None:
                    from pydantic_ai.messages import ToolReturnPart
                    originals = {(part.tool_name, part.tool_call_id): _tool_content_fingerprint(part.content)
                                 for message in effective_messages for part in getattr(message, 'parts', ())
                                 if isinstance(part, ToolReturnPart)}
                    effective_messages, count = await compact_research_discovery(
                        effective_messages, counter, effective_settings, model_request_parameters, target,
                        initial_count=count)
                    for message in effective_messages:
                        for part in getattr(message, 'parts', ()):
                            if (isinstance(part, ToolReturnPart)
                                    and part.tool_name in {'browse_knowledge_tree', 'search_keywords', 'search_semantic'}
                                    and isinstance(part.content, dict)
                                    and part.content.get('status') == 'discovery_index'):
                                key = (part.tool_name, part.tool_call_id)
                                self._research_discovery_compacted[key] = (originals[key], part.content)
            effective_messages, count = await fit_tool_result_history(
                effective_messages, counter, effective_settings, model_request_parameters, self.budget,
                protected_tool_names=self.protected_tool_names, initial_count=count)
        except RequestBudgetExceeded:
            raise
        except Exception as error:
            raise RequestBudgetUnavailable("Complete request count failed.") from error
        if type(count) is not int or count < 0:
            raise RequestBudgetUnavailable("Complete request counter returned an invalid result.")
        if count + self.budget.reserve_output_tokens + self.budget.safety_margin_tokens > self.budget.max_total_tokens:
            raise RequestBudgetExceeded("Complete model request exceeds the configured budget.")
        await self.preflight()
        output_reservation_id = None
        if self.request_guard is not None:
            guard_kwargs = {
                "messages": effective_messages,
                "model_settings": effective_settings,
                "request_parameters": model_request_parameters,
                "counter": counter,
            }
            if self.usage_settler is not None and self.budget.reserve_output_tokens > 0:
                # The reservation key binds an output receipt to this exact
                # pre-dispatch charge and cannot be reused by another request.
                output_reservation_id = uuid4().hex
                guard_kwargs.update(
                    output_reservation_id=output_reservation_id,
                    output_reserve_tokens=self.budget.reserve_output_tokens,
                )
            guarded = self.request_guard(count, self.budget, **guard_kwargs)
            if inspect.isawaitable(guarded):
                await guarded
        return count, effective_settings, effective_messages, output_reservation_id

    def _verify_provider_usage(self, estimate: int, response) -> None:
        if isinstance(self.counter, (DeepSeekResponsesCounter, MiniMaxResponsesCounter)):
            self.counter.verify_reported_usage(estimate, response.usage, budget=self.budget)

    async def _settle_output(self, reservation_id, usage, *, release_unknown=False):
        if self.usage_settler is None or reservation_id is None:
            return
        output_tokens = _safe_usage_value(usage, "output_tokens")
        if output_tokens is None:
            if not release_unknown:
                # Missing/invalid usage is not a zero-token response. Keep the
                # pre-reserved output budget charged so a later turn cannot reuse it.
                return
            output_tokens = 0
        settled = self.usage_settler(reservation_id, output_tokens)
        if inspect.isawaitable(settled):
            await settled

    def _start_diagnostic(self, estimate):
        started_at = perf_counter()
        self._emit_diagnostic("model_request_started", estimated_input_tokens=estimate)
        return started_at

    @staticmethod
    def _response_tool_names(response):
        return tuple(part.tool_name for part in getattr(response, "parts", ())
                     if isinstance(part, ToolCallPart))

    async def request(self, messages, model_settings, model_request_parameters):
        for retry_index in range(3):
            # 每次物理请求都重新做完整预检并扣减同一个 Run 的持久化预算。
            estimate, effective_settings, effective_messages, reservation_id = await self._check(
                messages, model_settings, model_request_parameters,
            )
            started_at = self._start_diagnostic(estimate)
            response_received = False
            try:
                response = await self.wrapped.request(effective_messages, effective_settings, model_request_parameters)
                response_received = True
                await self._settle_output(reservation_id, getattr(response, "usage", None))
                self._verify_provider_usage(estimate, response)
                await self.preflight()
            except BaseException as error:
                self._emit_diagnostic("model_request_failed", started_at=started_at, error=error)
                rate_delay = _rejected_rate_limit_delay(error, retry_index) if retry_index < 2 else None
                if response_received or retry_index >= 2 or not (_is_pre_dispatch_connect_failure(error) or rate_delay is not None):
                    raise
                await self._settle_output(reservation_id, None, release_unknown=True)
                self._emit_diagnostic("request_recovery_scheduled", result="rejected_request_retry",
                                      recovery_attempt=retry_index + 1)
                await self.preflight()
                await asyncio.sleep(rate_delay if rate_delay is not None else _connection_retry_delay(retry_index))
                continue
            self._emit_diagnostic("model_request_completed", started_at=started_at, result="response",
                                  usage=getattr(response, "usage", None),
                                  tool_names=self._response_tool_names(response))
            if retry_index:
                self._emit_diagnostic("request_recovery_completed", result="response_received",
                                      recovery_attempt=retry_index)
            return response
        raise AssertionError("bounded connection recovery exhausted without returning or raising")

    @asynccontextmanager
    async def request_stream(self, messages, model_settings, model_request_parameters, run_context=None):
        for retry_index in range(3):
            estimate, effective_settings, effective_messages, reservation_id = await self._check(
                messages, model_settings, model_request_parameters,
            )
            started_at = self._start_diagnostic(estimate)
            stream = None
            response_started = False
            try:
                async with self.wrapped.request_stream(effective_messages, effective_settings,
                                                       model_request_parameters, run_context) as stream:
                    response_started = True
                    if retry_index:
                        # A stream was accepted; recovery from connection setup is over even
                        # though token delivery and output settlement are still in progress.
                        self._emit_diagnostic("request_recovery_completed", result="stream_opened",
                                              recovery_attempt=retry_index)
                    yield stream
                await self._settle_output(reservation_id, getattr(stream, "usage", None))
                if isinstance(self.counter, MiniMaxResponsesCounter):
                    self.counter.verify_reported_usage(estimate, stream.usage, budget=self.budget)
                elif isinstance(self.counter, DeepSeekResponsesCounter):
                    self.counter.verify_reported_usage(estimate, stream.usage)
                await self.preflight()
            except BaseException as error:
                self._emit_diagnostic("model_request_failed", started_at=started_at, error=error,
                                      usage=getattr(stream, "usage", None))
                rate_delay = _rejected_rate_limit_delay(error, retry_index) if retry_index < 2 else None
                if (response_started or retry_index >= 2
                        or not (_is_pre_dispatch_connect_failure(error) or rate_delay is not None)):
                    raise
                await self._settle_output(reservation_id, None, release_unknown=True)
                self._emit_diagnostic("request_recovery_scheduled", result="rejected_request_retry",
                                      recovery_attempt=retry_index + 1)
                await self.preflight()
                await asyncio.sleep(rate_delay if rate_delay is not None else _connection_retry_delay(retry_index))
                continue
            self._emit_diagnostic("model_request_completed", started_at=started_at, result="stream_completed",
                                  usage=getattr(stream, "usage", None))
            return
        raise AssertionError("bounded stream recovery exhausted without returning or raising")


def _safe_usage_value(usage, name):
    value = getattr(usage, name, None)
    return value if type(value) is int and value >= 0 else None


def _safe_diagnostic_error_category(error):
    """Map exception classes to fixed labels instead of logging provider error text."""
    from pydantic_ai.exceptions import ModelHTTPError, ModelQuotaExceededError, ModelRateLimitError, ModelServerError
    if isinstance(error, RequestBudgetExceeded):
        return "budget_exceeded"
    if isinstance(error, RequestBudgetUnavailable):
        return "budget_unavailable"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, PermissionError):
        return "authorization"
    if isinstance(error, ModelQuotaExceededError):
        return "provider_quota"
    if isinstance(error, ModelRateLimitError):
        return "provider_rate_limit"
    if isinstance(error, ModelServerError):
        # MiniMax 用 HTTP 500 返回 Token Plan 额度错误；只检查固定错误码，绝不记录正文。
        body = error.body if isinstance(error.body, dict) else {}
        detail = body.get('error') if isinstance(body.get('error'), dict) else {}
        message = detail.get('message')
        if (error.model_name == 'MiniMax-M2.7' and error.provider_error_code == 'server_error'
                and isinstance(message, str) and message.rstrip().endswith('(2056)')):
            return "provider_quota"
        return "provider_server_error"
    if isinstance(error, ModelHTTPError):
        if error.status_code in (401, 403):
            return "provider_authentication"
        if error.status_code == 429:
            return "provider_rate_limit"
        if 400 <= error.status_code < 500:
            return "provider_request_error"
        return "provider_http_error"
    return "provider_or_runtime_error"
