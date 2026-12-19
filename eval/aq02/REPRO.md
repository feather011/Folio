# AQ-02 · V1 确定性复现与单变量对照

在仓库根目录用项目 Python 执行下方唯一的 Python 代码块。命令从本文读取代码，未安装项目依赖时不得以替代模型跳过。适用于 94266eede782b58ecfd0fdfa31ab8a06821825f9 的基线取证，验证的是原缺陷能够出现，修复后要另写相反断言。

```powershell
backend/.venv/Scripts/python.exe -B -X utf8 -c "from pathlib import Path; exec(Path('eval/aq02/REPRO.md').read_text('utf-8').rsplit('~~~python', 1)[1].split('~~~')[0])"
```

## 2026-12-12 观测

项目 Python 3.12.12、Pydantic AI 2.77.0、Harness 0.77.0。默认关闭模型网络请求，FunctionModel 指定动作，Token 计数为固定测试值。临时 SQLite 从空库迁移至 head，每组使用不同 owner、Workspace 和新会话。执行真实准入、原生循环、工具、流和成功 Turn 事务。没有执行 HTTP、浏览器、真实 Provider、PostgreSQL 或成本评测。

|实验|请求中的用户消息|all / new 消息数|原生包与数据库|
|---|---|---|---|
|安全轮 A|A|3 / 3|完整 3|
|安全轮 B|A B|6 / 3|完整 6，已经包含 A|
|安全轮 C|A A B C|10 / 3|4 次调用只有 3 个不同调用 ID，protocol_incomplete，包为 0|
|只改保存视图的 A、B、C|A → A B → A B C|3 / 3、6 / 3、8 / 3|完整 3、3、3，第三轮 3 个 ID 互异|
|真实 read_page 后引用，再续问|read → read → follow|5 / 5、3 / 3|引用和 source_bound 消息存在，前轮按 policy 省略。下轮没有前轮用户内容、工具返回、原文或目标 Page ID|
|新建、无锚点页面|各一次|各 3 / 3|新建只暴露草稿。已有页面同时暴露全文与精确替换|
|选区、光标|各两次请求|各 5 / 5|两者都能看到锚点和整页工具。两份 pending，候选仅一段 blue boat，原文第二段 retain me 在候选中消失。知识库版本仍为 2|

**判读。** 原假设简单相加得到第三轮 12 条，第一次断言失败，实测 10 条。原生框架会处理相邻请求边界，不能靠历史长度切片。真实调用 ID、用户输入和增量可序列化性分别断言。脚本对照组只在成功提交回调提供增量视图，未更改磁盘上的 Runtime，也未绕开源内容政策。它证明重复前缀的成因，不能证明所有 Provider 的增量都完整。续问缺少定位线索是现有选择性留存的效果，绝不能直接回放旧正文。范围实验是主动提交越界参数的确定性反例，未估计真实模型误选率，也未发生未确认写入。

关键位置见 `backend/folio/agent_runtime/runtime_service.py:186–200,599–609`、`backend/folio/run_history.py:26–105`、`backend/folio/session_model_history.py:32–86`、`backend/folio/agent_runtime/tool_adapter.py:515–545,1440–1469` 和安装包 `pydantic_ai/run.py:1229–1276`。本脚本不打印随机标识、密钥或业务数据。

~~~python
import asyncio
import json
import sys
from unittest.mock import patch
import os
os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
sys.path.insert(0, str(Path("backend").resolve()))

from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.messages import UserPromptPart, ToolReturnPart, ToolCallPart
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.editing_operations import ClientEditableAnchor, TextAnchorSegment
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow
from folio.workspaces import WorkspaceService
from folio.session_models import SessionModelHistoryRow, SessionTurnRow, SessionMessageRow
from folio.proposal_models import ProposalRow
from folio.evidence_models import CitationRow
from tests.db import migrate

from folio.agent_runtime import runtime_service
from folio.session_model_history import serialize_history

