import asyncio

from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart,
)
from pydantic_ai.models.test import TestModel

from folio.session_model_history import (
    FRAMEWORK_VERSION, SERIALIZER_VERSION, deserialize_history, serialize_history,
)


def test_locked_core_testmodel_text_messages_round_trip():
    async def run():
        agent = Agent("test", output_type=str)
        result = await agent.run("Explain a harmless greeting", model=TestModel(custom_output_text="Hello"))
        original = result.all_messages()
        bundle = serialize_history(original, tuple("safe" for _ in original))
        assert bundle.retention_state == "complete"
        decoded = deserialize_history(bundle.payload, serializer_version=SERIALIZER_VERSION,
                                      framework_version=FRAMEWORK_VERSION)
        assert decoded.state == "available"
        assert ModelMessagesTypeAdapter.validate_python(decoded.messages) == original

    asyncio.run(run())


def test_locked_core_testmodel_complete_tool_call_return_group_round_trip():
    async def find_fact(_ctx: RunContext[None]) -> str:
        return "Folio keeps Session history in its own domain."

    async def run():
        agent = Agent("test", output_type=str)
        agent.tool(find_fact)
        result = await agent.run("Find the fact", model=TestModel(custom_output_text="Found"))
        original = result.all_messages()
        assert any(getattr(part, "part_kind", None) == "tool-call"
                   for message in original for part in getattr(message, "parts", ()))
        bundle = serialize_history(original, tuple("safe" for _ in original))
        assert bundle.retention_state == "complete"
        assert deserialize_history(bundle.payload, serializer_version=SERIALIZER_VERSION,
                                   framework_version=FRAMEWORK_VERSION).state == "available"

    asyncio.run(run())


def test_retry_outcome_keeps_tool_protocol_complete_and_orphan_call_is_omitted():
    retry_history = [
        ModelRequest([UserPromptPart("retry safely")]),
        ModelResponse([ToolCallPart("lookup", {"term": "Folio"}, tool_call_id="call-1")]),
        ModelRequest([ToolReturnPart("lookup", "retry with a narrower query", tool_call_id="call-1",
                                     outcome="retried")]),
        ModelResponse([TextPart("Completed")]),
    ]
    complete = serialize_history(retry_history, ("safe",) * 4)
    assert complete.retention_state == "complete"
    assert deserialize_history(complete.payload, serializer_version=SERIALIZER_VERSION,
                               framework_version=FRAMEWORK_VERSION).state == "available"

    incomplete = serialize_history(retry_history[:2], ("safe",)*2)
    assert incomplete.retention_state == "omitted"
    assert incomplete.payload is None


def test_unsafe_classification_is_omitted_before_native_serialization():
    bundle = serialize_history([object()], ("transient",))
    assert bundle.retention_state == "omitted"
    assert bundle.omission_reason == "policy"
    assert bundle.payload is bundle.digest is None


def test_incompatible_or_corrupt_history_does_not_decode():
    assert deserialize_history(b"not-json", serializer_version=1, framework_version="2.77.0").state == "corrupt"
    assert deserialize_history(b"[]", serializer_version=3, framework_version="2.77.0").state == "incompatible"
    assert deserialize_history(b"[]", serializer_version=2, framework_version="2.77.0").state == "corrupt"


def test_cross_turn_and_foreign_prompt_fail_closed():
    messages = [ModelRequest([UserPromptPart("A")]), ModelResponse([TextPart("ok")])]
    assert serialize_history(messages * 2, ("safe",)*4).payload is None
    assert serialize_history(messages, ("safe",)*2, expected_prompt="B").payload is None
    assert deserialize_history(ModelMessagesTypeAdapter.dump_json(messages*2),
                               serializer_version=2, framework_version=FRAMEWORK_VERSION).state == "corrupt"
