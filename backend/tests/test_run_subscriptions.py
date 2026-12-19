import asyncio
import json
from uuid import uuid4

import pytest

from folio.agent_runtime.run_subscriptions import LocalRunSubscriptions


def event(run_id, sequence, kind, **payload):
    return json.dumps({'schema_version': 1, 'run_id': str(run_id), 'sequence': sequence,
                       'type': kind, 'payload': payload}) + '\n'


def test_disconnected_subscriber_does_not_cancel_producer_and_can_reattach():
    async def check():
        hub = LocalRunSubscriptions()
        run_id = uuid4()
        release = asyncio.Event()
        finished = asyncio.Event()
        async def source():
            try:
                yield event(run_id, 1, 'tool-started', call_id='c1', name='read_page', args={})
                await release.wait()
                yield event(run_id, 2, 'tool-completed', call_id='c1', result={'status': 'completed'})
                yield event(run_id, 3, 'run-completed')
            finally:
                finished.set()
        first = hub.start(run_id, source())
        assert json.loads(await anext(first))['type'] == 'tool-started'
        await first.aclose()
        assert not finished.is_set()
        second = hub.subscribe(run_id)
        release.set()
        results = [json.loads(item) async for item in second]
        assert [item['type'] for item in results] == ['run-completed']
        assert [item['sequence'] for item in results] == [1]
        assert finished.is_set()
    asyncio.run(check())


def test_one_run_cannot_start_two_producers():
    async def check():
        hub = LocalRunSubscriptions()
        run_id = uuid4()
        async def source():
            await asyncio.Event().wait()
            yield ''
        first = hub.start(run_id, source())
        other = source()
        with pytest.raises(ValueError):
            hub.start(run_id, other)
        await other.aclose()
        await first.aclose()
        await hub.shutdown()
    asyncio.run(check())


def test_slow_subscriber_is_detached_without_stopping_run():
    async def check():
        hub = LocalRunSubscriptions(queue_size=2)
        run_id = uuid4()
        release = asyncio.Event()
        finished = asyncio.Event()
        async def source():
            for number in range(4):
                yield event(run_id, number + 1, 'text-delta', item_id='text', delta='x')
            await release.wait()
            finished.set()
            yield event(run_id, 5, 'run-completed')
        slow = hub.start(run_id, source())
        await asyncio.sleep(0)
        assert not finished.is_set()
        assert [item async for item in slow] == []
        resumed = hub.subscribe(run_id)
        assert resumed is not None
        release.set()
        assert [json.loads(item)['type'] async for item in resumed] == ['run-completed']
        assert finished.is_set()
    asyncio.run(check())


def test_unexpected_producer_error_settles_run_callback_without_leaking_error_text():
    async def check():
        hub = LocalRunSubscriptions()
        run_id = uuid4()
        failures = []
        async def source():
            raise RuntimeError('sensitive provider response')
            yield ''
        async def settle(error):
            failures.append(type(error).__name__)
        subscriber = hub.start(run_id, source(), on_error=settle)
        assert [item async for item in subscriber] == []
        assert failures == ['RuntimeError']
        await hub.shutdown()
    asyncio.run(check())


