import asyncio
import json
from uuid import uuid4

import pytest
from sqlalchemy import create_engine

from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.contracts import ActorIdentity
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.research_model import research_model, web_research_model
from tests.test_agent_runtime_service import DeterministicCounter


def admit_deep_fixture(runtime, actor, context, session, submission_id, *, web_enabled=None):
    """这些原有用例验证计划式研究，使用实际句柄及冻结依据进入深度路径。"""
    from folio.agent_runtime.research_plans import ResearchPlan
    prompt = '隔离测试的深度研究'
    prep = runtime.research_preparation
    _, _, digest = prep.capture(actor, context, session)
    plan = ResearchPlan(goal=prompt, dimensions=({'id': 'main', 'objective': '索引'},))
    handle = prep.store.put(actor.owner_id, actor.workspace_id, session, prompt, digest, plan, intent='plan')
    return prep.admit(actor, context, session, submission_id, prompt, handle,
                      action='confirm', web_enabled=web_enabled)


@pytest.fixture
def research_db(database, monkeypatch):
    # PostgreSQL Run searches require an explicitly configured Retrieval profile
    # even when this deterministic TestModel exercises keyword-only search.
    # A fixed digest keeps these integration tests independent of the local Ollama
    # installation; model identity is validated by the dedicated Retrieval tests.
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "8" * 64)
    migrate(database, "head")
    engine = create_engine(database, hide_parameters=True)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    tree = KnowledgeTreeService(engine)
    pages = []
    for title, text in [('索引事务',
        '本合成技术文档定义异步索引一致性协议。Page 正文和 IndexJob 意图在同一 PostgreSQL 事务提交，'
        '任一步失败整体回滚，避免正文已更新但丢失索引意图。新 Revision 保存立即撤销旧索引可见性，'
        '未就绪时整个请求退回基础搜索，不混用旧版本。Worker 在事务外批量 Embedding，'
        '只在全部 Chunk 和来源映射完整、期望 Revision 和生命周期仍匹配、fence 有效时原子激活 Generation 指针。'
        '过期 Worker 不能覆盖新代次；失败代次不参与检索，可有限重试。'
        '本方案主张异步构建，业务保存不等待 Embedding，接受构建期的降级搜索。'
        '没有任何十万页面成本、P95 延迟或能耗实测数据。'),
        ('索引比较',
        '本合成技术方案主张同步阻塞索引：每次用户保存必须等待全部索引构建完成才返回，'
        '理由是让保存成功后立即支持最新版本语义检索。它反对异步构建和构建期间降级，'
        '认为这会给用户造成查询能力不稳定。代价是用户保存延迟增加。'
        '这与《索引事务》推荐异步构建的观点不同。两篇都是设计立场，没有性能测量，不能据此裁决哪方更快。')]:
        page = tree.create_node(owner, workspace.id, NodeCreate(kind='page', title=title))
        tree.save_page(owner, workspace.id, page.id, PageEdit(version=1, blocks=[{
            'id': 'main', 'type': 'paragraph', 'props': {}, 'children': [],
            'content': [{'type': 'text', 'text': text, 'styles': {}}]}]))
        pages.append(page)
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace.id)
    session = SessionApplicationService(engine).create_for_workspace(actor)
    yield engine, actor, None, session.id, pages
    engine.dispose()


def test_ordinary_research_reads_and_commits_inline_citation_without_dimension_tools(research_db):
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    engine, actor, context, session, pages = research_db
    seen_tools = []
    seen_instructions = []
    def respond(messages, info):
        seen_tools.extend(tool.name for tool in info.function_tools)
        seen_instructions.append((info.instructions or '') + ' '.join(
            str(part.content) for message in messages for part in message.parts
            if getattr(part, 'part_kind', None) in {'system-prompt', 'instruction'}))
        returns = [part for message in messages for part in message.parts
                   if isinstance(part, ToolReturnPart) and part.tool_name == 'read_page']
        if not returns:
            return ModelResponse(parts=[ToolCallPart('read_page', {'page_id': str(pages[0].id)})])
        alias = returns[-1].content['source_id']
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
            {'text': f'索引意图与正文在同一事务提交。[[cite:{alias}]]'})])
    async def stream(messages, info):
        response = respond(messages, info)
        part = response.parts[0]
        yield {0: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args, ensure_ascii=False))}
    model = FunctionModel(respond, stream_function=stream, model_name='ordinary-research-fixture')
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '索引如何更新？')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events
    assert not {'assess_research_dimension', 'discover_research_dimension', 'finish_research'} & set(seen_tools)
    assert all('assess_research_dimension' not in instruction for instruction in seen_instructions)
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages) == 2 and len(history.messages[-1].citations) == 1
    assert runtime.sessions.resolve_citation(actor, context, session, history.messages[-1].citations[0].citation_id).status == 'available'