# 仅在本进程旁观原生结果，传回同一个对象，不改变持久化选择。
stream = runtime_service.stream_product_run
sizes = []
control = False
class IncrementOnly:
    # 对照组仅改变交给原生历史序列化器的消息视图。
    def __init__(self, result):
        self.result = result
    def __getattr__(self, name):
        return getattr(self.result, name)
    def all_messages(self):
        return self.result.new_messages()
async def observed(*args, commit_result, **kwargs):
    async def capture(result):
        new = result.new_messages()
        sizes.append((len(result.all_messages()), len(new)))
        if len(sizes) <= 3:
            calls = [p.tool_call_id for m in result.all_messages() for p in m.parts if isinstance(p, ToolCallPart)]
            print("calls/unique", len(calls), len(set(calls)))
            assert len(set(calls)) == len(sizes)
            assert len(calls) == (4 if len(sizes) == 3 and not control else len(sizes))
            assert [p.content for m in new for p in m.parts if isinstance(p, UserPromptPart)] == ["ABC"[len(sizes)-1]]
            assert serialize_history(new, ("safe",) * len(new)).retention_state == "complete"
        await commit_result(IncrementOnly(result) if control else result)
    async for frame in stream(*args, commit_result=capture, **kwargs):
        yield frame

class Counter:
    protocol_version = "fixture-only"
    async def count(self, *_):
        return 10

