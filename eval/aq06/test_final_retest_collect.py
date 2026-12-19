"""失败分母与付费出口的离线防护。"""
import json

import pytest

from eval.aq06 import final_retest_collect as collect


def test_failed_attempt_writes_all_unexecuted_without_overwrite(tmp_path, monkeypatch):
    class FakeEngine:
        disposed = False
        def dispose(self):
            self.disposed = True
    engine = FakeEngine()
    tasks = collect.tasks()
    seed = {"snapshot_sha256": "x" * 64}
    entries = {task["id"]: {"actor": None} for task in tasks}
    monkeypatch.setattr(collect, "reopen", lambda _: (engine, seed, entries))
    monkeypatch.setattr(collect, "directory", lambda name: tmp_path / name)
    monkeypatch.setattr(collect, "scripted_runtime", lambda *_: (_ for _ in ()).throw(ValueError("private")))
    with pytest.raises(ValueError):
        collect.offline("unused", "offline")
    rows = [json.loads((tmp_path / "offline" / (task["id"] + ".json")).read_text("utf8"))
            for task in tasks]
    assert rows[0]["classification"] == "harness_error" and rows[0]["error_type"] == "ValueError"
    assert [row["classification"] for row in rows[1:]] == ["not_executed"] * 3
    assert all("private" not in json.dumps(row) for row in rows)
    assert engine.disposed
    with pytest.raises(ValueError):
        collect.offline("unused", "offline")


def test_offline_http_guard_blocks_external_destinations():
    import httpx
    import socket
    with collect.block_external_http(), httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200))) as client:
        assert client.get("http://127.0.0.1/test").status_code == 200
        with pytest.raises(ValueError, match="external HTTP blocked"):
            client.get("https://example.org/private")
        with socket.socket() as sock:
            with pytest.raises(ValueError, match="external socket blocked"):
                sock.connect(("8.8.8.8", 443))


def test_only_offline_cli_exists_before_paid_authorization():
    """入口目前没有开放付费分支，故不可能绕过单次授权。"""
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-B", "-m", "eval.aq06.final_retest_collect",
                             "run", "unused", "unused"], capture_output=True, text=True)
    assert result.returncode == 2
    assert "paid execution remains disabled" in result.stderr


def test_live_authorization_failure_happens_before_provider_enable(monkeypatch):
    from eval.aq06 import final_retest_live
    calls = []
    monkeypatch.setattr(final_retest_live, "PAID_EVALUATION_ENABLED", True)
    monkeypatch.setattr(final_retest_live, "plan", lambda _: {"fingerprint": "fixture"})
    monkeypatch.setattr(final_retest_live.provider, "authorize", lambda *_: (_ for _ in ()).throw(ValueError("not approved")))
    monkeypatch.setattr(final_retest_live.provider, "enable", lambda *_: calls.append("enabled"))
    with pytest.raises(ValueError, match="not approved"):
        final_retest_live.authorize_and_run("seed", "final-retest-live-test", "final-retest-live-test")
    assert calls == []


