"""离线真实 SDK 路径，验证多个 TestClient 事件循环中的出站保护。"""
import httpx
import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from uuid import uuid4

from eval.aq02 import provider
from eval.aq02.test_collection import grant
from eval.aq06.final_retest_gate import FinalRetestGate


def test_multiple_testclient_loops_keep_http_gate(monkeypatch, tmp_path):
    for name, value in {"FOLIO_RUNTIME_PROVIDER": "minimax", "FOLIO_RUNTIME_MODEL": "MiniMax-M2.7",
                        "MINIMAX_API_KEY": "sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS": "24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS": "4096", "FOLIO_RUNTIME_TOKEN_MARGIN": "512"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(provider, "Gate", lambda folder, value: FinalRetestGate(folder, value, "12.023373"))
    approved = dict(grant(), max_requests=240, max_usd="8.709120")
    runtime, gate = provider.enable(create_engine("sqlite://"), approved, tmp_path)
    model = runtime.model_factory()
    starts = []
    clock = [100.0]

    async def sleep(delay):
        clock[0] += delay

    async def fake_send(self, request, **kwargs):
        quota = request.url.path.endswith("remains")
        kind = "quota" if quota else "count" if request.url.path.endswith("input_tokens") else "generate"
        starts.append((kind, clock[0]))
        response = httpx.Response if quota else httpx2.Response
        if quota:
            return response(200, request=request, json={"base_resp": {"status_code": 0}, "model_remains": [{
                "model_name": "general", "current_interval_remaining_percent": 95,
                "current_weekly_remaining_percent": 92}]})
        if kind == "count":
            return response(200, request=request, json={"object": "response.input_tokens", "input_tokens": 100})
        return response(200, request=request, json={"object": "response", "id": "resp_fixture", "output": []})

    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(httpx2.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(provider, "monotonic", lambda: clock[0])
    monkeypatch.setattr(provider, "sleep", sleep)
    app = FastAPI()

    @app.post("/sessions/{session_id}/run")
    async def run(session_id: str):
        async with model._provider:
            await model.client.responses.input_tokens.count(model=gate.model_name, input="fixture")
            await model.client.responses.create(model=gate.model_name, input="fixture")
            gate.reconcile(100, 10)
        return {"ok": True}

    for _ in range(5):
        with TestClient(app) as client:
            assert client.post(f"/sessions/{uuid4()}/run").json() == {"ok": True}
    assert gate.count == 10 and gate.http_count == 12 and gate.quota_count == 2
    assert [name for name, _ in starts] == ["quota", "count", "generate", "count", "generate",
        "count", "generate", "count", "generate", "quota", "count", "generate"]
    assert [name for name, _ in starts] == [row["kind"] for row in gate.timings]
    assert all(b[1] - a[1] >= 3 for a, b in zip(starts, starts[1:]))


@pytest.mark.parametrize("kind", ["count", "generate"])
@pytest.mark.parametrize("tamper", ["request", "response", "replace", "redirect"])
def test_missing_or_replaced_hooks_refuse_before_outbound(monkeypatch, tmp_path, kind, tamper):
    import asyncio
    for name, value in {"FOLIO_RUNTIME_PROVIDER": "minimax", "FOLIO_RUNTIME_MODEL": "MiniMax-M2.7",
                        "MINIMAX_API_KEY": "sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS": "24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS": "4096", "FOLIO_RUNTIME_TOKEN_MARGIN": "512"}.items():
        monkeypatch.setenv(name, value)
    runtime, gate = provider.enable(create_engine("sqlite://"), grant(), tmp_path)
    client = runtime.model_factory().client
    if tamper == "redirect":
        client._client.follow_redirects = True
    elif tamper == "replace":
        client._client = httpx2.AsyncClient()
    else:
        client._client.event_hooks[tamper].clear()
    async def run():
        with pytest.raises(RuntimeError, match="gate unavailable"):
            if kind == "count":
                await client.responses.input_tokens.count(model=gate.model_name, input="fixture")
            else:
                await client.responses.create(model=gate.model_name, input="fixture")
        await client.close()
    asyncio.run(run())
    assert gate.blocked and gate.count == 0 and not gate.timings


def test_direct_sdk_http_without_reservation_is_refused(monkeypatch, tmp_path):
    import asyncio
    for name, value in {"FOLIO_RUNTIME_PROVIDER": "minimax", "FOLIO_RUNTIME_MODEL": "MiniMax-M2.7",
                        "MINIMAX_API_KEY": "sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS": "24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS": "4096", "FOLIO_RUNTIME_TOKEN_MARGIN": "512"}.items():
        monkeypatch.setenv(name, value)
    runtime, gate = provider.enable(create_engine("sqlite://"), grant(), tmp_path)
    calls = []
    async def cannot_send(*args, **kwargs):
        calls.append(1)
        raise AssertionError("unreserved request reached transport")
    monkeypatch.setattr(httpx2.AsyncClient, "_send_single_request", cannot_send)
    async def run():
        client = runtime.model_factory().client._client
        with pytest.raises(RuntimeError, match="unreserved"):
            await client.post("https://api.minimax.cn/v1/responses", json={})
        await client.aclose()
    asyncio.run(run())
    assert not calls and gate.count == 0 and gate.blocked


def test_client_replacement_failure_blocks_future_dispatch(monkeypatch, tmp_path):
    for name, value in {"FOLIO_RUNTIME_PROVIDER": "minimax", "FOLIO_RUNTIME_MODEL": "MiniMax-M2.7",
                        "MINIMAX_API_KEY": "sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS": "24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS": "4096", "FOLIO_RUNTIME_TOKEN_MARGIN": "512"}.items():
        monkeypatch.setenv(name, value)
    runtime, gate = provider.enable(create_engine("sqlite://"), grant(), tmp_path)
    with pytest.raises(AttributeError):
        runtime.model_factory()._provider._set_http_client(None)
    assert gate.blocked
    with pytest.raises(RuntimeError, match="budget unavailable"):
        gate.reserve()


def test_later_loop_quota_failure_blocks_all_remaining_requests(monkeypatch, tmp_path):
    for name, value in {"FOLIO_RUNTIME_PROVIDER": "minimax", "FOLIO_RUNTIME_MODEL": "MiniMax-M2.7",
                        "MINIMAX_API_KEY": "sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS": "24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS": "4096", "FOLIO_RUNTIME_TOKEN_MARGIN": "512"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(provider, "Gate", lambda folder, value: FinalRetestGate(folder, value, "12.023373"))
    runtime, gate = provider.enable(create_engine("sqlite://"), dict(grant(), max_requests=240,
                                                                     max_usd="8.709120"), tmp_path)
    model = runtime.model_factory()
    starts, clock = [], [100.0]
    async def sleep(delay):
        clock[0] += delay
    async def fake_send(self, request, **kwargs):
        quota = request.url.path.endswith("remains")
        kind = "quota" if quota else "count" if request.url.path.endswith("input_tokens") else "generate"
        starts.append(kind)
        response = httpx.Response if quota else httpx2.Response
        if quota and starts.count("quota") == 2:
            return response(429, request=request, headers={"Retry-After": "60"}, json={"error": {}})
        if quota:
            return response(200, request=request, json={"base_resp": {"status_code": 0}, "model_remains": [{
                "model_name": "general", "current_interval_remaining_percent": 95,
                "current_weekly_remaining_percent": 92}]})
        if kind == "count":
            return response(200, request=request, json={"object": "response.input_tokens", "input_tokens": 100})
        return response(200, request=request, json={"object": "response", "id": "resp_fixture", "output": []})
    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(httpx2.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(provider, "monotonic", lambda: clock[0])
    monkeypatch.setattr(provider, "sleep", sleep)
    app = FastAPI()

    @app.post("/run")
    async def run():
        async with model._provider:
            await model.client.responses.input_tokens.count(model=gate.model_name, input="fixture")
            await model.client.responses.create(model=gate.model_name, input="fixture")
            gate.reconcile(100, 10)
        return {"ok": True}

    for _ in range(4):
        with TestClient(app) as client:
            assert client.post("/run").status_code == 200
    with TestClient(app) as client, pytest.raises(RuntimeError, match="quota not verified"):
        client.post("/run")
    assert gate.blocked and gate.count == 9 and gate.quota_count == 2 and gate.http_count == 10
    assert starts[-1] == "quota" and len(starts) == 10
    with pytest.raises(RuntimeError, match="budget unavailable"):
        gate.reserve()