def test_real_api_disconnect_keeps_fenced_run_and_allows_resubscription(database):
    from pydantic_ai.models.function import FunctionModel
    import httpx
    from sqlalchemy import create_engine
    from folio.agent_runtime.contracts import ActorIdentity
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.runtime_service import AgentRuntimeService
    from folio.auth import LocalWorkspaceAuth
    from folio.main import create_app
    from folio.session_service import SessionApplicationService
    from folio.workspaces import WorkspaceService
    from tests.db import migrate
    from tests.test_agent_request_budget import DeterministicCounter

    migrate(database, 'head')
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    sessions.set_mode(actor, None, session.id, expected_config_version=1, mode_id='curator')

    async def check():
        started, release, response_started = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def stream_model(_messages, _info):
            started.set()
            await release.wait()
            yield 'NO_RECOMMENDATIONS'
        model = FunctionModel(stream_function=stream_model, model_name='offline-subscription')
        runtime = AgentRuntimeService(engine, model_factory=lambda: model,
            counter_factory=lambda: DeterministicCounter(model, [10] * 20), budget=RequestBudget(1000, 100, 20))
        app = create_app(database, app_mode='workspace', local_auth=LocalWorkspaceAuth(owner, 'test-token'),
                         agent_runtime=runtime)
        path = f'/api/workspaces/{workspace.id}/sessions/{session.id}/runs/stream'
        body = json.dumps({'submission_id': str(uuid4()), 'prompt': '检查资料'}).encode()
        scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'},
                 'http_version': '1.1', 'method': 'POST', 'scheme': 'http', 'path': path,
                 'raw_path': path.encode(), 'query_string': b'', 'server': ('127.0.0.1', 80),
                 'client': ('127.0.0.1', 50000), 'headers': [(b'host', b'127.0.0.1'),
                     (b'authorization', b'Bearer test-token'), (b'content-type', b'application/json')]}
        incoming = asyncio.Queue()
        incoming.put_nowait({'type': 'http.request', 'body': body, 'more_body': False})
        captured = {}
        async def receive(): return await incoming.get()
        async def send(message):
            if message['type'] == 'http.response.start':
                captured['headers'] = dict(message['headers'])
                captured['status'] = message['status']
                response_started.set()
            elif message['type'] == 'http.response.body':
                captured.setdefault('body', []).append(message.get('body', b'').decode())
        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.wait_for(response_started.wait(), 10)
        assert captured['status'] == 200, captured['status']
        try:
            await asyncio.wait_for(started.wait(), 10)
        except TimeoutError:
            raise AssertionError(f"model not started; events={captured.get('body', [])}") from None
        run_id = UUID(captured['headers'][b'x-folio-run-id'].decode())
        incoming.put_nowait({'type': 'http.disconnect'})
        await asyncio.wait_for(task, 10)
        assert runtime.runs.status(actor, None, session.id, run_id).status == 'running'
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test',
                                     headers={'Authorization': 'Bearer test-token'}) as client:
            resumed = asyncio.create_task(client.get(
                f'/api/workspaces/{workspace.id}/sessions/{session.id}/runs/{run_id}/events'))
            await asyncio.sleep(0.05)
            release.set()
            response = await asyncio.wait_for(resumed, 10)
        assert response.status_code == 200
        events = [json.loads(item) for item in response.text.splitlines()]
        assert events[-1]['type'] == 'run-completed'
        assert runtime.runs.status(actor, None, session.id, run_id).status == 'succeeded'
        await runtime.subscriptions.shutdown()

    from uuid import UUID
    try:
        asyncio.run(check())
    finally:
        engine.dispose()


def test_cancel_after_admission_before_execution_preserves_cancelled_state(database):
    from pydantic_ai.models.function import FunctionModel
    from sqlalchemy import create_engine
    from folio.agent_runtime.contracts import ActorIdentity
    from folio.agent_runtime.request_budget import RequestBudget
    from folio.agent_runtime.runtime_service import AgentRuntimeService
    from folio.session_service import SessionApplicationService
    from folio.workspaces import WorkspaceService
    from tests.db import migrate
    from tests.test_agent_request_budget import DeterministicCounter

    migrate(database, 'head')
    engine = create_engine(database)
    owner = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner)
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    model = FunctionModel(function=lambda *_: pytest.fail('cancelled run must not invoke the model'))
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model, [10] * 20), budget=RequestBudget(1000, 100, 20))
    admitted = runtime.runs.admit(actor, None, session.id, uuid4(), capability_ids=None)
    assert runtime.cancel(actor, None, session.id, admitted.run_id)
    async def check():
        return [json.loads(line) async for line in runtime.events(actor, None, session.id, admitted, '检查资料')]
    try:
        events = asyncio.run(check())
        assert runtime.runs.status(actor, None, session.id, admitted.run_id).status == 'cancelled'
        assert events[-1]['type'] == 'run-cancelled'
    finally:
        engine.dispose()