async def exercise(engine):
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace.id)
    tree = KnowledgeTreeService(engine)
    page = tree.create_node(owner, workspace.id, NodeCreate(kind="page", title="Fixture"))
    tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[
        {"id": key, "type": "paragraph", "props": {}, "children": [],
         "content": [{"type": "text", "text": text, "styles": {}}]}
        for key, text in [("p1", "red boat"), ("p2", "retain me")]
    ]))
    anchor = ClientEditableAnchor(page_id=page.id, revision_number=2, kind="selection", segments=(
        TextAnchorSegment(block_path=(0,), block_id="p1", text_path=("content", 0, "text"),
                          start_cp=0, end_cp=3, expected_text="red", expected_hash=sha256(b"red").hexdigest()),
    ))
    trace = []
    bundles = []
    candidate_tools = {}
    async def script(messages, info):
        parts = [p for m in messages for p in m.parts]
        users = [p.content for p in parts if isinstance(p, UserPromptPart)]
        trace.append(users)
        tools = sorted(t.name for t in info.function_tools)
        returns = [p for p in parts if isinstance(p, ToolReturnPart)]
        name, args = info.output_tools[0].name, {"text": "ok"}
        if users[-1] == "read" and not returns:
            name, args = "read_page", {"page_id": str(page.id)}
        elif users[-1] == "read":
            args = {"text": "red boat", "citations": [
                {"anchor_key": "c", "offset_cp": 8, "source_ids": [returns[-1].content["source_id"]]}]}
        elif users[-1] == "follow":
            assert len(users) == 1 and not returns
            assert all(x not in str(info.instructions) + str(messages)
                       for x in ("red boat", "retain me", str(page.id)))
        elif users[-1] in ("selection", "cursor", "page", "new") and not returns:
            candidate_tools[users[-1]] = [t for t in tools if t not in
                ("browse_knowledge_tree", "create_evidence_candidate", "read_page", "search_keywords",
                 "search_semantic", "assess_research")]
        if users[-1] in ("selection", "cursor") and not returns:
            name, args = "create_page_proposal_candidate", {"markdown": "blue boat"}
        if users[-1] == "selection" and returns:
            assert returns[-1].tool_name == "create_page_proposal_candidate"
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args))}

    model = FunctionModel(stream_function=script)
    counter = Counter()
    counter.validated_model_id = model.model_name
    runtime = AgentRuntimeService(engine, model_factory=lambda: model, counter_factory=lambda: counter,
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2048, safety_margin_tokens=512))
    def fresh():
        s = runtime.sessions.create_for_workspace(actor)
        return runtime.sessions.set_mode(actor, None, s.id, expected_config_version=s.config_version,
                                         mode_id="editing").id

    async def run(sid, question, **kwargs):
        admission = runtime.runs.admit(actor, None, sid, uuid4(), capability_ids=None, web_enabled=False, **kwargs)
        events = [json.loads(e) async for e in runtime.events(actor, None, sid, admission, question)]
        assert events[-1]["type"] == "run-completed", events[-1]["type"]
        with Session(engine) as db:
            rows = db.scalars(select(SessionModelHistoryRow).join(
                SessionTurnRow, SessionModelHistoryRow.turn_id == SessionTurnRow.id
            ).where(SessionTurnRow.session_id == sid).order_by(SessionTurnRow.turn_sequence)).all()
            bundles.append((question, rows[-1].retention_state, rows[-1].message_count, rows[-1].omission_reason))

    session = fresh()
    for question in "ABC":
        await run(session, question)
    if control:
        print("increment-only", trace, sizes, bundles)
        assert trace == [["A"], ["A","B"], ["A","B","C"]]
        assert [r[2] for r in bundles] == [3,3,3]
        return
    follow = fresh()
    await run(follow, "read")
    await run(follow, "follow")
    with Session(engine) as db:
        assert db.scalar(select(CitationRow).where(CitationRow.session_id == follow))
        prior = db.scalars(select(SessionMessageRow).where(
            SessionMessageRow.session_id == follow, SessionMessageRow.retention_class == "source_bound")).one()
        assert prior.role == "assistant" and prior.content == "red boat"
    await run(fresh(), "new")
    await run(fresh(), "page", editable_target_page_id=page.id)
    await run(fresh(), "selection", editable_target_page_id=page.id, editable_anchor=anchor)
    cp = anchor.segments[0].model_copy(update=dict(end_cp=0, expected_text="", expected_hash=sha256(b"").hexdigest()))
    cursor = ClientEditableAnchor(page_id=page.id, revision_number=2, kind="cursor", segments=(cp,))
    await run(fresh(), "cursor", editable_target_page_id=page.id, editable_anchor=cursor)
    with Session(engine) as db:
        proposals = db.scalars(select(ProposalRow)).all()
        assert len(proposals) == 2
        for proposal in proposals:
            assert proposal.status == "pending" and proposal.accepted_revision_id is None
            assert proposal.base_revision_id == db.get(PageRevisionRow, (page.id, 2)).revision_id
            assert len(proposal.candidate_blocks) == 1
            assert proposal.candidate_blocks[0]["content"][0]["text"] == "blue boat"
        versions = db.scalars(select(PageRevisionRow).where(PageRevisionRow.page_id == page.id)).all()
        assert len(versions) == 2
    print("inputs", trace)
    print("all/new", sizes)
    print("bundles", bundles)
    print("tools", candidate_tools)
    print("pending", len(proposals), "revision_count", len(versions))
    assert trace[:3] == [["A"], ["A","B"], ["A","A","B","C"]]
    assert sizes[:3] == [(3,3),(6,3),(10,3)]
    assert [r[2] for r in bundles[:4]] == [3,6,0,0]
    assert bundles[2][3] == "protocol_incomplete" and bundles[3][3] == "policy"
    assert candidate_tools["new"] == ["create_page_draft_candidate"]
    assert candidate_tools["page"] == ["create_page_proposal_candidate", "replace_exact_page_text"]
    assert candidate_tools["selection"] == candidate_tools["cursor"]
    assert {"apply_frozen_edit", "create_page_proposal_candidate"} <= set(candidate_tools["selection"])

with TemporaryDirectory(prefix="folio-aq02-") as tmp, override_allow_model_requests(False):
    url = "sqlite:///" + (Path(tmp) / "probe.db").as_posix()
    migrate(url)
    engine = build_engine(url)
    try:
        with patch.object(runtime_service, "stream_product_run", observed):
            asyncio.run(exercise(engine))
            sizes.clear()
            control = True
            asyncio.run(exercise(engine))
    finally:
        engine.dispose()
~~~
