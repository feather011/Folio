from uuid import uuid4
from hashlib import sha256

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from sqlalchemy import update
from sqlalchemy.orm import Session

from folio.agent_runtime.source_ledger import SourceLedger
from folio.run_history import HistoryGroup, authorized_history, register_selected_history, select_complete_history
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
from folio.session_domain import PersistedBusinessMessage, SessionSelector
from folio.session_model_history import serialize_history
from folio.session_models import SessionModelHistoryRow
from folio.session_service import SessionNotFound
from tests.test_agent_run_admission import run_admission_db, start_run  # noqa: F401
from tests.test_session_persistence import _commit_candidate


def test_history_replay_uses_only_complete_valid_native_message_groups(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    bundle = serialize_history([
        ModelRequest(parts=[UserPromptPart(content="safe question")]),
        ModelResponse(parts=[TextPart(content="safe answer")]),
    ], ("safe", "safe"))
    safe_answer = PersistedBusinessMessage(role="assistant", content="safe answer", retention_state="retained",
                                           retention_class="safe")
    prior = _commit_candidate(session_id).model_copy(update={"model_history": bundle,
                                                              "assistant_message": safe_answer})
    service.sessions.commit_successful_turn(actor, context_id, session_id, prior)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    groups = authorized_history(service, actor, context_id, session_id, run.run_id, fence=1)
    assert len(groups) == 1 and len(groups[0].messages) == 2
    ledger = SourceLedger()
    register_selected_history(groups, ledger)
    assert ledger.entries == ()
    with pytest.raises(SessionNotFound):
        authorized_history(service, actor.model_copy(update={"owner_id": uuid4()}), context_id,
                           session_id, run.run_id, fence=1)
    with Session(engine) as db, db.begin():
        db.execute(update(SessionModelHistoryRow).values(payload_digest="0" * 64))
    assert authorized_history(service, actor, context_id, session_id, run.run_id, fence=1) == ()
    incomplete = ModelMessagesTypeAdapter.dump_json([
        ModelResponse(parts=[ToolCallPart(tool_name="read_page", args={}, tool_call_id="missing-result")]),
    ])
    with Session(engine) as db, db.begin():
        db.execute(update(SessionModelHistoryRow).values(payload=incomplete.decode("utf-8"), message_count=1,
                                                        payload_digest=sha256(incomplete).hexdigest()))
    assert authorized_history(service, actor, context_id, session_id, run.run_id, fence=1) == ()


def test_source_bound_group_is_omitted_when_source_unavailable(run_admission_db):
    engine, actor, context_id, session_id, service = run_admission_db
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(actor.owner_id, actor.workspace_id, NodeCreate(kind="page", title="history source"))
    service.sessions.put_focus_selector(
        actor, context_id, session_id,
        SessionSelector(selector_id=uuid4(), purpose="focus_include", node_id=page.id,
                        kind="page", injection_mode="on_demand"), expected_override_version=1,
    )
    basis, _ = service.sessions.prepare_run_basis(actor, context_id, session_id, capability_ids=())
    revision = basis.effective_sources[0].revision_id
    bundle = serialize_history([
        ModelRequest(parts=[UserPromptPart(content="safe question")]),
        ModelResponse(parts=[TextPart(content="safe answer")]),
    ], ("safe", "safe"))
    message = PersistedBusinessMessage(role="assistant", content="source-based conclusion",
                                       retention_state="source_bound", retention_class="source_bound",
                                       source_refs=((page.id, revision),))
    prior = _commit_candidate(session_id).model_copy(update={"basis": basis, "model_history": bundle,
                                                              "assistant_message": message})
    service.sessions.commit_successful_turn(actor, context_id, session_id, prior)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    groups = authorized_history(service, actor, context_id, session_id, run.run_id, fence=1)
    assert len(groups) == 1 and groups[0].sources == ((page.id, revision),)
    ledger = SourceLedger()
    register_selected_history(groups, ledger)
    assert ledger.entries[0].page_id == page.id
    tree.delete_node(actor.owner_id, actor.workspace_id, page.id)
    assert authorized_history(service, actor, context_id, session_id, run.run_id, fence=1) == ()


@pytest.mark.parametrize("obstacle", ["duplicate_call", "omitted"])
def test_history_never_replays_through_an_ineligible_middle_turn(run_admission_db, obstacle):
    from pydantic_ai.messages import ToolReturnPart

    _, actor, context_id, session_id, service = run_admission_db
    for i in range(3):
        prompt = f"question {i}"
        candidate = _commit_candidate(session_id, expected=i, user_text=prompt)
        if i != 1 or obstacle == "duplicate_call":
            call = "repeated" if i else "unique"
            messages = [
                ModelRequest(parts=[UserPromptPart(content=prompt)]),
                ModelResponse(parts=[ToolCallPart(tool_name="safe", args={}, tool_call_id=call)]),
                ModelRequest(parts=[ToolReturnPart(tool_name="safe", content="ok", tool_call_id=call)]),
                ModelResponse(parts=[TextPart(content="done")]),
            ]
            bundle = serialize_history(messages, ("safe",) * len(messages), expected_prompt=prompt)
            candidate = candidate.model_copy(update={
                "model_history": bundle,
                "assistant_message": PersistedBusinessMessage(
                    role="assistant", content="done", retention_state="retained", retention_class="safe",
                ),
            })
        service.sessions.commit_successful_turn(actor, context_id, session_id, candidate)
    run = service.admit(actor, context_id, session_id, uuid4(), capability_ids=())
    start_run(service, actor, context_id, session_id, run.run_id)
    suffix = authorized_history(service, actor, context_id, session_id, run.run_id, fence=1)
    assert [(group.turn_sequence, len(group.messages)) for group in suffix] == [(3, 4)]


def test_history_selection_keeps_complete_newest_turns_in_original_order():
    groups = tuple(HistoryGroup(uuid4(), sequence, ("request", "response")) for sequence in range(1, 5))
    result = select_complete_history(groups, available_tokens=5, count_group=lambda _group: 2)
    assert [item.turn_sequence for item in result] == [3, 4]
    assert all(len(item.messages) == 2 for item in result)
    with pytest.raises(ValueError):
        select_complete_history(groups, available_tokens=5, count_group=lambda _group: -1)