@pytest.mark.parametrize('omit_first', [False, True])
def test_deep_research_commits_inline_citation_after_assessment(research_db, omit_first):
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    engine, actor, context, session, pages = research_db
    schemas = []
    def respond(messages, info):
        props = info.output_tools[0].parameters_json_schema.get('properties', {})
        schemas.append(set(props))
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        names = [p.tool_name for p in returns]
        if 'read_page' not in names:
            return ModelResponse(parts=[ToolCallPart('read_page', {'page_id': str(pages[0].id)})])
        alias = next(p.content['source_id'] for p in returns if p.tool_name == 'read_page')
        if 'assess_research_dimension' not in names:
            return ModelResponse(parts=[ToolCallPart('assess_research_dimension', {
                'dimension_id': 'main', 'status': 'covered', 'source_ids': [alias],
                'relevance': '正文解释索引事务', 'quality': '合成资料', 'consistency': '一致', 'gap': ''})])
        if 'finish_research' not in names:
            return ModelResponse(parts=[ToolCallPart('finish_research', {'reason': 'sufficient_evidence'})])
        if omit_first and not any(isinstance(p, ToolCallPart) and p.tool_name == info.output_tools[0].name
                                  for m in messages for p in m.parts):
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
                {'text': '索引意图与正文在同一事务提交。'})])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
            {'text': f'索引意图与正文在同一事务提交。[[cite:{alias}]]'})])
    async def stream(messages, info):
        part = respond(messages, info).parts[0]
        yield {0: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args, ensure_ascii=False))}
    model = FunctionModel(respond, stream_function=stream, model_name='deep-research-inline-fixture')
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '索引如何更新？')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events
    assert all({'text', 'external_quotes'} <= props and not {'outcome', 'assessments', 'citations'} & props
               for props in schemas)
    if omit_first:
        assert len(schemas) >= 5  # 忽略评估中选定来源的回答必须先被拒绝，再允许模型纠正。
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages[-1].citations) == 1
    assert '研究状态：完成' in history.messages[-1].content
    assert runtime.sessions.resolve_citation(actor, context, session, history.messages[-1].citations[0].citation_id).status == 'available'


def test_ordinary_research_commits_exact_external_excerpt(research_db, monkeypatch):
    from hashlib import sha256
    from time import time
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    from folio.agent_runtime import web_research
    from folio.agent_runtime.web_research import ReadableWebPage
    engine, actor, context, session, _ = research_db
    quote = '公开资料中的精确测试原句。'
    class Reader:
        async def read(self, url):
            return ReadableWebPage('公开资料', url, url, quote, sha256(quote.encode()).hexdigest(), time())
    monkeypatch.setattr(web_research, 'SafeHtmlReader', Reader)
    def respond(messages, info):
        returns = [part for message in messages for part in message.parts
                   if isinstance(part, ToolReturnPart) and part.tool_name == 'web_read']
        if not returns:
            return ModelResponse(parts=[ToolCallPart('web_read', {'target': 'https://example.test/a'})])
        alias = returns[-1].content['source_id']
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
            {'text': f'资料说明测试要求。[[cite:{alias}]]',
             'external_quotes': [{'source_id': alias, 'quote': quote}]})])
    async def stream(messages, info):
        part = respond(messages, info).parts[0]
        yield {0: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args, ensure_ascii=False))}
    model = FunctionModel(respond, stream_function=stream, model_name='ordinary-web-fixture')
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, context, session, uuid4(), web_enabled=True)
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '说明测试要求')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events
    history = runtime.sessions.history(actor, context, session)
    resolved = runtime.sessions.resolve_citation(actor, context, session, history.messages[-1].citations[0].citation_id)
    assert resolved.status == 'available' and resolved.external_sources[0].excerpts[0].quote == quote


