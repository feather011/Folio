from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID, uuid4

from pydantic_ai import Agent, AgentRunResultEvent
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)

from .contracts import RunEvent, make_event

logger = logging.getLogger(__name__)


def encode_event(event: RunEvent) -> str:
    return event.model_dump_json() + "\n"


async def stream_agent_events(
    agent: Agent[Any, Any],
    prompt: str,
    deps: Any,
    *,
    run_id: UUID | None = None,
    model: Any = None,
    tool_args_view: Callable[[str, Any], Any],
    tool_result_view: Callable[[str, Any], Any],
) -> AsyncIterator[str]:
    current_run_id = run_id or uuid4()
    sequence = 0
    text_item_ids: dict[tuple[str, int], str] = {}

    def frame(event_type: str, **payload: Any) -> str:
        nonlocal sequence
        sequence += 1
        return encode_event(make_event(current_run_id, sequence, event_type, **payload))

    try:
        async with agent.run_stream_events(prompt, deps=deps, model=model) as events:
            async for event in events:
                if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                    key = (str(event.origin), event.index)
                    if key not in text_item_ids:
                        text_item_ids[key] = f"text-{len(text_item_ids) + 1}"
                if isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    delta = event.delta.content_delta
                    if delta:
                        key = (str(event.origin), event.index)
                        item_id = text_item_ids.setdefault(key, f"text-{len(text_item_ids) + 1}")
                        yield frame("text-delta", item_id=item_id, delta=delta)
                elif isinstance(event, FunctionToolCallEvent):
                    part = event.part
                    arguments = part.args_as_dict() if hasattr(part, "args_as_dict") else part.args
                    yield frame(
                        "tool-started",
                        call_id=part.tool_call_id,
                        name=part.tool_name,
                        args=tool_args_view(part.tool_name, arguments),
                    )
                elif isinstance(event, FunctionToolResultEvent):
                    part = event.part
                    result = tool_result_view(part.tool_name, part.content)
                    yield frame("tool-completed", call_id=part.tool_call_id, result=result)
                elif isinstance(event, AgentRunResultEvent):
                    yield frame("run-completed")
    except asyncio.CancelledError:
        logger.info("Agent stream cancelled", extra={"run_id": str(current_run_id)})
        raise
    except Exception as error:
        logger.warning(
            "Agent run failed (%s)", type(error).__name__,
            extra={"run_id": str(current_run_id)},
        )
        yield frame("run-failed", message="Agent 运行中断，请重试。")


def sample_note_view(_tool_name: str, raw_result: Any) -> dict[str, Any]:
    from ..knowledge import Note

    note = Note.model_validate_json(raw_result) if isinstance(raw_result, str) else Note.model_validate(raw_result)
    return {"note_id": note.id, "title": note.title, "version": note.version}
