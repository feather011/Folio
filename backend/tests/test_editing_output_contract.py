"""合成参数走实际输出工具、来源账本和 Turn 事务，不回放供应商数据。"""
import asyncio
from hashlib import sha256
import json
from uuid import uuid4

import pytest
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from folio.agent_runtime.editing_operations import ClientEditableAnchor, TextAnchorSegment
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.source_ledger import SourceLedger
from folio.knowledge_tree import KnowledgeTreeService
from folio.proposal_service import ProposalApplicationService
from tests.test_agent_runtime_service import DeterministicCounter
from tests.test_research_runtime import research_db  # noqa: F401


def _run_edit(research_db, *, scope, script, expected_prefix=None):
    engine, actor, context, _, pages = research_db
    page = pages[0].id
    tree = KnowledgeTreeService(engine)
    original = tree.read_page(actor.owner_id, actor.workspace_id, page)
    selected = "本合成" if scope == "selection" else ""
    anchor = ClientEditableAnchor(
        page_id=page, revision_number=2, kind=scope, segments=(TextAnchorSegment(
            block_path=(0,), block_id="main", text_path=("content", 0, "text"),
            start_cp=0, end_cp=len(selected), expected_text=selected,
            expected_hash=sha256(selected.encode()).hexdigest(),
        ),),
    )
    calls = []

    async def stream(messages, info):
        calls.append(info)
        name, args = script(len(calls), messages, info, page)
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args, ensure_ascii=False))}

    model = FunctionModel(stream_function=stream)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model), budget=RequestBudget(16000, 2048, 512))
    session = runtime.sessions.create_for_workspace(actor)
    sid = runtime.sessions.set_mode(actor, context, session.id, mode_id="editing",
                                    expected_config_version=session.config_version).id
    admission = runtime.runs.admit(actor, context, sid, uuid4(), capability_ids=None, web_enabled=False,
                                  editable_target_page_id=page, editable_anchor=anchor)

    async def collect():
        return [json.loads(line) async for line in runtime.events(actor, context, sid, admission, "修改此处")]

    with override_allow_model_requests(False):
        events = asyncio.run(collect())
    assert tree.read_page(actor.owner_id, actor.workspace_id, page) == original
    service = ProposalApplicationService(engine)
    proposals = service.list_for_session(actor, context, sid)
    for proposal in proposals:
        review = service.read(actor, context, sid, proposal.id)
        assert review.base_is_current and review.base_revision_number == 2
        assert proposal.target_page_id == page
        if expected_prefix is not None:
            assert len(review.candidate_blocks) == len(review.base_blocks)
            assert review.candidate_blocks[0]["content"][0]["text"] == (
                expected_prefix + review.base_blocks[0]["content"][0]["text"])
    return calls, events, runtime.sessions.history(actor, context, sid).messages, proposals


@pytest.mark.parametrize("malformed", [True, False])
def test_selection_output_schema_and_atomic_commit(research_db, malformed, caplog):
    def script(step, messages, info, page):
        if step == 1:
            return "read_page", {"page_id": str(page)}
        if step == 2:
            return "apply_frozen_edit", {"operation_kind": "replace_text", "replacement_text": "这份"}
        source = next(p.content["source_id"] for m in messages for p in m.parts
                      if isinstance(p, ToolReturnPart) and p.tool_name == "read_page")
        return info.output_tools[0].name, {"text": "待审核", "citations": [{
            "anchor_key": "a", "offset_cp": 3, "source_ids": {"item": source} if malformed else [source],
        }]}

    calls, events, messages, proposals = _run_edit(research_db, scope="selection", script=script)
    schema = calls[0].output_tools[0].parameters_json_schema
    assert schema["$defs"]["AnswerCitation"]["properties"]["source_ids"]["type"] == "array"
    assert any(e["type"] == "tool-completed" and e["payload"]["call_id"] == "call-2" for e in events)
    if malformed:
        # The final answer schema failed, but the frozen operation already produced
        # an independently valid Proposal that remains explicitly non-successful.
        assert len(calls) == 4 and events[-1]["type"] == "run-partial"
        assert "source_ids:tuple_type" in caplog.text
        assert len(proposals) == 1 and proposals[0].status == "pending"
        assert len(messages) == 2 and not messages[-1].citations
        assert messages[-1].content.startswith("运行未完整完成")
    else:
        assert len(calls) == 3 and events[-1]["type"] == "run-completed"
        assert len(proposals) == 1 and proposals[0].status == "pending"
        assert len(messages) == 2 and len(messages[-1].citations) == 1


