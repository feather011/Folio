"""Authenticated Session management HTTP boundary; it does not execute Runs."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.engine import Engine

from .agent_runtime.contracts import ActorIdentity
from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .evidence_domain import CitationResolution
from .proposal_domain import ProposalConflict, ProposalReview, ProposalSummary, ProposalUnavailable
from .proposal_service import ProposalApplicationService
from .session_domain import SessionMode
from .session_service import (
    SessionApplicationService, SessionConflict, SessionContextInUse, SessionNotFound, SessionSelectorConflict,
    SessionSourceUnavailable, SessionVersionConflict,
)
from .research_report_service import (
    ResearchReportApplicationService, ResearchReportConflict, ResearchReportSourceUnavailable,
    ResearchReportUnavailable,
)
from .knowledge_tree import KnowledgeItemNotFound
from .editing_draft_domain import EditingPageDraftCreateResult, EditingPageDraftSummary, EditingPageDraftView
from .editing_draft_service import (
    EditingDraftConflict, EditingDraftUnavailable, EditingPageDraftApplicationService,
)


class RenameSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_config_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)


class SessionModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_config_version: int = Field(ge=1)
    mode_id: SessionMode


class DeleteSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Literal[True]


class ProposalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_status_version: int = Field(ge=1)


class FocusSelectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_override_version: int = Field(ge=1)
    purpose: Literal["focus_include", "focus_exclude"]
    node_id: UUID
    kind: Literal["page", "folder"]
    injection_mode: Literal["full", "on_demand"] | None = None


class ScopeSelectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_override_version: int = Field(ge=1)
    mode_id: SessionMode
    node_id: UUID
    kind: Literal["page", "folder"]


class SearchOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_override_version: int = Field(ge=1)
    scope_mode: Literal["workspace", "focus", "custom", "disabled"] | None = None
    keyword_enabled: bool | None = None
    semantic_enabled: bool | None = None


class WorkspaceSessionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_config_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    goal: str | None = Field(default=None, max_length=4000)
    instructions: str | None = Field(default=None, max_length=12000)

    @model_validator(mode="after")
    def validate_update(self):
        if self.title is None and self.goal is None and self.instructions is None:
            raise ValueError("At least one Session field must be provided.")
        if self.title is not None and (self.goal is not None or self.instructions is not None):
            raise ValueError("Title and Goal/Instructions must be saved separately.")
        return self


class ResearchReportSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    turn_id: UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120,
                                              pattern=r"^[^\x00-\x1f\x7f]+$")]
    destination_folder_id: UUID | None = None


class EditingPageDraftCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120,
                                              pattern=r"^[^\x00-\x1f\x7f]+$")]
    destination_folder_id: UUID | None = None


def workspace_session_router(engine: Engine, auth: LocalWorkspaceAuth | None):
    """Context-free public Session API; legacy Context IDs stay server-side only."""
    service = SessionApplicationService(engine)
    report_saves = ResearchReportApplicationService(engine)
    page_drafts = EditingPageDraftApplicationService(engine)
    proposals = ProposalApplicationService(engine)
    require_owner = workspace_owner_dependency(auth)
    Owner = Annotated[UUID, Depends(require_owner)]
    router = APIRouter(prefix="/api/workspaces/{workspace_id}/sessions", tags=["sessions"])

    def run(action):
        try:
            return action()
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Session 不可用。") from None
        except SessionConflict:
            raise HTTPException(status_code=409, detail={"code": "session_run_active", "message": "会话仍有运行中的任务。"}) from None
        except SessionVersionConflict:
            raise HTTPException(status_code=409, detail={"code": "session_version_conflict", "message": "会话已变化，请刷新后重试。"}) from None
        except ProposalUnavailable:
            raise HTTPException(status_code=404, detail={"code": "proposal_unavailable", "message": "提案不可用。"}) from None
        except ProposalConflict:
            raise HTTPException(status_code=409, detail={"code": "proposal_conflict", "message": "提案或页面版本已变化。"}) from None

    def actor(owner_id: Owner, workspace_id: UUID):
        return ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)

    def public_session(value):
        return value.model_dump(mode="json", exclude={"context_id"})

    @router.get("")
    def list_sessions(workspace_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return [public_session(item) for item in run(lambda: service.list_for_workspace(identity))]

    @router.post("", status_code=status.HTTP_201_CREATED)
    def create_session(workspace_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return public_session(run(lambda: service.create_for_workspace(identity)))

    @router.get("/{session_id}")
    def get_session(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return run(lambda: public_session(service.get_for_workspace(identity, session_id)))

    @router.patch("/{session_id}")
    def update_session(workspace_id: UUID, session_id: UUID, owner_id: Owner,
                       request: WorkspaceSessionUpdateRequest):
        identity = actor(owner_id, workspace_id)
        try:
            if request.title is not None:
                result = service.rename(identity, None, session_id,
                    expected_config_version=request.expected_config_version, title=request.title)
                return public_session(result)
            current = service.get_for_workspace(identity, session_id)
            return public_session(service.update_goal_instructions(
                identity, session_id, expected_config_version=request.expected_config_version,
                goal=request.goal if request.goal is not None else current.goal,
                instructions=request.instructions if request.instructions is not None else current.instructions,
            ))
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="Session 不可用。") from None
        except SessionVersionConflict:
            raise HTTPException(status_code=409, detail={"code": "session_version_conflict", "message": "会话已变化，请刷新后重试。"}) from None

    @router.put("/{session_id}/mode")
    def set_mode(workspace_id: UUID, session_id: UUID, owner_id: Owner, request: SessionModeRequest):
        identity = actor(owner_id, workspace_id)
        return run(lambda: public_session(service.set_mode(identity, None, session_id,
            expected_config_version=request.expected_config_version, mode_id=request.mode_id)))

    @router.delete("/{session_id}")
    def delete_session(workspace_id: UUID, session_id: UUID, owner_id: Owner,
                       request: DeleteSessionRequest = Body(...)):
        identity = actor(owner_id, workspace_id)
        run(lambda: service.delete(identity, None, session_id))
        return {"deleted": True}

    @router.get("/{session_id}/history")
    def read_history(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        run(lambda: service.get_for_workspace(identity, session_id))
        return run(lambda: service.history(identity, None, session_id))

    @router.post("/{session_id}/research-reports", status_code=status.HTTP_201_CREATED)
    def save_research_report(workspace_id: UUID, session_id: UUID, owner_id: Owner,
                             request: ResearchReportSaveRequest):
        identity = actor(owner_id, workspace_id)
        try:
            return report_saves.save(
                identity, session_id, request_id=request.request_id, turn_id=request.turn_id,
                title=request.title, destination_folder_id=request.destination_folder_id,
            )
        except SessionNotFound:
            raise HTTPException(status_code=404, detail={"code": "session_unavailable",
                                                         "message": "Session 不可用。"}) from None
        except ResearchReportUnavailable:
            raise HTTPException(status_code=404, detail={"code": "report_unavailable",
                                                         "message": "研究报告或其已保存页面不可用。"}) from None
        except ResearchReportSourceUnavailable:
            raise HTTPException(status_code=409, detail={"code": "report_source_unavailable",
                                                         "message": "研究来源已不可用，报告未保存。"}) from None
        except ResearchReportConflict as error:
            raise HTTPException(status_code=409, detail={"code": "report_save_conflict",
                                                         "message": str(error)}) from None
        except KnowledgeItemNotFound:
            raise HTTPException(status_code=409, detail={"code": "report_destination_unavailable",
                                                         "message": "目标文件夹不可用，请重新选择。"}) from None

    @router.get("/{session_id}/document-drafts", response_model=list[EditingPageDraftSummary])
    def list_document_drafts(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        try:
            return page_drafts.list(identity, session_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail={"code": "session_unavailable",
                                                         "message": "Session 不可用。"}) from None

    @router.get("/{session_id}/document-drafts/{draft_id}", response_model=EditingPageDraftView)
    def read_document_draft(workspace_id: UUID, session_id: UUID, draft_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        try:
            return page_drafts.read(identity, session_id, draft_id)
        except (SessionNotFound, EditingDraftUnavailable):
            raise HTTPException(status_code=404, detail={"code": "document_draft_unavailable",
                                                         "message": "文档草稿或所需来源不可用。"}) from None

    @router.delete("/{session_id}/document-drafts/{draft_id}",
                   response_model=EditingPageDraftSummary)
    def cancel_document_draft(workspace_id: UUID, session_id: UUID, draft_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        try:
            return page_drafts.cancel(identity, session_id, draft_id)
        except (SessionNotFound, EditingDraftUnavailable):
            raise HTTPException(status_code=404, detail={"code": "document_draft_unavailable",
                                                         "message": "文档草稿不可用。"}) from None
        except EditingDraftConflict:
            raise HTTPException(status_code=409, detail={"code": "document_draft_conflict",
                                                         "message": "文档草稿状态已变化。"}) from None

    @router.post("/{session_id}/document-drafts/{draft_id}/create",
                 response_model=EditingPageDraftCreateResult)
    def create_page_from_draft(workspace_id: UUID, session_id: UUID, draft_id: UUID,
                               owner_id: Owner, request: EditingPageDraftCreateRequest,
                               response: Response):
        identity = actor(owner_id, workspace_id)
        try:
            result = page_drafts.create(
                identity, session_id, draft_id, request_id=request.request_id,
                title=request.title, destination_folder_id=request.destination_folder_id,
            )
            response.status_code = (status.HTTP_200_OK if result.idempotent_replay
                                   else status.HTTP_201_CREATED)
            return result
        except SessionNotFound:
            raise HTTPException(status_code=404, detail={"code": "session_unavailable",
                                                         "message": "Session 不可用。"}) from None
        except EditingDraftUnavailable:
            raise HTTPException(status_code=404, detail={"code": "document_draft_unavailable",
                                                         "message": "文档草稿或所需来源不可用。"}) from None
        except EditingDraftConflict as error:
            raise HTTPException(status_code=409, detail={"code": "document_draft_conflict",
                                                         "message": str(error) or "文档草稿已变化。"}) from None
        except KnowledgeItemNotFound:
            raise HTTPException(status_code=409, detail={"code": "document_destination_unavailable",
                                                         "message": "目标文件夹不可用，请重新选择。"}) from None

    @router.get("/{session_id}/citations/{citation_id}", response_model=CitationResolution)
    def resolve_citation(workspace_id: UUID, session_id: UUID, citation_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return run(lambda: service.resolve_citation(identity, None, session_id, citation_id))

    @router.delete("/{session_id}/external-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_external_source(workspace_id: UUID, session_id: UUID, source_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        deleted = run(lambda: service.delete_external_source(identity, session_id, source_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="外部来源不可用。")
        return None

    @router.get("/{session_id}/proposals", response_model=list[ProposalSummary])
    def list_proposals(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return run(lambda: proposals.list_for_session(identity, None, session_id))

    @router.get("/{session_id}/proposals/{proposal_id}", response_model=ProposalReview)
    def read_proposal(workspace_id: UUID, session_id: UUID, proposal_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return run(lambda: proposals.read(identity, None, session_id, proposal_id))

    @router.post("/{session_id}/proposals/{proposal_id}/accept", response_model=ProposalSummary)
    def accept_proposal(workspace_id: UUID, session_id: UUID, proposal_id: UUID, owner_id: Owner,
                        request: ProposalDecisionRequest):
        identity = actor(owner_id, workspace_id)
        return run(lambda: proposals.accept(identity, None, session_id, proposal_id,
            expected_status_version=request.expected_status_version))

    @router.post("/{session_id}/proposals/{proposal_id}/reject", response_model=ProposalSummary)
    def reject_proposal(workspace_id: UUID, session_id: UUID, proposal_id: UUID, owner_id: Owner,
                        request: ProposalDecisionRequest):
        identity = actor(owner_id, workspace_id)
        return run(lambda: proposals.reject(identity, None, session_id, proposal_id,
            expected_status_version=request.expected_status_version))

    return router
