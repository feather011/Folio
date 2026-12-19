"""评测门禁仅用本地合成状态测试，不发起供应商请求。"""
import asyncio
from decimal import Decimal

import pytest

from eval.aq06.final_retest_gate import FinalRetestGate


def grant():
    return {"approved": True, "billing": {"mode":"token_plan", "plan_terms_verified":True,
            "official_rates_verified":False, "official_rates_usd":None,
            "terms_source":"https://platform.minimax.cn/example", "stress_rates_are_assumptions":True},
            "provider": "minimax",
            "model": "MiniMax-M2.7", "max_requests": 240,
            "max_usd": "8.709120", "input_per_million": 1, "output_per_million": 3}


def test_rejects_unbounded_or_unfunded_grants(tmp_path):
    with pytest.raises(ValueError):
        FinalRetestGate(tmp_path, {**grant(), "approved": False}, 0)
    with pytest.raises(ValueError):
        FinalRetestGate(tmp_path, {**grant(), "max_requests": 241}, 0)
    with pytest.raises(ValueError):
        FinalRetestGate(tmp_path, {**grant(), "max_usd": "8.709121"}, 0)
    with pytest.raises(ValueError):
        FinalRetestGate(tmp_path, grant(), "21.3")


def test_reserves_quota_and_business_http_together(tmp_path):
    gate = FinalRetestGate(tmp_path, grant(), "12.023373")
    gate.count = 232
    gate.http_count = 262
    gate.quota_count = 30
    assert gate.has_capacity()  # 下一笔同时需要账户查询和业务请求
    gate.http_count = 270
    assert not gate.has_capacity()
    gate.http_count = 262
    gate.quota_count = 31
    assert not gate.has_capacity()


def test_failed_or_unreserved_http_cannot_proceed(tmp_path):
    gate = FinalRetestGate(tmp_path, grant(), 0)
    with pytest.raises(RuntimeError):
        asyncio.run(gate.start_request("generate"))
    assert gate.blocked
    with pytest.raises(RuntimeError):
        gate.reserve()
    assert gate.count == 0 and gate.reserved == Decimal(0)


def test_quota_count_and_generation_share_spacing(tmp_path, monkeypatch):
    import eval.aq02.provider as provider

    clock = [100.0]
    waits = []

    async def fake_sleep(delay):
        waits.append(delay)
        clock[0] += delay

    monkeypatch.setattr(provider, "monotonic", lambda: clock[0])
    monkeypatch.setattr(provider, "sleep", fake_sleep)
    gate = FinalRetestGate(tmp_path, grant(), "12.023373")

    async def exercise():
        gate.reserve(preflight=True)
        await gate.start_request("quota")
        gate.finish_request()
        await gate.start_request("count")
        gate.finish_preflight()
        gate.reserve()
        await gate.start_request("generate")
        gate.reconcile(100, 10)

    asyncio.run(exercise())
    assert waits == [3.0, 3.0]
    assert [row["kind"] for row in gate.timings] == ["quota", "count", "generate"]
    assert gate.http_count == 3 and gate.quota_count == 1 and gate.count == 2


def test_unknown_usage_keeps_reservation_and_stops(tmp_path):
    gate = FinalRetestGate(tmp_path, grant(), 0)
    gate.reserve()
    gate.reconcile(None, None)
    assert gate.blocked and gate.reserved == Decimal("0.036288")
    with pytest.raises(RuntimeError):
        gate.reserve()
