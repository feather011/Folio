import asyncio
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.editing_operations import ClientEditableAnchor, TextAnchorSegment
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.session_models import RunInputSnapshotRow
from folio.run_service import RunAdmissionConflict
from folio.session_service import SessionSourceUnavailable
from folio.workspaces import WorkspaceService
from tests.db import migrate


@pytest.mark.parametrize(
    ("scope", "writer"),
    [
        ("selection", "apply_frozen_edit"),
        ("cursor", "apply_frozen_edit"),
        ("page_local", "replace_exact_page_text"),
    ],
)
def test_planning_cannot_hide_or_expand_a_narrow_grant(scope, writer):
    from types import SimpleNamespace
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_tools import research_toolset
    from folio.context_domain import SearchPolicy
    from tests.test_research_strategy import setup_state

    _, state = setup_state()
    state.synthesize("exploration_budget")
    model = TestModel(call_tools=[], custom_output_text="bounded")
    policy = SearchPolicy(
        mode_id="editing", scope_mode="workspace", keyword_enabled=True, semantic_enabled=False
    )
    agent = Agent(model, toolsets=[research_toolset(policy, editing_mode=True, candidate_tool_ids=(writer,))])
    deps = SimpleNamespace(research=state, editing_build=None, edit_scope=scope, proposal_candidates=[])
    asyncio.run(agent.run("Revise", deps=deps))
    assert {t.name for t in model.last_model_request_parameters.function_tools} == {writer}
    deps.proposal_candidates.append(object())
    asyncio.run(agent.run("End", deps=deps))
    assert not model.last_model_request_parameters.function_tools


def test_exclusive_edit_scopes_and_plan_binding(database):
    migrate(database)
    engine = build_engine(database)
    owner = uuid4()
    wid = WorkspaceService(engine).ensure_default(owner).id
    actor = ActorIdentity(owner_id=owner, workspace_id=wid)
    runtime = AgentRuntimeService(engine)
    tree = KnowledgeTreeService(engine)
    pid = tree.create_node(owner, wid, NodeCreate(kind="page", title="sample")).id
    tree.save_page(
        owner,
        wid,
        pid,
        PageEdit(
            version=1,
            blocks=[
                dict(
                    id="a",
                    type="paragraph",
                    props={},
                    content=[dict(type="text", text="cat", styles={})],
                    children=[],
                )
            ],
        ),
    )

    def fresh():
        s = runtime.sessions.create_for_workspace(actor)
        return runtime.sessions.set_mode(
            actor, None, s.id, expected_config_version=s.config_version, mode_id="editing"
        ).id

    def anchor(text):
        return ClientEditableAnchor(
            page_id=pid,
            revision_number=2,
            kind="selection" if text else "cursor",
            segments=(
                TextAnchorSegment(
                    block_path=(0,),
                    block_id="a",
                    text_path=("content", 0, "text"),
                    start_cp=0,
                    end_cp=len(text),
                    expected_text=text,
                    expected_hash=sha256(text.encode()).hexdigest(),
                ),
            ),
        )

    tools = {
        "create_page_proposal_candidate",
        "apply_frozen_edit",
        "replace_exact_page_text",
        "create_page_draft_candidate",
    }
    try:
        for requested, target, selected, expected, tool in [
            (None, pid, None, "page_local", "replace_exact_page_text"),
            ("page_local", pid, None, "page_local", "replace_exact_page_text"),
            ("whole", pid, None, "whole", "create_page_proposal_candidate"),
            (None, pid, anchor("cat"), "selection", "apply_frozen_edit"),
            ("cursor", pid, anchor(""), "cursor", "apply_frozen_edit"),
            ("create", None, None, "create", "create_page_draft_candidate"),
        ]:
            sid = fresh()
            submission = uuid4()
            run = runtime.runs.admit(
                actor,
                None,
                sid,
                submission,
                capability_ids=None,
                editable_target_page_id=target,
                editable_anchor=selected,
                edit_scope=requested,
            )
            assert run.basis.edit_scope == expected
            assert set(run.basis.capability_ids) & tools == {tool}
            assert runtime.runs.admit(
                actor,
                None,
                sid,
                submission,
                capability_ids=None,
                editable_target_page_id=pid,
                edit_scope="whole",
            ).duplicate_submission
            with Session(engine) as db:
                assert (
                    db.get(RunInputSnapshotRow, run.basis.context_snapshot_id).basis["edit_scope"] == expected
                )

        sid = fresh()
        for scope, target, selected in [
            ("selection", pid, None),
            ("whole", pid, anchor("cat")),
            ("cursor", pid, anchor("cat")),
            ("whole", None, None),
            ("page_local", pid, anchor("")),
            ("create", pid, None),
        ]:
            with pytest.raises(SessionSourceUnavailable):
                runtime.runs.admit(
                    actor,
                    None,
                    sid,
                    uuid4(),
                    capability_ids=None,
                    editable_target_page_id=target,
                    editable_anchor=selected,
                    edit_scope=scope,
                )
        for invalid in (
            anchor("dog"),
            anchor("cat").model_copy(
                update={"segments": (anchor("cat").segments[0].model_copy(update={"block_path": (-1,)}),)}
            ),
        ):
            with pytest.raises(SessionSourceUnavailable):
                runtime.sessions.prepare_run_basis(
                    actor, None, sid, capability_ids=(), editable_target_page_id=pid, editable_anchor=invalid
                )
        with pytest.raises(RunAdmissionConflict):
            runtime.runs.admit(
                actor,
                None,
                sid,
                uuid4(),
                capability_ids=("create_page_proposal_candidate",),
                editable_target_page_id=pid,
                edit_scope="page_local",
            )
        with pytest.raises(SessionSourceUnavailable):
            runtime.runs.admit(
                actor,
                None,
                sid,
                uuid4(),
                capability_ids=None,
                editable_target_page_id=pid,
                editable_anchor=anchor("cat").model_copy(update={"kind": "cursor"}),
            )
        plan = runtime.research_preparation
        entry = asyncio.run(
            plan.prepare(
                actor,
                None,
                sid,
                "revise",
                preference="direct",
                editable_target_page_id=pid,
                edit_scope="page_local",
            )
        )
        from uuid import UUID
        from folio.agent_runtime.research_plans import PlanUnavailable

        with pytest.raises((PlanUnavailable, RunAdmissionConflict)):
            plan.admit(
                actor,
                None,
                sid,
                uuid4(),
                "revise",
                UUID(entry["handle"]),
                action="direct",
                editable_target_page_id=pid,
                edit_scope="whole",
            )
        def unavailable():
            raise RuntimeError("no planning model")

        runtime.model_factory = unavailable
        fallback = asyncio.run(plan.prepare(actor, None, sid, "revise", editable_target_page_id=pid))
        assert fallback["decision"] == "direct" and fallback["handle"]
        tree.save_page(owner, wid, pid, PageEdit(version=2, blocks=[
            dict(id="a", type="paragraph", props={}, content=[], children=[]),
        ]))
        with pytest.raises(PlanUnavailable):
            plan.admit(actor, None, sid, uuid4(), "revise", UUID(fallback["handle"]),
                       action="direct", editable_target_page_id=pid)
    finally:
        engine.dispose()