def test_ordinary_research_can_report_insufficient_evidence_without_fabricating_sources(research_db):
    from pydantic_ai.messages import ToolReturnPart
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    engine, actor, context, session, _ = research_db
    async def stream(messages, info):
        returns = [part for message in messages for part in message.parts
                   if isinstance(part, ToolReturnPart) and part.tool_name == 'search_keywords']
        if not returns:
            yield {0: DeltaToolCall(name='search_keywords', json_args=json.dumps({'query': '不存在的测试词条'}))}
        else:
            assert not returns[-1].content['candidates']
            yield {0: DeltaToolCall(name=info.output_tools[0].name,
                json_args=json.dumps({'text': '当前知识库没有找到足够证据。'}, ensure_ascii=False))}
    model = FunctionModel(stream_function=stream, model_name='ordinary-no-answer')
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '有什么数据？')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events
    history = runtime.sessions.history(actor, context, session)
    assert '没有找到足够证据' in history.messages[-1].content
    assert not history.messages[-1].citations


def test_ordinary_suggestion_does_not_start_another_run(research_db):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session
    from folio.run_models import AgentRunRow
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    engine, actor, context, session, _ = research_db
    async def stream(_messages, info):
        yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args=json.dumps({
            'text': '如果需要进一步比较，可以选择深度研究。'}, ensure_ascii=False))}
    model = FunctionModel(stream_function=stream, model_name='ordinary-suggestion')
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = runtime.admit(actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '先看看')]
    assert asyncio.run(run())[-1]['type'] == 'run-completed'
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(AgentRunRow)) == 1


@pytest.mark.parametrize('variant', ['sufficient', 'missing', 'conflict', 'discovery'])
def test_real_domain_research_changes_behavior_with_evidence(research_db, variant):
    engine, actor, context, session, _ = research_db
    calls = []
    model = research_model(variant=variant, query='不存在的量化基准' if variant == 'missing' else '索引', calls=calls, deep=True)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '研究索引可靠性')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events
    progress = [e['payload'] for e in events if e['type'] == 'research-progress']
    assert progress[-1]['action'] == 'stopped'
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages) == 2
    searches = [args for name, args in calls if name == 'search_keywords']
    if variant == 'missing':
        assert len(searches) == 2 and searches[0] != searches[1]
        assert progress[-1]['outcome'] == 'partial'
        assert '资料不足' in history.messages[-1].content
    else:
        assert len(searches) == (2 if variant == 'discovery' else 1)
        assert history.messages[-1].citations
        assert progress[-1]['outcome'] == 'complete'
    assert not any(name == 'create_page_proposal_candidate' for name, _ in calls)
    if variant == 'discovery':
        assert any(name == 'discover_research_dimension' for name, _ in calls)


def test_research_can_persist_a_search_gap_without_fabricating_citations(research_db):
    engine, actor, context, session, pages = research_db
    model = research_model(variant='browse_missing', query='FOLIO-Z9 私有事故金额', deep=True)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())

    async def run():
        return [json.loads(line) async for line in runtime.events(
            actor, context, session, admission, '工作区是否记录了 FOLIO-Z9 私有事故金额？')]

    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', tuple(events[-1].keys())
    assistant = runtime.sessions.history(actor, context, session).messages[-1]
    assert assistant.retention_state == 'source_bound'
    assert not assistant.citations
    from folio.knowledge_tree import PageRevisionRow, WorkspaceNodeRow
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        expected_refs = {(item.id, db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == item.id,
            PageRevisionRow.revision == db.get(WorkspaceNodeRow, item.id).current_revision))) for item in pages}
    assert set(assistant.source_refs) == expected_refs
    assert '资料不足' in assistant.content


