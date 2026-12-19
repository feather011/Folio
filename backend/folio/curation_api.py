"""Owner-authenticated review endpoints for persisted Curator plans."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.engine import Engine

from .agent_runtime.contracts import ActorIdentity
from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .curation_service import CurationPlanApplicationService, CurationPlanNotFound
from .session_service import SessionNotFound


def curation_plan_router(engine: Engine, auth: LocalWorkspaceAuth | None) -> APIRouter:
    service = CurationPlanApplicationService(engine)
    require_owner = workspace_owner_dependency(auth)
    Owner = Annotated[UUID, Depends(require_owner)]
    router = APIRouter(prefix="/api/workspaces/{workspace_id}/sessions/{session_id}/curation-plans",
                       tags=["curator-plans"])

    def actor(owner_id: Owner, workspace_id: UUID) -> ActorIdentity:
        return ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)

    def invoke(operation):
        try:
            return operation()
        except (CurationPlanNotFound, SessionNotFound):
            raise HTTPException(status_code=404, detail="整理方案不可用。") from None

    @router.get("")
    def list_plans(workspace_id: UUID, session_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return invoke(lambda: service.list_for_session(identity, session_id))

    @router.post("/{plan_id}/actions/{action_id}/confirm")
    def confirm_action(workspace_id: UUID, session_id: UUID, plan_id: UUID,
                       action_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return invoke(lambda: service.confirm_action(identity, session_id, plan_id, action_id))

    @router.post("/{plan_id}/actions/{action_id}/reject")
    def reject_action(workspace_id: UUID, session_id: UUID, plan_id: UUID,
                      action_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return invoke(lambda: service.reject_action(identity, session_id, plan_id, action_id))

    @router.post("/{plan_id}/reject")
    def reject_plan(workspace_id: UUID, session_id: UUID, plan_id: UUID, owner_id: Owner):
        identity = actor(owner_id, workspace_id)
        return invoke(lambda: service.reject_plan(identity, session_id, plan_id))

    return router
