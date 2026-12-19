from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier
from uuid import uuid4

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select

from folio.auth import LocalWorkspaceAuth
from folio.main import create_app
from folio.workspaces import WorkspaceRow
from tests.db import migrate

default_path = "/api/workspaces/default"


def workspace_client(database, auth, *, host="127.0.0.1"):
    app = create_app(database, app_mode="workspace", local_auth=auth)
    return TestClient(app, client=(host, 50000))


def credentials(auth):
    return {"Authorization": f"Bearer {auth.token}"}


def test_default_workspace_is_stable_and_owner_scoped(database):
    migrate(database)
    first = LocalWorkspaceAuth(uuid4(), token_hex(32))
    second = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, first) as first_client, workspace_client(database, second) as second_client:
        first_headers = credentials(first)
        second_headers = credentials(second)
        first_response = first_client.post(default_path, headers=first_headers, json={"owner_id": str(second.owner_id)})
        second_response = second_client.post(default_path, headers=second_headers)
        assert first_response.status_code == second_response.status_code == 200
        first_workspace = first_response.json()
        second_workspace = second_response.json()
        assert first_workspace["name"] == "个人工作空间"
        assert first_workspace["id"] != second_workspace["id"]

        first_path = f"/api/workspaces/{first_workspace['id']}"
        second_path = f"/api/workspaces/{second_workspace['id']}"
        assert first_client.get(first_path, headers=first_headers).json() == first_workspace
        cross_owner = first_client.get(second_path, headers=first_headers, params={"owner_id": str(second.owner_id)})
        nonexistent = first_client.get(f"/api/workspaces/{uuid4()}", headers=first_headers)
        assert cross_owner.status_code == nonexistent.status_code == 404
        assert cross_owner.json() == nonexistent.json()
        assert second_client.get(first_path, headers=second_headers).status_code == 404
        assert second_client.get(first_path, headers=first_headers).status_code == 401
        assert second_client.post(default_path, headers=second_headers).json() == second_workspace

    with workspace_client(database, first) as reopened:
        assert reopened.post(default_path, headers=credentials(first)).json() == first_workspace


def test_concurrent_first_visits_create_one_default(database):
    migrate(database)
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    parallel_requests = 5
    start = Barrier(parallel_requests, timeout=10)
    with workspace_client(database, auth) as client, ThreadPoolExecutor(parallel_requests) as executor:
        def enter():
            start.wait()
            return client.post(default_path, headers=credentials(auth))

        futures = [executor.submit(enter) for _ in range(parallel_requests)]
        responses = [future.result(timeout=15) for future in futures]
        assert all(response.status_code == 200 for response in responses)
        assert len({response.json()["id"] for response in responses}) == 1

    engine = create_engine(database)
    try:
        with engine.connect() as connection:
            assert connection.scalar(select(func.count()).select_from(WorkspaceRow)) == 1
    finally:
        engine.dispose()


def test_workspace_upgrade_preserves_saved_demo_note(database):
    config = migrate(database, "0001")
    with TestClient(create_app(database, "mock")) as demo:
        note = demo.get("/api/notes/sample").json()
        note["blocks"][0]["content"][0]["text"] = "保留已编辑的 Demo 正文"
        response = demo.put("/api/notes/sample", json={"blocks": note["blocks"], "version": note["version"]})
        assert response.status_code == 200
        saved = response.json()

    command.upgrade(config, "0016")
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, auth) as client:
        assert client.post(default_path, headers=credentials(auth)).status_code == 200
        assert client.get("/api/notes/sample").status_code == 404
    with TestClient(create_app(database, "mock")) as demo:
        assert demo.get("/api/notes/sample").json() == saved
        assert demo.post(default_path).status_code == 404

    command.downgrade(config, "0001")
    engine = create_engine(database)
    try:
        assert not inspect(engine).has_table("workspaces")
    finally:
        engine.dispose()
    with TestClient(create_app(database, "mock")) as demo:
        assert demo.get("/api/notes/sample").json() == saved


def test_invalid_tokens_and_non_loopback_clients_never_open_database(tmp_path):
    db_file = tmp_path / "unopened.sqlite3"
    database = f"sqlite:///{db_file.as_posix()}"
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    with workspace_client(database, auth) as client:
        for headers in ({}, {"Authorization": "Bearer invalid-token"}):
            response = client.post(default_path, headers=headers)
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
            assert client.get(f"/api/workspaces/{uuid4()}", headers=headers).status_code == 401
    with workspace_client(database, auth, host="192.0.2.10") as client:
        assert client.post(default_path, headers=credentials(auth)).status_code == 401
    assert not db_file.exists()


def test_local_token_is_inactive_without_development_mode(tmp_path, monkeypatch):
    db_file = tmp_path / "unopened.sqlite3"
    database = f"sqlite:///{db_file.as_posix()}"
    auth = LocalWorkspaceAuth(uuid4(), token_hex(32))
    monkeypatch.setenv("FOLIO_LOCAL_OWNER_ID", str(auth.owner_id))
    monkeypatch.setenv("FOLIO_LOCAL_ACCESS_TOKEN", auth.token)
    monkeypatch.setenv("FOLIO_AUTH_MODE", "disabled")
    with workspace_client(database, None) as client:
        assert client.post(default_path, headers=credentials(auth)).status_code == 401
    assert not db_file.exists()