@pytest.mark.parametrize('revocation', ['trash_page', 'permanent_delete'])
@pytest.mark.parametrize('deep', [False, True], ids=['ordinary', 'deep'])
def test_postgresql_research_revocation_during_model_call_denies_commit(research_db, revocation, deep):
    """模型调用不持锁；返回后必须重新验权，不能提交已经撤权的资料。"""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from pydantic_ai.messages import ToolReturnPart

    engine, actor, context, session, pages = research_db
    if engine.dialect.name != 'postgresql':
        pytest.skip('Real Workspace row-lock semantics require PostgreSQL')
    model = research_model(query='索引', deep=deep)
    original = model._request
    reading = Event()
    proceed = Event()
    once = False
    read_page_id = []
    read_source_alias = []

    def paused_request(messages, settings, parameters):
        nonlocal once
        if not once and any(isinstance(part, ToolReturnPart) and part.tool_name == 'read_page'
                            for message in messages for part in message.parts):
            once = True
            read_page_id.append(next(part.content['page_id'] for message in messages for part in message.parts
                                     if isinstance(part, ToolReturnPart) and part.tool_name == 'read_page'))
            read_source_alias.append(next(part.content['source_id'] for message in messages for part in message.parts
                                          if isinstance(part, ToolReturnPart) and part.tool_name == 'read_page'))
            reading.set()
            if not proceed.wait(15):
                raise RuntimeError('test synchronization timed out')
        return original(messages, settings, parameters)

    model._request = paused_request
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = (admit_deep_fixture(runtime, actor, context, session, uuid4()) if deep
                 else runtime.admit(actor, context, session, uuid4()))

    async def consume():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '研究索引可靠性')]

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lambda: asyncio.run(consume()))
        try:
            assert reading.wait(15), 'Run did not reach a Page read'
            assert read_source_alias[0].startswith('s') and len(read_source_alias[0]) == 17
            from uuid import UUID
            knowledge = KnowledgeTreeService(engine)
            knowledge.delete_node(actor.owner_id, actor.workspace_id, UUID(read_page_id[0]))
            if revocation == 'permanent_delete':
                preview = knowledge.preview_empty_trash(actor.owner_id, actor.workspace_id)
                knowledge.empty_trash(actor.owner_id, actor.workspace_id, preview.confirmation)
        finally:
            proceed.set()
        events = future.result(timeout=30)

    assert events[-1]['type'] == 'run-failed'
    assert runtime.sessions.history(actor, context, session).messages == ()


def test_chat_source_binding_covers_all_formal_sources_exposed_by_browse(research_db):
    """A chat Citation may be narrow; the durable source manifest remains conservative."""
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.test import TestModel

    engine, actor, context, session, pages = research_db

    class BrowseThenCiteOneModel(TestModel):
        def __init__(self):
            super().__init__(model_name='folio-chat-source-manifest-testmodel')

        def _request(self, messages, _settings, parameters):
            output = parameters.output_tools[0]
            returns = [part for message in messages for part in message.parts
                       if isinstance(part, ToolReturnPart)]
            names = [part.tool_name for part in returns]

            def call(name, args):
                return ModelResponse([ToolCallPart(name, args)])

            if 'browse_knowledge_tree' not in names:
                return call('browse_knowledge_tree', {})
            if 'search_keywords' not in names:
                return call('search_keywords', {'query': '索引事务'})
            searches = [part.content for part in returns if part.tool_name == 'search_keywords']
            candidates = [item for result in searches for item in result['candidates']]
            if 'read_page' not in names:
                return call('read_page', {'page_id': candidates[0]['page_id']})
            read = next(part.content for part in returns if part.tool_name == 'read_page')
            if 'assess_research_dimension' not in names:
                return call('assess_research_dimension', {
                    'dimension_id': 'main', 'status': 'covered', 'source_ids': [read['source_id']],
                    'relevance': '已读取一份支持结论的资料', 'quality': '精确正文',
                    'consistency': '无冲突', 'gap': '', 'conflict_sources': [],
                })
            if 'finish_research' not in names:
                return call('finish_research', {'reason': 'sufficient_evidence'})
            text = '索引事务意图与正文一起提交。'
            return call(output.name, {
                'text': text + '[[cite:' + read['source_id'] + ']]',
            })

    model = BrowseThenCiteOneModel()
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())

    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission,
                                                                  '索引事务有什么特点？')]

    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events[-1]
    assistant = runtime.sessions.history(actor, context, session).messages[-1]
    assert len(assistant.citations) == 1
    from folio.knowledge_tree import PageRevisionRow, WorkspaceNodeRow
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        expected_refs = {(page.id, db.scalar(select(PageRevisionRow.revision_id).where(
            PageRevisionRow.page_id == page.id,
            PageRevisionRow.revision == db.get(WorkspaceNodeRow, page.id).current_revision))) for page in pages}
    assert set(assistant.source_refs) == expected_refs


