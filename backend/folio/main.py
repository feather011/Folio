from contextlib import asynccontextmanager
from os import getenv
from typing import Annotated

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints

from .agent import AgentMode, agent_stream
from .auth import LocalWorkspaceAuth
from .knowledge import KnowledgeService, Note, NoteConflict, NoteEdit, build_engine
from .knowledge_tree import knowledge_tree_router
from .markdown_transfer import markdown_router
from .retrieval_api import retrieval_router
from .session_api import workspace_session_router
from .agent_runtime.runtime_api import runtime_router
from .agent_runtime.runtime_service import AgentRuntimeService
from . import session_models  # Register Session tables in the shared ORM metadata.
from . import evidence_models  # Register Evidence/Citation tables in the shared ORM metadata.
from . import proposal_models  # Register Proposal tables in the shared ORM metadata.
from . import research_report_models  # Register Research report save idempotency bindings.
from .curator_relationships import curator_relationship_router
from .curation_api import curation_plan_router
from . import curation_models  # Register CUR-03 plan/action tables in the shared ORM metadata.
from .workspaces import workspace_router


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def create_app(
    database: str | None = None,
    agent_mode: AgentMode | None = None,
    *,
    app_mode: str = "demo",
    local_auth: LocalWorkspaceAuth | None = None,
    agent_runtime: AgentRuntimeService | None = None,
) -> FastAPI:
    if app_mode not in ("workspace", "demo"):
        raise ValueError("FOLIO_APP_MODE must be workspace or demo")
    engine = build_engine(database)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Folio", lifespan=lifespan)

    if app_mode == "workspace":
        auth = local_auth or LocalWorkspaceAuth.from_environment()
        app.include_router(workspace_router(engine, auth))
        app.include_router(curator_relationship_router(engine, auth))
        app.include_router(curation_plan_router(engine, auth))
        app.include_router(knowledge_tree_router(engine, auth))
        app.include_router(markdown_router(engine, auth))
        app.include_router(retrieval_router(engine, auth))
        app.include_router(workspace_session_router(engine, auth))
        app.include_router(runtime_router(engine, auth,
                                          agent_runtime or AgentRuntimeService.from_environment(engine)))

        @app.get("/api/health")
        def workspace_health():
            return {"status": "ok", "app_mode": "workspace", "database": engine.dialect.name}

        return app

    mode = agent_mode or getenv("FOLIO_AGENT_MODE", "mock")
    if mode not in ("mock", "openai"):
        raise ValueError("FOLIO_AGENT_MODE must be mock or openai")
    model_name = getenv("FOLIO_OPENAI_MODEL")
    if mode == "openai" and not (getenv("OPENAI_API_KEY") and model_name):
        raise ValueError("OpenAI mode requires OPENAI_API_KEY and FOLIO_OPENAI_MODEL")
    if mode == "openai":
        # demo 路径也会发起付费请求；不能绕过正式 Runtime 的费用安全门禁。
        raise ValueError("OpenAI mode unavailable without a verified cost gate")

    knowledge = KnowledgeService(engine)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "agent_mode": mode, "database": engine.dialect.name}

    @app.get("/api/notes/sample")
    def sample_note() -> Note:
        return knowledge.read_sample()

    @app.put("/api/notes/sample")
    def save_sample_note(edit: NoteEdit) -> Note:
        try:
            return knowledge.save_sample(edit)
        except NoteConflict as error:
            raise HTTPException(status_code=409, detail="笔记版本已更新，保存前请重新加载。") from error

    @app.post("/api/agent/stream")
    async def stream(request: ChatRequest) -> StreamingResponse:
        return StreamingResponse(
            agent_stream(request.prompt, knowledge.read_sample, mode, model_name),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app(app_mode=getenv("FOLIO_APP_MODE", "workspace"))
