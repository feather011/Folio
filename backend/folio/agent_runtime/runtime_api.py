"""Authenticated Session Run API. Runtime remains unavailable until a real provider and budget are configured."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..auth import LocalWorkspaceAuth, workspace_owner_dependency
from ..session_service import SessionContextSnapshotIncomplete, SessionNotFound, SessionSourceUnavailable
from .contracts import ActorIdentity, make_event
from .runtime_service import AgentRuntimeService, RuntimeUnavailable
from .product_stream import FAILURE_MESSAGES
from .stream import encode_event
from ..run_service import RunAdmissionConflict, RunAdmissionService
from ..session_service import SessionApplicationService
from .research_plans import ResearchPlan, PlanUnavailable
from .editing_operations import ClientEditableAnchor, EditScope


class TransientRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["editor_current", "editor_selection", "pasted_text"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]


class RunMention(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: UUID
    kind: Literal["page", "folder"]


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submission_id: UUID
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    transient_inputs: tuple[TransientRunInput, ...] = Field(default=(), max_length=4)
    mentions: tuple[RunMention, ...] = Field(default=(), max_length=100)
    plan_handle: UUID | None = None
    plan_action: Literal['confirm', 'skip', 'direct'] = 'confirm'
    plan_version: int = Field(default=1, ge=1)
    plan: ResearchPlan | None = None
    web_enabled: bool | None = None
    editable_target_page_id: UUID | None = None
    editable_anchor: ClientEditableAnchor | None = None
    edit_scope: EditScope | None = None

    @model_validator(mode="after")
    def bound_transient_bytes(self):
        if sum(len(item.text.encode("utf-8")) for item in self.transient_inputs) > 40_000:
            raise ValueError("Transient input exceeds the request limit.")
        return self


class PrepareResearchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    preference: Literal['direct', 'plan'] | None = None
    mentions: tuple[RunMention, ...] = Field(default=(), max_length=100)
    editable_target_page_id: UUID | None = None
    editable_anchor: ClientEditableAnchor | None = None
    edit_scope: EditScope | None = None


def runtime_router(engine: Any, auth: LocalWorkspaceAuth | None,
                   runtime: AgentRuntimeService | None = None) -> APIRouter:
    service = runtime or AgentRuntimeService.from_environment(engine)
    runs = service.runs if service is not None else RunAdmissionService(
        engine, SessionApplicationService(engine), process_instance_id=UUID(int=0),
    )
    require_owner = workspace_owner_dependency(auth)
    Owner = Annotated[UUID, Depends(require_owner)]
    async def prepare_research(workspace_id: UUID, context_id: UUID, session_id: UUID,
                               owner_id: Owner, request: PrepareResearchRequest):
        if not service.enabled:
            raise HTTPException(status_code=503, detail='Runtime unavailable.')
        try:
            return await service.research_preparation.prepare(
                ActorIdentity(owner_id=owner_id, workspace_id=workspace_id), context_id, session_id,
                request.prompt, preference=request.preference,
                mentions=tuple((item.node_id, item.kind) for item in request.mentions),
                editable_target_page_id=request.editable_target_page_id,
                editable_anchor=request.editable_anchor, edit_scope=request.edit_scope,
            )
        except PlanUnavailable as error:
            raise HTTPException(status_code=409, detail={'code': 'plan_unavailable', 'message': str(error)}) from None
        except (SessionNotFound, SessionSourceUnavailable):
            raise HTTPException(status_code=404, detail='Session 或运行资料不可用。') from None
        except SessionContextSnapshotIncomplete:
            raise HTTPException(status_code=409, detail={'message': '请显式刷新 Context 快照后重试。'}) from None

    async def start_run(workspace_id: UUID, context_id: UUID, session_id: UUID,
                  owner_id: Owner, request: StartRunRequest):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            if not service.enabled:
                raise RuntimeUnavailable
            admission = await admit_normal(request, actor, context_id, session_id)
        except PlanUnavailable as error:
            raise HTTPException(status_code=409, detail={'code': 'plan_unavailable', 'message': str(error)}) from None
        except RuntimeUnavailable:
            raise HTTPException(status_code=503, detail={
                'code': 'runtime_unavailable', 'message': 'Agent 暂不可用：当前未配置经过验证的模型与完整请求预算预检。',
            }) from None
        except SessionContextSnapshotIncomplete:
            raise HTTPException(status_code=409, detail={'code': 'context_snapshot_refresh_required',
                'message': 'Context 快照缺少冻结配置，请显式刷新后再运行。'}) from None
        except (SessionNotFound, SessionSourceUnavailable):
            raise HTTPException(status_code=404, detail='Session 或运行资料不可用。') from None
        except RunAdmissionConflict as error:
            raise HTTPException(status_code=409, detail={'code': 'run_conflict', 'message': str(error)}) from None
        return stream_response(actor, context_id, session_id, request, admission)

    async def admit_normal(request, actor, context_id, session_id):
        mentions = tuple((item.node_id, item.kind) for item in request.mentions)
        prepared = {}
        replay = None if request.plan_handle is not None else service.runs.submission_status(
            actor, context_id, session_id, request.submission_id)
        if replay is not None:
            return replay
        handle = request.plan_handle
        if handle is None:
            prepared = await service.research_preparation.prepare(
                actor, context_id, session_id, request.prompt, mentions=mentions,
                editable_target_page_id=request.editable_target_page_id,
                editable_anchor=request.editable_anchor, edit_scope=request.edit_scope,
            )
            if prepared['decision'] != 'direct' and not prepared.get('auto_continue'):
                raise HTTPException(status_code=409, detail={
                    'code': 'research_plan_required', 'message': '请先确认研究计划或选择直接执行。',
                    'preparation': jsonable_encoder(prepared),
                })
            if prepared.get('handle'):
                handle = UUID(prepared['handle'])
        auto_continue = bool(prepared.get('auto_continue')) if request.plan_handle is None else False
        if handle is not None:
            return service.research_preparation.admit(
                actor, context_id, session_id, request.submission_id, request.prompt, handle,
                action='confirm' if auto_continue else request.plan_action,
                plan=ResearchPlan.model_validate(prepared['plan']) if auto_continue and prepared.get('plan') else request.plan,
                version=int(prepared.get('version', request.plan_version)) if auto_continue else request.plan_version,
                mentions=mentions,
                web_enabled=request.web_enabled, editable_target_page_id=request.editable_target_page_id,
                editable_anchor=request.editable_anchor, edit_scope=request.edit_scope,
            )
        return service.runs.admit(
            actor, context_id, session_id, request.submission_id, capability_ids=None, mentions=mentions,
            web_enabled=request.web_enabled, editable_target_page_id=request.editable_target_page_id,
            editable_anchor=request.editable_anchor, edit_scope=request.edit_scope,
        )

    def stream_response(actor, context_id, session_id, request, admission):
        if admission.duplicate_submission:
            if admission.status in {"created", "preparing", "running", "committing"}:
                raise HTTPException(status_code=409, detail={
                    "code": "run_already_active", "run_id": str(admission.run_id),
                    "status": admission.status,
                })
            event_type = ("run-completed" if admission.status == "succeeded" else
                          "run-partial" if admission.status == "partial" else
                          "run-cancelled" if admission.status == "cancelled" else "run-failed")
            payload = {} if event_type != "run-failed" else {"message": "此 submission 已结束，请使用新的 submission ID。"}
            return StreamingResponse(
                iter([encode_event(make_event(admission.run_id, 1, event_type, **payload))]),
                media_type="application/x-ndjson", headers={"Cache-Control": "no-store"},
            )
        # Producer 独立于当前连接；关闭订阅不关闭 Run 的执行生成器。
        async def settle_unexpected_stream_error(_error):
            await service._terminal_failure(actor, context_id, session_id, admission.run_id,
                                            fence=1)

        subscription = service.subscriptions.start(admission.run_id,
            service.events(actor, context_id, session_id, admission, request.prompt,
                           transient_inputs=request.transient_inputs), on_error=settle_unexpected_stream_error)
        return StreamingResponse(
            subscription,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                     "X-Folio-Run-Id": str(admission.run_id)},
        )

    def runtime_availability(workspace_id: UUID, context_id: UUID, session_id: UUID, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            runs.sessions.get(actor, context_id, session_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Session 不可用。") from None
        return {"available": bool(service is not None and service.enabled)}

    def current_run_status(workspace_id: UUID, context_id: UUID, session_id: UUID, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            value = runs.current_status(actor, context_id, session_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Session 不可用。") from None
        if value is None:
            return None
        return status_payload(value)

    def read_status(workspace_id: UUID, context_id: UUID, session_id: UUID,
                    run_id: UUID, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            value = runs.status(actor, context_id, session_id, run_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Run 不可用。") from None
        return status_payload(value)

    def status_payload(value):
        payload = {"run_id": str(value.run_id), "status": value.status,
                   "cancel_requested": value.cancel_requested, "terminal_code": value.terminal_code}
        if value.status == "failed":
            details = value.failure if isinstance(value.failure, dict) else {}
            code = details.get("code")
            if not isinstance(code, str) or code not in FAILURE_MESSAGES:
                code = value.terminal_code if value.terminal_code in FAILURE_MESSAGES else "unknown"
            stage = details.get("stage")
            payload["failure"] = {
                "code": code, "message": FAILURE_MESSAGES[code],
                "stage": stage if stage in ("preparation", "execution", "output", "commit") else None,
            }
        return payload

    def cancel_run(workspace_id: UUID, context_id: UUID, session_id: UUID,
                   run_id: UUID, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            accepted = service.cancel(actor, context_id, session_id, run_id)
            value = runs.status(actor, context_id, session_id, run_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Run 不可用。") from None
        return {"run_id": str(run_id), "accepted": accepted, "status": value.status,
                "cancel_requested": value.cancel_requested}

    router = APIRouter(tags=["agent-runs"])
    workspace_router = APIRouter(
        prefix="/api/workspaces/{workspace_id}/sessions/{session_id}/runs", tags=["agent-runs"],
    )

    @workspace_router.post("/research/prepare")
    async def prepare_workspace_research(workspace_id: UUID, session_id: UUID,
                                         owner_id: Owner, request: PrepareResearchRequest):
        return await prepare_research(workspace_id, None, session_id, owner_id, request)

    @workspace_router.post("/stream")
    async def start_workspace_run(workspace_id: UUID, session_id: UUID,
                                  owner_id: Owner, request: StartRunRequest):
        return await start_run(workspace_id, None, session_id, owner_id, request)

    @workspace_router.get("/availability")
    def workspace_runtime_availability(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        return runtime_availability(workspace_id, None, session_id, owner_id)

    @workspace_router.get("/current")
    def workspace_current_run_status(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        return current_run_status(workspace_id, None, session_id, owner_id)

    @workspace_router.post("/submissions/{submission_id}/cancel")
    def workspace_cancel_submission(workspace_id: UUID, session_id: UUID, submission_id: UUID, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            admission = runs.submission_status(actor, None, session_id, submission_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Run 不可用。") from None
        if admission is None:
            raise HTTPException(status_code=404, detail="Run 不可用。")
        # 按本次提交身份取消，绝不把旧连接的取消请求应用到较新的 Run。
        return cancel_run(workspace_id, None, session_id, admission.run_id, owner_id)

    @workspace_router.get("/{run_id}")
    def workspace_read_status(workspace_id: UUID, session_id: UUID, run_id: UUID, owner_id: Owner):
        return read_status(workspace_id, None, session_id, run_id, owner_id)

    @workspace_router.get("/{run_id}/events")
    async def workspace_subscribe_run(workspace_id: UUID, session_id: UUID, run_id: UUID, owner_id: Owner):
        state = read_status(workspace_id, None, session_id, run_id, owner_id)
        subscription = (service.subscriptions.subscribe(run_id)
                        if state['status'] not in {'succeeded', 'partial', 'failed', 'cancelled'} else None)
        if subscription is None and state['status'] not in {'succeeded', 'partial', 'failed', 'cancelled'}:
            # 执行者可能在第一次状态读取与订阅之间完成；重新读取数据库最终事实。
            state = read_status(workspace_id, None, session_id, run_id, owner_id)
        if state['status'] in {'succeeded', 'partial', 'failed', 'cancelled'}:
            kind = {'succeeded': 'run-completed', 'partial': 'run-partial',
                    'failed': 'run-failed', 'cancelled': 'run-cancelled'}[state['status']]
            failure = state.get("failure")
            payload = ({"message": failure["message"], "failure_code": failure["code"],
                        "failure_stage": failure["stage"]} if failure else {})
            return StreamingResponse(iter([encode_event(make_event(run_id, 1, kind, **payload))]),
                                     media_type='application/x-ndjson', headers={'Cache-Control': 'no-store'})
        if subscription is None:
            raise HTTPException(status_code=409, detail={'code': 'run_executor_unavailable',
                'message': '运行执行者不可用，请查看 Run 状态。'})
        return StreamingResponse(subscription, media_type='application/x-ndjson',
                                 headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

    @workspace_router.post("/{run_id}/cancel")
    def workspace_cancel_run(workspace_id: UUID, session_id: UUID, run_id: UUID, owner_id: Owner):
        return cancel_run(workspace_id, None, session_id, run_id, owner_id)

    router.include_router(workspace_router)
    return router