def test_research_recovers_from_repeated_source_validation_feedback(research_db):
    """Core output retries recover when the model first cites unknown source IDs."""
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.test import TestModel

    engine, actor, context, session, _ = research_db

    class CorrectingModel(TestModel):
        def __init__(self):
            super().__init__(model_name='folio-research-retry-testmodel')
            self.output_attempts_seen = []

        def _request(self, messages, _settings, parameters):
            all_parts = [part for message in messages for part in message.parts]
            returns = [part for part in all_parts if isinstance(part, ToolReturnPart)]
            names = [part.tool_name for part in returns]

            def call(name, args):
                return ModelResponse([ToolCallPart(name, args)])

            output = parameters.output_tools[0]
            output_attempts = sum(isinstance(part, ToolCallPart) and part.tool_name == output.name
                                  for part in all_parts)
            self.output_attempts_seen.append(output_attempts)
            function_names = {tool.name for tool in parameters.function_tools}
            searches = [part.content for part in returns if part.tool_name == 'search_keywords']
            if not searches:
                return call('search_keywords', {'query': '索引事务', 'dimension_id': 'main'})
            candidates = [candidate for result in searches for candidate in result['candidates']]
            reads = [part.content for part in returns if part.tool_name == 'read_page']
            if not reads:
                return call('read_page', {'page_id': candidates[0]['page_id'], 'dimension_id': 'main'})
            source_id = reads[0]['source_id']
            if 'assess_research_dimension' not in names:
                return call('assess_research_dimension', {
                    'dimension_id': 'main', 'status': 'covered', 'source_ids': [source_id],
                    'relevance': '读取的正文回答了索引一致性问题', 'quality': '来自授权的精确 Page Revision',
                    'consistency': '一致', 'gap': '', 'conflict_sources': []})
            if 'finish_research' in function_names and 'finish_research' not in names:
                return call('finish_research', {'reason': 'sufficient_evidence'})
            text = '正文和索引意图在同一事务提交，完整代次才会激活。'
            cited_source = source_id if output_attempts >= 2 else str(uuid4())
            return call(output.name, {'text': text + '[[cite:' + cited_source + ']]'})

    model = CorrectingModel()
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())

    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission,
                                                                  '直接回答索引事务一致性')]

    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', events[-1]
    assert max(model.output_attempts_seen) >= 2
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages) == 2
    assert history.messages[-1].citations


@pytest.mark.parametrize('hard_failure', [False, True])
def test_soft_budget_can_commit_partial_but_hard_budget_cannot(research_db, monkeypatch, hard_failure):
    from pydantic_ai.models.test import TestModel
    from folio.agent_runtime.research_strategy import ResearchState
    engine, actor, context, session, _ = research_db
    original = ResearchState.before_model_request
    def limited(self, *args, **kwargs):
        self.max_exploration_requests = 0
        return original(self, *args, **kwargs)
    monkeypatch.setattr(ResearchState, 'before_model_request', limited)
    model = TestModel(call_tools=[], custom_output_args={'text': '探索额度已结束，尚未取得资料。'})
    class Counter(DeterministicCounter):
        async def count(self, *_args):
            return 100_000 if hard_failure else 10
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: Counter(model), budget=RequestBudget(16000, 2000, 500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '预算边界验证')]
    events = asyncio.run(run())
    assert events[-1]['type'] == ('run-failed' if hard_failure else 'run-completed')
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages) == (0 if hard_failure else 2)