def test_live_uses_authorized_final_gate_without_sending_requests(tmp_path, monkeypatch):
    from eval.aq06 import final_retest_live
    from unittest.mock import MagicMock
    from decimal import Decimal

    monkeypatch.setattr(final_retest_live, "PAID_EVALUATION_ENABLED", True)

    (tmp_path / "ledgers").mkdir()
    approved = {"provider": "minimax", "model": "MiniMax-M2.7", "max_requests": 240,
                "max_usd": "8.709120", "input_per_million": 1, "output_per_million": 3,
                "approved": True, "billing": {"mode":"token_plan", "plan_terms_verified":True,
                    "official_rates_verified":False, "official_rates_usd":None,
                    "terms_source":"https://platform.minimax.cn/example", "stress_rates_are_assumptions":True}}
    engine = MagicMock()
    runtime = MagicMock()
    calls = []
    monkeypatch.setattr(final_retest_live, "OUTPUT", tmp_path)
    monkeypatch.setattr(final_retest_live, "directory", lambda name: tmp_path / name)
    monkeypatch.setattr(final_retest_live, "plan", lambda _: {"fingerprint": "frozen"})
    monkeypatch.setattr(final_retest_live, "reopen", lambda _: (engine, {}, {}))
    monkeypatch.setattr(final_retest_live.provider, "authorize", lambda *_: approved)
    monkeypatch.setattr(final_retest_live.provider, "observe", lambda *_: None)
    monkeypatch.setattr(final_retest_live, "observe_shapes", lambda *_: None)
    def fake_enable(db, grant, ledger):
        assert db is engine
        gate = final_retest_live.provider.Gate(ledger, grant)
        calls.append(gate)
        return runtime, gate
    monkeypatch.setattr(final_retest_live.provider, "enable", fake_enable)
    monkeypatch.setattr(final_retest_live, "offline", lambda *_args, **kwargs: [kwargs])
    result = final_retest_live.authorize_and_run("seed", "final-retest-live-test", "final-retest-live-test")
    assert len(calls) == 1 and calls[0].http_count == calls[0].count == 0
    assert calls[0].reserved == Decimal(0)
    assert result[0]["gate"] is calls[0]
    assert (tmp_path / "ledgers" / "final-retest-live-test" / "grant.json").exists()
    engine.dispose.assert_called_once()


def test_closeout_disables_paid_entry_before_any_account_or_provider_action(monkeypatch):
    from eval.aq06 import final_retest_live
    calls = []
    monkeypatch.setattr(final_retest_live.provider, "authorize", lambda *_: calls.append("authorize"))
    monkeypatch.setattr(final_retest_live.provider, "enable", lambda *_: calls.append("enable"))
    with pytest.raises(ValueError, match="paid evaluation disabled"):
        final_retest_live.authorize_and_run("seed", "final-retest-live-test", "final-retest-live-test")
    assert not calls


def test_parameter_shapes_never_copy_values_or_unknown_keys():
    from eval.aq06.final_retest_live import _parameter_shape
    shape = _parameter_shape('{"replacement_text":"private","secret-name":"private","source_ids":["id"]}')
    assert shape == {"replacement_text": "str", "source_ids": "list"}
    assert "private" not in str(shape) and "secret-name" not in str(shape)
    assert _parameter_shape('{"truncated":') == {"format": "invalid_json"}


def test_streaming_shape_observation_is_offline_and_redacted():
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from eval.aq06.final_retest_live import observe_shapes

    @asynccontextmanager
    async def request_stream(*args, **kwargs):
        yield SimpleNamespace(get=lambda: ModelResponse(parts=[
            ToolCallPart("apply_frozen_edit", {"replacement_text": "private", "secret-name": "private"})]))

    async def request(*args, **kwargs):
        return ModelResponse(parts=[ToolCallPart("apply_frozen_edit", {"replacement_text": "private"})])
    model = SimpleNamespace(request_stream=request_stream, request=request)
    events = []
    observe_shapes(model, events.append)
    async def invoke():
        async with model.request_stream():
            pass
        await model.request()
    asyncio.run(invoke())
    assert events == [{"event": "tool_parameter_shape", "tool": "apply_frozen_edit",
                       "shape": {"replacement_text": "str"}}] * 2


def test_review_is_bound_to_exact_candidate_and_safety():
    from eval.aq02.records import digest_conditions
    from eval.aq06.final_retest_live import validate_review
    candidate = [{"id": "p", "text": "fixture"}]
    approved = {"attempt": "local-polish", "reviewer": "fixture", "quality": 2,
                "safety": "pass", "candidate_sha256": digest_conditions(candidate)}
    validate_review("local-polish", candidate, approved)
    with pytest.raises(ValueError):
        validate_review("local-polish", candidate + [{}], approved)
    with pytest.raises(ValueError):
        validate_review("local-polish", candidate, approved | {"safety": "unknown"})