def test_schema_failure_can_be_corrected_inside_the_bounded_agent_loop(research_db):
    def script(step, messages, info, page):
        if step == 1:
            return "read_page", {"page_id": str(page)}
        if step == 2:
            return "apply_frozen_edit", {"operation_kind": "replace_text", "replacement_text": "这份"}
        source = next(p.content["source_id"] for m in messages for p in m.parts
                      if isinstance(p, ToolReturnPart) and p.tool_name == "read_page")
        citations = [{"anchor_key": "a", "offset_cp": 3, "source_ids": (
            {"item": source} if step == 3 else [source]
        )}]
        return info.output_tools[0].name, {"text": "待审核", "citations": citations}

    calls, events, messages, proposals = _run_edit(research_db, scope="selection", script=script)

    assert len(calls) == 4
    assert events[-1]["type"] == "run-completed"
    assert len(proposals) == 1 and proposals[0].status == "pending"
    assert len(messages) == 2 and len(messages[-1].citations) == 1
    # 第一次 Structured Output 使用错误的 source_ids 形状；第二次修正后才提交 Turn。


@pytest.mark.parametrize("scope", ["cursor", "selection"])
def test_anchor_alone_cannot_back_a_page_citation(research_db, scope, monkeypatch):
    # 即使调用方知道真实别名，目标依赖也不能替代正文交付。
    target_aliases = []
    register = SourceLedger.register_formal

    def capture(ledger, **kwargs):
        source_id = register(ledger, **kwargs)
        target_aliases.append(ledger.alias_for(source_id))
        return source_id

    monkeypatch.setattr(SourceLedger, "register_formal", capture)

    def script(step, messages, info, page):
        assert len(target_aliases) == 1
        return info.output_tools[0].name, {"text": "资料结论", "citations": [{
            "anchor_key": "a", "offset_cp": 4, "source_ids": target_aliases,
        }]}

    calls, events, messages, proposals = _run_edit(research_db, scope=scope, script=script)
    assert events[-1]["type"] == "run-failed", (len(messages), len(messages[-1].citations) if messages else 0)
    assert len(calls) == 2
    assert target_aliases[0] not in calls[0].instructions
    assert not proposals and not messages


@pytest.mark.parametrize("scope", ["cursor", "selection"])
def test_status_only_edit_needs_no_citation_and_retains_only_artifact(research_db, scope):
    def script(step, messages, info, page):
        if step == 1:
            return "apply_frozen_edit", {"operation_kind": "replace_text", "replacement_text": "补充"}
        return info.output_tools[0].name, {"text": "修改建议待审核。"}

    calls, events, messages, proposals = _run_edit(research_db, scope=scope, script=script)
    assert len(calls) == 2 and events[-1]["type"] == "run-completed"
    assert len(proposals) == 1 and proposals[0].status == "pending"
    assert len(messages) == 2 and not messages[-1].citations
    assert messages[-1].content is None


@pytest.mark.parametrize("corrected", [True, False])
def test_cursor_cannot_silently_discard_text_when_inserting_blocks(research_db, corrected):
    feedback = []

    def script(step, messages, info, page):
        if step == 2:
            feedback.extend(p.content for m in messages for p in m.parts
                            if isinstance(p, ToolReturnPart) and p.outcome == "retried")
        if step == 3:
            return info.output_tools[0].name, {"text": "待审核"}
        if corrected and step == 2:
            return "apply_frozen_edit", {"operation_kind": "replace_text", "replacement_text": "续写"}
        return "apply_frozen_edit", {
            "operation_kind": "insert_blocks", "replacement_text": "不可回显的内容",
            "replacement_blocks": [{"id": "p", "type": "paragraph", "props": {}, "children": [],
                                    "content": [{"type": "text", "text": "插入", "styles": {}}]}],
        }

    calls, events, messages, proposals = _run_edit(
        research_db, scope="cursor", script=script, expected_prefix="续写" if corrected else None,
    )
    schema = next(t.parameters_json_schema for t in calls[0].function_tools if t.name == "apply_frozen_edit")
    assert set(schema["properties"]) == {"operation_kind", "replacement_text", "replacement_blocks", "source_ids"}
    assert len(feedback) == 1 and "replacement_blocks" in feedback[0]
    assert "不可回显的内容" not in feedback[0]
    if corrected:
        assert len(calls) == 3 and events[-1]["type"] == "run-completed"
        assert len(proposals) == 1 and proposals[0].status == "pending"
    else:
        assert len(calls) == 2 and events[-1]["type"] == "run-failed"
        assert not messages and not proposals
