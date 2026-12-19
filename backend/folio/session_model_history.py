"""Narrow serializer adapter for the locked Pydantic AI Core message protocol.

This module is the only Session Domain adapter allowed to import native message
types. It refuses unsafe classifications before serialization, so transient or
source-bearing payloads are never encoded just to hash or filter them later.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
    ModelRequest,
    ModelResponse,
)

from .session_domain import HistoryBundleCandidate, PersistedHistoryBundle, RetentionClass, prepare_history_bundle


SERIALIZER_VERSION = 2
FRAMEWORK_VERSION = "2.77.0"


@dataclass(frozen=True)
class HistoryDecodeResult:
    state: str
    messages: tuple[object, ...] = ()


def _protocol_complete(messages: list[object], *, legacy=False) -> bool:
    # 新包必须只有一次用户输入；相同文本的两次提问仍然是两个独立 Turn。
    users = [(index, p) for index,m in enumerate(messages) for p in m.parts if isinstance(p, UserPromptPart)]
    if not legacy and (len(users)!=1 or users[0][0]!=0 or not isinstance(messages[0],ModelRequest)
                       or not isinstance(users[0][1].content,str)
                       or not any(isinstance(m, ModelResponse) for m in messages)):
        return False
    outstanding: dict[str, str] = {}
    completed: set[str] = set()
    for message in messages:
        for part in getattr(message, "parts", ()):
            if isinstance(part, ToolCallPart):
                call_id = part.tool_call_id
                if not call_id or call_id in outstanding or call_id in completed:
                    return False
                outstanding[call_id] = part.tool_name
            elif isinstance(part, ToolReturnPart):
                call_id = part.tool_call_id
                if call_id not in outstanding or outstanding[call_id] != part.tool_name:
                    return False
                del outstanding[call_id]
                completed.add(call_id)
            elif isinstance(part, RetryPromptPart):
                call_id = getattr(part, "tool_call_id", None)
                if call_id is not None:
                    if call_id not in outstanding or part.tool_name not in (None, outstanding[call_id]):
                        return False
                    del outstanding[call_id]
                    completed.add(call_id)
    return not outstanding


def serialize_history(
    messages: list[object], classifications: tuple[RetentionClass, ...],
    *, expected_prompt: str | None = None,
) -> PersistedHistoryBundle:
    """Persist one complete, fully approved native message package or omit it."""
    if not messages or len(messages) != len(classifications):
        return PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="protocol_incomplete",
        )
    # This check intentionally precedes Pydantic serialization and digest work.
    if any(item != "safe" for item in classifications):
        return PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="policy",
        )
    try:
        validated = ModelMessagesTypeAdapter.validate_python(messages)
        if not _protocol_complete(validated) or (expected_prompt is not None and
                any(p.content != expected_prompt for m in validated for p in m.parts if isinstance(p, UserPromptPart))):
            return PersistedHistoryBundle(
                retention_state="omitted", message_count=0, omission_reason="protocol_incomplete",
            )
        payload = ModelMessagesTypeAdapter.dump_json(validated, ensure_ascii=False)
        # Validate the exact bytes that will be stored. No lossy coercion is accepted.
        round_trip = ModelMessagesTypeAdapter.validate_json(payload)
        if len(round_trip) != len(validated) or not _protocol_complete(round_trip):
            return PersistedHistoryBundle(
                retention_state="omitted", message_count=0, omission_reason="protocol_incomplete",
            )
    except Exception:
        return PersistedHistoryBundle(
            retention_state="omitted", message_count=0, omission_reason="protocol_incomplete",
        )
    return prepare_history_bundle(HistoryBundleCandidate(
        payload=payload,
        message_count=len(validated),
        protocol_complete=True,
        classifications=classifications,
    ))


def deserialize_history(payload: bytes, *, serializer_version: int, framework_version: str) -> HistoryDecodeResult:
    if serializer_version not in (1, SERIALIZER_VERSION) or framework_version != FRAMEWORK_VERSION:
        return HistoryDecodeResult(state="incompatible")
    try:
        messages = ModelMessagesTypeAdapter.validate_json(payload)
        if not _protocol_complete(messages, legacy=serializer_version==1):
            return HistoryDecodeResult(state="corrupt")
    except Exception:
        return HistoryDecodeResult(state="corrupt")
    return HistoryDecodeResult(state="available", messages=tuple(messages))
