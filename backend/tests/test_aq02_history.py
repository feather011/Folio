"""AQ-02. Actual admission → native execution → commit. Only model output and count scripted."""
import asyncio
import json
from uuid import uuid4

from pydantic_ai.messages import ModelMessagesTypeAdapter, ToolReturnPart, UserPromptPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.request_budget import RequestBudget
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.workspaces import WorkspaceService
from folio.session_models import SessionModelHistoryRow, SessionTurnRow
from tests.db import migrate


def scenario(database, prompts, *, legacy=False, limit=99, change=False):
    migrate(database)
    engine = build_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner,workspace.id,NodeCreate(kind="page",title="Fixture"))
    def save(version):
        tree.save_page(owner,workspace.id,page.id,PageEdit(version=version,blocks=[
            {"id":"p1","type":"paragraph","props":{},"children":[],
             "content":[{"type":"text","text":"red boat","styles":{}}]}
        ]))
    save(1)
    trace=[]
    def users(messages):
        return [p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart)]

    async def script(messages,info):
        texts=users(messages)
        trace.append((texts,str(info.instructions)+str(messages)))
        returns=[p for m in messages for p in m.parts if isinstance(p,ToolReturnPart)]
        name,args=info.output_tools[0].name,{"text":"ok"}
        reading=texts[-1]=="read" or (texts[-1]=="follow" and str(page.id) in trace[-1][1])
        if reading and not returns:
            name,args="read_page",{"page_id":str(page.id)}
        elif reading:
            args={"text":"red boat","citations":[{"anchor_key":"c","offset_cp":8,
                  "source_ids":[returns[-1].content["source_id"]]}]}
        yield {0:DeltaToolCall(name=name,json_args=json.dumps(args))}

    model=FunctionModel(stream_function=script)
    class Counter:
        protocol_version="fixture"
        validated_model_id=model.model_name
        async def count(self,messages,*args):
            return 16000 if len(users(messages))>limit else 100

    runtime=AgentRuntimeService(engine,model_factory=lambda:model,counter_factory=Counter,
                                budget=RequestBudget(16000,2048,512))
    s=runtime.sessions.create_for_workspace(actor)
    sid=runtime.sessions.set_mode(actor,None,s.id,expected_config_version=s.config_version,mode_id="editing").id

    async def steps():
        for idx,prompt in enumerate(prompts):
            if legacy and idx==1:
                with engine.begin() as db:
                    db.execute(update(SessionModelHistoryRow).values(serializer_version=1))
            mentions=()
            if change=="outside" and idx==1:
                other=tree.create_node(owner,workspace.id,NodeCreate(kind="page",title="Other"))
                mentions=((other.id,"page"),)
            elif change=="trash" and idx==1:
                tree.delete_node(owner, workspace.id, page.id)
            elif change and idx==1:
                save(2)
            submission=uuid4()
            admission=runtime.runs.admit(actor,None,sid,submission,capability_ids=None,web_enabled=False,mentions=mentions)
            frames=[json.loads(e) async for e in runtime.events(actor,None,sid,admission,prompt)]
            assert frames[-1]["type"]=="run-completed",frames[-1]
            assert runtime.runs.admit(actor,None,sid,submission,capability_ids=None,web_enabled=False).duplicate_submission
    try:
        with override_allow_model_requests(False):
            asyncio.run(steps())
        with Session(engine) as db:
            rows=db.scalars(select(SessionModelHistoryRow).join(SessionTurnRow,
                SessionModelHistoryRow.turn_id==SessionTurnRow.id).where(SessionTurnRow.session_id==sid)
                .order_by(SessionTurnRow.turn_sequence)).all()
            saved=[(row.serializer_version,users(ModelMessagesTypeAdapter.validate_json(row.payload))
                    if row.payload else row.omission_reason) for row in rows]
        assert len(runtime.sessions.history(actor,None,sid).messages)==len(prompts)*2
        return trace,saved,str(page.id)
    finally:
        engine.dispose()


def test_identical_questions_are_separate_increments(database):
    trace,saved,_=scenario(database,["A","A","C"])
    assert [t[0] for t in trace]==[["A"],["A","A"],["A","A","C"]]
    assert saved==[(2,["A"]),(2,["A"]),(2,["C"])]


def test_budget_retains_contiguous_suffix(database):
    trace,saved,_=scenario(database,["A","B","C"],limit=2)
    assert [t[0] for t in trace]==[["A"],["A","B"],["B","C"]]
    assert saved[-1]==(2,["C"])


def test_v1_is_transcript_only(database):
    trace,saved,_=scenario(database,["A","B","C"],legacy=True)
    assert [t[0] for t in trace]==[["A"],["B"],["B","C"]]
    assert saved==[(1,["A"]),(2,["B"]),(2,["C"])]


def test_pointer_never_replays_answer_or_stale_revision(database):
    trace,saved,page=scenario(database,["read","follow"])
    assert saved[0]==(2,"policy")
    assert trace[-1][0]==["follow"]
    assert page in trace[-2][1] and "red boat" not in trace[-2][1]
    assert "red boat" in trace[-1][1] and saved[-1]==(2,"policy")
    for change in ("revision","outside","trash"):
        trace,_,page=scenario(database,["read","follow"],change=change)
        assert page not in trace[-1][1] and "red boat" not in trace[-1][1]


def test_exact_limit_registers_only_selected_groups_and_never_reexpands():
    from folio.agent_runtime.request_budget import BudgetedModel
    from folio.agent_runtime.source_ledger import SourceLedger
    from folio.run_history import HistoryGroup
    from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart
    from pydantic_ai.models.test import TestModel
    ledger=SourceLedger()
    groups=tuple(HistoryGroup(uuid4(),i,(ModelRequest([UserPromptPart(str(i))]),
                 ModelResponse([TextPart("ok")])),((uuid4(),uuid4()),)) for i in range(1,4))
    class Counter:
        async def count(self,messages,*args):
            return 1000*len(messages)
    async def preflight():
        assert len(ledger.entries)==1
    async def verify():
        guarded=BudgetedModel(TestModel(),Counter(),RequestBudget(5560,2048,512),
                              preflight=preflight,history_groups=groups,history_ledger=ledger)
        for _ in range(2):
            result=await guarded._fit_history([ModelRequest([UserPromptPart("now")])],{},None)
            assert [m.parts[0].content for m in result]==["3","ok","now"]
            assert [e.page_id for e in ledger.entries]==[groups[-1].sources[0][0]]
            assert not ledger.entries[0].evidence_eligible
    asyncio.run(verify())