def test_changed_nonmatching_page_invalidates_entire_research_search(research_db):
    from folio.source_access import SourceUnavailable
    from folio.agent_runtime.run_domain import RunState
    engine, actor, context, session, pages = research_db
    model = research_model(deep=True)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model), budget=RequestBudget(16000, 2000, 500))
    tree = KnowledgeTreeService(engine)
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())
    for target in (RunState.PREPARING, RunState.RUNNING):
        runtime.runs.transition(actor, context, session, admission.run_id, fence=1, target=target)
    old = tree.read_page(actor.owner_id, actor.workspace_id, pages[1].id)
    tree.save_page(actor.owner_id, actor.workspace_id, pages[1].id, PageEdit(version=old.version, blocks=[{
        'id': 'changed', 'type': 'paragraph', 'props': {}, 'children': [],
        'content': [{'type': 'text', 'text': '这页不包含查询词', 'styles': {}}]}]))
    with pytest.raises(SourceUnavailable):
        runtime.gateway.search(actor, context, session, admission.run_id, fence=1, method='keyword', query='同一')


def test_research_turn_evidence_failure_rolls_back_all_formal_records(research_db, monkeypatch):
    from folio.evidence_service import EvidencePersistenceService
    from folio.evidence_models import EvidenceRecordRow, CitationRow
    from folio.session_models import SessionTurnRow, SessionMessageRow
    from sqlalchemy import select, func
    from sqlalchemy.orm import Session
    engine, actor, context, session, _ = research_db
    original = EvidencePersistenceService.persist_successful_turn
    def fail_after_writes(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise RuntimeError('isolated deterministic fault after Evidence writes')
    monkeypatch.setattr(EvidencePersistenceService, 'persist_successful_turn', fail_after_writes)
    model = research_model(deep=True)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model), budget=RequestBudget(16000, 2000, 500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4())
    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission, '研究索引')]
    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-failed'
    assert runtime.sessions.history(actor, context, session).messages == ()
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(SessionTurnRow)) == 0
        assert db.scalar(select(func.count()).select_from(SessionMessageRow)) == 0
        assert db.scalar(select(func.count()).select_from(EvidenceRecordRow)) == 0
        assert db.scalar(select(func.count()).select_from(CitationRow)) == 0


def test_research_web_read_is_assessed_cited_and_persisted_as_external_evidence(research_db, monkeypatch):
    from hashlib import sha256
    from time import time

    from folio.agent_runtime import web_research
    from folio.agent_runtime.web_research import ReadableWebPage, WebSearchHit

    engine, actor, context, session, _ = research_db
    quote = 'RSA02_EXTERNAL_READ_QUOTE'
    body = f'已读取的公开页面包含这段可验证原文：{quote}。'

    class FixedFreeSearcher:
        async def search(self, _query):
            return 'free-test', [WebSearchHit(
                'free-test', '公开研究页面', 'https://public.example.test/research', '未验证搜索线索',
            )]

    class FixedSafeReader:
        async def read(self, url):
            return ReadableWebPage('公开研究页面', url, url, body,
                sha256(body.encode('utf-8')).hexdigest(), time())

    monkeypatch.setattr(web_research, 'FreeWebSearch', FixedFreeSearcher)
    monkeypatch.setattr(web_research, 'SafeHtmlReader', FixedSafeReader)
    model = web_research_model(quote=quote, deep=True)
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=16000, reserve_output_tokens=2000, safety_margin_tokens=500))
    admission = admit_deep_fixture(runtime, actor, context, session, uuid4(), web_enabled=True)

    async def run():
        return [json.loads(line) async for line in runtime.events(actor, context, session, admission,
                                                                  '直接回答：请搜索公开网页并引用原文。')]

    events = asyncio.run(run())
    assert events[-1]['type'] == 'run-completed', model.safe_outcomes
    history = runtime.sessions.history(actor, context, session)
    assert len(history.messages) == 2
    assert history.messages[-1].citations
    citation = history.messages[-1].citations[0]
    assert citation.external_source_ids
    resolved = runtime.sessions.resolve_citation(actor, context, session, citation.citation_id)
    assert resolved.status == 'available'
    assert resolved.external_sources[0].excerpts[0].quote == quote
    assert quote not in history.messages[-1].content
