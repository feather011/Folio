from secrets import token_hex
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.auth import LocalWorkspaceAuth
from folio.context_models import ContextRow
from folio.context_service import ContextApplicationService
from folio.knowledge import build_engine
from folio.knowledge_tree import KnowledgeTreeService, NodeCreate
from folio.session_models import SessionRow
from folio.session_service import SessionApplicationService, SessionContextInUse, SessionNotFound
from folio.session_service import SessionSourceUnavailable
from folio.workspaces import WorkspaceService
from tests.db import migrate
from tests.test_workspaces import credentials, workspace_client




@pytest.mark.parametrize("database", ["sqlite", "postgresql"], indirect=True)
def test_workspace_owned_session_api_and_configuration_cas(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    other_auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    path = f"/api/workspaces/{workspace.id}/sessions"
    try:
        with workspace_client(database, auth) as client:
            created = client.post(path, headers=credentials(auth), json={"owner_id": str(other_auth.owner_id)})
            assert created.status_code == 201, created.text
            session = created.json()
            assert "context_id" not in session
            with Session(engine) as db:
                row = db.get(SessionRow, UUID(session["id"]))
                assert row.context_id is None
            assert client.get(path, headers=credentials(auth)).json()[0]["id"] == session["id"]
            detail = client.get(f"{path}/{session['id']}", headers=credentials(auth)).json()
            assert detail["goal"] == "" and detail["instructions"] == ""
            changed = client.patch(f"{path}/{session['id']}", headers=credentials(auth), json={
                "expected_config_version": detail["config_version"],
                "goal": "Folio 内部研究目标", "instructions": "只使用当前工作空间资料。",
            })
            assert changed.status_code == 200, changed.text
            assert changed.json()["goal"] == "Folio 内部研究目标"
            stale = client.patch(f"{path}/{session['id']}", headers=credentials(auth), json={
                "expected_config_version": detail["config_version"], "goal": "过期写入",
            })
            assert stale.status_code == 409
            assert client.get(f"{path}/{session['id']}", headers=credentials(auth)).json()["goal"] == "Folio 内部研究目标"
            current = client.get(f"{path}/{session['id']}", headers=credentials(auth)).json()
            renamed = client.patch(f"{path}/{session['id']}", headers=credentials(auth), json={
                "expected_config_version": current["config_version"], "title": "V2 研究会话",
            })
            assert renamed.status_code == 200 and renamed.json()["title"] == "V2 研究会话"
            switched = client.put(f"{path}/{session['id']}/mode", headers=credentials(auth), json={
                "expected_config_version": renamed.json()["config_version"], "mode_id": "editing",
            })
            assert switched.status_code == 200 and switched.json()["mode_id"] == "editing"
            removed = client.request("DELETE", f"{path}/{session['id']}", headers=credentials(auth), json={"confirmed": True})
            assert removed.status_code == 200 and removed.json() == {"deleted": True}
            assert client.get(f"{path}/{session['id']}", headers=credentials(auth)).status_code == 404
        with workspace_client(database, other_auth) as client:
            assert client.get(f"{path}/{session['id']}", headers=credentials(other_auth)).status_code == 404
            # The removed Context API and nested Session API are no longer mounted.
            assert client.get(f"/api/workspaces/{workspace.id}/contexts/{uuid4()}",
                              headers=credentials(auth)).status_code == 404
            assert client.get(f"/api/workspaces/{workspace.id}/contexts/{uuid4()}/sessions",
                              headers=credentials(auth)).status_code == 404
    finally:
        engine.dispose()


def test_context_nested_apis_are_not_mounted_for_an_authenticated_workspace(database):
    migrate(database, "head")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    engine = build_engine(database)
    workspace = WorkspaceService(engine).ensure_default(auth.owner_id)
    context_id, session_id, run_id = uuid4(), uuid4(), uuid4()
    try:
        with workspace_client(database, auth) as client:
            paths = (
                f"/api/workspaces/{workspace.id}/contexts",
                f"/api/workspaces/{workspace.id}/contexts/{context_id}",
                f"/api/workspaces/{workspace.id}/contexts/{context_id}/sessions",
                f"/api/workspaces/{workspace.id}/contexts/{context_id}/sessions/{session_id}",
                f"/api/workspaces/{workspace.id}/contexts/{context_id}/sessions/{session_id}/runs/stream",
                f"/api/workspaces/{workspace.id}/contexts/{context_id}/sessions/{session_id}/runs/{run_id}",
            )
            for path in paths:
                response = client.post(path, headers=credentials(auth), json={}) if path.endswith("/stream") else client.get(
                    path, headers=credentials(auth),
                )
                assert response.status_code == 404, (path, response.status_code, response.text)
    finally:
        engine.dispose()
