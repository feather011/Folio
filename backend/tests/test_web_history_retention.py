import asyncio
import json
from uuid import uuid4

from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.test import TestModel
from sqlalchemy import MetaData, create_engine, select

from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.agent_runtime.web_research import ReadableWebPage
from folio.session_service import SessionApplicationService
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_agent_runtime_service import DeterministicCounter


def test_full_web_page_marker_cannot_persist_in_native_history_messages_events_or_database(tmp_path, monkeypatch):
    database = f"sqlite:///{tmp_path / 'web-history.sqlite3'}"
    migrate(database, "head")
    engine = create_engine(database)
    owner_id = uuid4()
    workspace = WorkspaceService(engine).ensure_default(owner_id)
    actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace.id)
    sessions = SessionApplicationService(engine)
    session = sessions.create_for_workspace(actor)
    marker = "RSA02_FULL_PAGE_BODY_MARKER_7d4f6e"

    class FixtureReader:
        async def read(self, url):
            body = f"A unique page body: {marker} " + ("Safe source sentence. " * 32)
            return ReadableWebPage("fixture", url, url, body, "a" * 64, 1.0)

    monkeypatch.setattr("folio.agent_runtime.web_research.SafeHtmlReader", FixtureReader)

    class ReadThenAnswer(TestModel):
        def __init__(self):
            super().__init__(model_name="rsa-02-web-retention-testmodel")

        def _request(self, messages, _settings, parameters):
            start = max((i for i, message in enumerate(messages)
                         if any(isinstance(part, UserPromptPart) for part in message.parts)), default=0)
            returns = [part for message in messages[start:] for part in message.parts
                       if isinstance(part, ToolReturnPart)]
            if not any(part.tool_name == "web_read" for part in returns):
                return ModelResponse([ToolCallPart("web_read", {"url": "https://example.org/public"})])
            # The model has seen the full body, but this interim slice has no
            # durable external Evidence contract and must fail closed.
            output = parameters.output_tools[0]
            body = f"A unique page body: {marker} " + ("Safe source sentence. " * 32)
            return ModelResponse([ToolCallPart(output.name, {
                "text": body, "outcome": "partial",
                "gaps": ["外部来源尚未进入正式 Evidence"], "conflicts": [], "citations": [],
            })])

    model = ReadThenAnswer()
    runtime = AgentRuntimeService(engine, model_factory=lambda: model,
        counter_factory=lambda: DeterministicCounter(model),
        budget=RequestBudget(max_total_tokens=4000, reserve_output_tokens=500, safety_margin_tokens=200))
    admission = runtime.admit(actor, None, session.id, uuid4())

    async def collect():
        return [json.loads(line) async for line in runtime.events(
            actor, None, session.id, admission, "请读取这个公开页面。",
        )]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "run-failed"
    assert marker not in json.dumps(events, ensure_ascii=False)
    assert sessions.history(actor, None, session.id).messages == ()

    metadata = MetaData()
    metadata.reflect(bind=engine)
    with engine.connect() as connection:
        stored = "\n".join(
            str(row)
            for table in metadata.sorted_tables
            for row in connection.execute(select(table)).all()
        )
    assert marker not in stored
    engine.dispose()