@pytest.mark.parametrize("scope", ["selection", "cursor", "page_local", "create", "whole"])
def test_direct_calls_do_not_expand_the_grant(scope):
    from types import SimpleNamespace
    from folio.agent_runtime import tool_adapter as tools
    from folio.agent_runtime.tool_registry import EDIT_TOOL

    target = (
        None
        if scope == "create"
        else SimpleNamespace(
            page_id=uuid4(),
            revision_id=uuid4(),
            anchor=SimpleNamespace(kind=scope) if scope in {"selection", "cursor"} else None,
        )
    )
    deps = SimpleNamespace(
        mode_id="editing",
        editable_target=target,
        edit_scope=scope,
        candidate_tool_ids=tuple(EDIT_TOOL.values()),
        editing_build=None,
        proposal_candidates=[],
        new_page_draft_candidate=None,
    )
    ctx = SimpleNamespace(deps=deps)
    blocked = []
    if scope != "whole":
        blocked.extend(
            [
                tools.stage_markdown_page_proposal(ctx, markdown="untrusted"),
                tools.finalize_planned_page_proposal(ctx),
                tools.create_page_proposal_candidate(ctx, uuid4(), uuid4(), blocks=[]),
            ]
        )
    if scope != "create":
        blocked.extend(
            [
                tools.stage_markdown_page_draft(ctx, title="test", markdown="untrusted"),
                tools.finalize_planned_page_draft(ctx),
            ]
        )
    if scope not in {"selection", "cursor"}:
        blocked.append(tools.apply_frozen_edit(ctx, "replace_text", "untrusted"))
    if scope != "page_local":
        blocked.append(tools.replace_exact_page_text(ctx, "a", "b"))
    if scope not in {"whole", "create"}:
        deps.editing_build = SimpleNamespace(candidate_staged=False)
        blocked.append(tools.stage_markdown_section(ctx, markdown="untrusted"))
    for action in blocked:
        with pytest.raises(PermissionError):
            asyncio.run(action)
    assert not deps.proposal_candidates and deps.new_page_draft_candidate is None
