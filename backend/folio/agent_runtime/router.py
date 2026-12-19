from collections.abc import AsyncIterator
from typing import Annotated, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..auth import LocalWorkspaceAuth, workspace_owner_dependency
from .application import AgentRunApplicationService
from .contracts import ActorIdentity, FrozenRunSnapshot


class ProductAgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_id: UUID
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    requested_mode_id: str | None = Field(default=None, max_length=80)


class ProductRunStreamer(Protocol):
    def __call__(
        self, actor: ActorIdentity, snapshot: FrozenRunSnapshot, mode_id: str, prompt: str
    ) -> AsyncIterator[str]: ...


def agent_run_router(
    local_auth: LocalWorkspaceAuth | None,
    application: AgentRunApplicationService,
    streamer: ProductRunStreamer,
) -> APIRouter:
    """Build the authenticated adapter; include only when a real Context service is wired."""
    router = APIRouter()
    Owner = Annotated[UUID, Depends(workspace_owner_dependency(local_auth))]

    @router.post("/api/workspaces/{workspace_id}/agent/stream")
    async def stream_run(workspace_id: UUID, data: ProductAgentRunRequest, owner_id: Owner):
        actor = ActorIdentity(owner_id=owner_id, workspace_id=workspace_id)
        try:
            snapshot, mode = application.prepare(
                actor, data.context_id, data.prompt, data.requested_mode_id,
            )
        except PermissionError as error:
            raise HTTPException(status_code=404, detail="Context 不可用。") from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return StreamingResponse(
            streamer(actor, snapshot, mode.selected_mode_id, data.prompt),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return router
