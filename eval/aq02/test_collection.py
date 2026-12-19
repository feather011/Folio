import asyncio
from decimal import Decimal
from types import SimpleNamespace

import pytest
from . import provider
from .dataset import MANIFEST, read, write
from .execute import dispatch, summarize
from .provider import Gate, authorize, check_quota
from eval.final03.budget_gate import install_provider_gate


def grant():
    return dict(model="MiniMax-M2.7", max_usd=12, max_requests=313, input_per_million=1,
                output_per_million=3, manifest=MANIFEST, approved=True, revision="v-test", split="dev",
                variant="baseline", provider="minimax", billing={"mode":"token_plan", "plan_terms_verified":True,
                    "official_rates_verified":False, "official_rates_usd":None,
                    "terms_source":"https://platform.minimax.cn/example", "stress_rates_are_assumptions":True},
                revision_verified=False,
                conditions_sha256="c"*64)


def test_authorization_denied_without_file_or_exact_binding(tmp_path,monkeypatch):
    monkeypatch.setattr(provider,"OUTPUT",tmp_path)
    conf = dict(grant(),fingerprint="c"*64)
    with pytest.raises(ValueError):
        authorize(None,conf)
    with pytest.raises(ValueError):
        authorize("a",conf)
    (tmp_path/"authorizations").mkdir()
    write(tmp_path/"authorizations/a.json",grant())
    assert authorize("a",conf)==grant()
    for key in ("fingerprint","model","provider","split","variant"):
        with pytest.raises(ValueError):
            authorize("a",dict(conf,**{key:"changed"}))
    for i, change in enumerate(({"max_usd":13},{"max_requests":314},{"approved":False},
                                {"billing": grant()["billing"] | {"plan_terms_verified":False}})):
        write(tmp_path/f"authorizations/g{i}.json",grant()|change)
        with pytest.raises(ValueError):
            authorize(f"g{i}",conf)


def test_billing_evidence_distinguishes_plan_prices_and_stress_rates():
    plan = grant()
    provider.validate_billing(plan)
    billing = plan["billing"]
    with pytest.raises(ValueError, match="unverified price"):
        provider.validate_billing(plan | {"billing": billing | {"official_rates_usd": {
            "input_per_million": 0.3, "output_per_million": 1.2}}})
    with pytest.raises(ValueError, match="official paygo price"):
        provider.validate_billing(plan | {"billing": billing | {"mode": "paygo"}})
    with pytest.raises(ValueError, match="not official"):
        provider.validate_billing(plan | {"billing": billing | {"terms_source": "https://example.com/pricing"}})
    paygo = plan | {"billing": billing | {"mode": "paygo", "official_rates_verified": True,
             "official_rates_usd": {"input_per_million": 0.3, "output_per_million": 1.2}}}
    provider.validate_billing(paygo)
    with pytest.raises(ValueError, match="stress rate below"):
        provider.validate_billing(paygo | {"input_per_million": 0.2})


def test_paid_call_blocked_before_dispatch_and_missing_receipt_stays_reserved(tmp_path):
    calls=[]
    async def fake():
        calls.append(1)
    model=SimpleNamespace(model_name="MiniMax-M2.7",client=SimpleNamespace(responses=SimpleNamespace(create=fake)))
    gate=Gate(tmp_path,dict(grant(),max_requests=2))
    install_provider_gate(model,gate)
    gate.reserve(preflight=True)
    gate.finish_preflight()
    asyncio.run(model.client.responses.create())
    gate.reconcile(None,None)
    with pytest.raises(RuntimeError):
        asyncio.run(model.client.responses.create())
    assert len(calls)==1 and gate.reserved == gate.price*2 and gate.preflights==1


def test_usage_and_cost_cap(tmp_path):
    gate=Gate(tmp_path,dict(grant(),max_usd="0.03629"))
    gate.reserve()
    gate.reconcile(1000,200)
    assert gate.reserved == Decimal("0.0016")
    with pytest.raises(RuntimeError):
        gate.reserve()
    assert gate.count==1


def test_longest_delay_and_slow_account(monkeypatch,tmp_path):
    monkeypatch.setattr(provider,"time",lambda: 100)
    assert provider.retry_delay({"retry-after":"Thu, 01 Jan 1970 00:02:00 GMT",
                                 "retry-after-ms":"1000"}) == 20
    assert provider.retry_delay({"retry-after":"bad","retry-after-ms":"5000"}) == 5
    assert provider.retry_delay({"retry-after":"-4","retry-after-ms":"nan"}) is None
    monkeypatch.setenv("AQ06_MIN_INTERVAL_SECONDS","6.5")
    assert Gate(tmp_path,grant()).interval == 6.5
    for bad in ("2.9","inf","NaN"):
        monkeypatch.setenv("AQ06_MIN_INTERVAL_SECONDS",bad)
        with pytest.raises(ValueError):
            Gate(tmp_path,grant())


def test_cancel_during_spacing_keeps_reservation_and_logs_only_wait(tmp_path,monkeypatch):
    gate=Gate(tmp_path,grant())
    gate.reserve()
    gate.next_start=provider.monotonic()+3

    async def cancel(delay):
        raise asyncio.CancelledError

    monkeypatch.setattr(provider,"sleep",cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(gate.start_request("generate"))
    assert gate.blocked and gate.active is None
    gate.reconcile(100, 10)
    assert gate.reserved == gate.price
    row=read(tmp_path/"0001.timing.json")
    assert row["sent"] is False and row["elapsed_ms"]==0 and row["status"] is None


def test_quota_fails_closed():
    for payload in ({}, {"base_resp":{"status_code":0},"model_remains":[]},
                    {"base_resp":{"status_code":0},"model_remains":[dict(model_name="general",
                     current_interval_remaining_percent=100,current_weekly_remaining_percent=0)]}):
        with pytest.raises(ValueError):
            check_quota(payload)


def test_prepare_once_and_post_same_user_intent():
    seen=[]
    def post(url,json):
        seen.append(json)
        if len(seen)==1:
            return SimpleNamespace(status_code=409,json=lambda:dict(detail=dict(code="research_plan_required",
                preparation=dict(decision="plan",plan={"goal":"x"},handle="handle",version=2))))
        return SimpleNamespace(status_code=200,is_success=True,text='{"type":"run-failed"}')
    result=dispatch(SimpleNamespace(post=post),"/session",dict(prompt="x",submission_id="s"))
    assert seen[1]==dict(seen[0],plan_handle="handle",plan_version=2,plan_action="confirm")
    assert result["frames"][0]["type"]=="run-failed"


def test_missing_and_retry_distinct():
    s=summarize([dict(event="model_request_completed",provider_input_tokens=40,provider_output_tokens=3),
                 dict(event="model_request_failed"), dict(event="tool_started",tool="read_page"),
                 dict(event="protocol_retry",tool="output")],2)
    assert s["missing_usage"]==1 and s["input_tokens"] is None
    assert s["tools"][0]["result"]=="unfinished" and s["retries"][0]["count"]==1


def test_count_endpoint_and_generation_share_cap(monkeypatch,tmp_path):
    import httpx
    import httpx2
    from sqlalchemy import create_engine
    for name,value in {"FOLIO_RUNTIME_PROVIDER":"minimax","FOLIO_RUNTIME_MODEL":"MiniMax-M2.7",
                       "MINIMAX_API_KEY":"sk-cp-fixture","FOLIO_RUNTIME_MAX_TOKENS":"24000",
                       "FOLIO_RUNTIME_OUTPUT_TOKENS":"4096","FOLIO_RUNTIME_TOKEN_MARGIN":"512"}.items():
        monkeypatch.setenv(name,value)
    runtime,gate=provider.enable(create_engine("sqlite://"),dict(grant(),max_requests=1),tmp_path)
    client=runtime.model_factory().client
    calls=[]
    async def fake_send(self,request,**kwargs):
        if request.url.path.endswith("remains"):
            return httpx.Response(200,request=request,json=dict(base_resp=dict(status_code=0),model_remains=[
                dict(model_name="general",current_interval_remaining_percent=95,current_weekly_remaining_percent=92)]))
        calls.append(request.url.path)
        return httpx2.Response(200,request=request,json=dict(object="response.input_tokens",input_tokens=100))
    monkeypatch.setattr(httpx.AsyncClient,"_send_single_request",fake_send)
    monkeypatch.setattr(httpx2.AsyncClient,"_send_single_request",fake_send)
    async def check():
        await client.responses.input_tokens.count(model=gate.model_name,input="fixture")
        with pytest.raises(RuntimeError):
            await client.responses.create(model=gate.model_name,input="fixture")
        await client.close()
    asyncio.run(check())
    assert gate.preflights==gate.count==1 and len(calls)==1


@pytest.mark.parametrize("failure", [None, "quota", "count", "generate"])
def test_provider_spacing_and_no_retry(monkeypatch, tmp_path, failure):
    import httpx
    import httpx2
    import openai
    from sqlalchemy import create_engine

    for name, value in {"FOLIO_RUNTIME_PROVIDER":"minimax", "FOLIO_RUNTIME_MODEL":"MiniMax-M2.7",
                        "MINIMAX_API_KEY":"sk-cp-fixture", "FOLIO_RUNTIME_MAX_TOKENS":"24000",
                        "FOLIO_RUNTIME_OUTPUT_TOKENS":"4096", "FOLIO_RUNTIME_TOKEN_MARGIN":"512"}.items():
        monkeypatch.setenv(name, value)
    runtime, gate = provider.enable(create_engine("sqlite://"), grant(), tmp_path)
    write(tmp_path/"grant.json",grant())
    client = runtime.model_factory().client
    starts = []
    now = 100.0

    async def sleep(delay):
        nonlocal now
        now += delay

    async def fake_send(self, request, **kwargs):
        nonlocal now
        quota = request.url.path.endswith("remains")
        kind = "quota" if quota else "count" if request.url.path.endswith("input_tokens") else "generate"
        starts.append((kind, now))
        now += 0.25
        response = httpx.Response if quota else httpx2.Response
        if kind == failure:
            return response(429, request=request, headers={"Retry-After":"61", "X-Private":"secret"},
                            json={"error":{"message":"throttled"}})
        if quota:
            return response(200, request=request, json={"base_resp":{"status_code":0}, "model_remains":[
                dict(model_name="general",current_interval_remaining_percent=95,current_weekly_remaining_percent=92)]})
        if kind == "count":
            return response(200, request=request, json={"object":"response.input_tokens","input_tokens":100})
        return response(200, request=request, json={"object":"response","id":"resp_fixture","output":[]})

    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(httpx2.AsyncClient, "_send_single_request", fake_send)
    monkeypatch.setattr(provider, "monotonic", lambda: now)
    monkeypatch.setattr(provider, "sleep", sleep)

    async def send():
        await client.responses.input_tokens.count(model=gate.model_name, input="fixture")
        await client.responses.create(model=gate.model_name, input="fixture")
        gate.reconcile(100, 10)

    async def run():
        try:
            if failure:
                with pytest.raises(RuntimeError if failure=="quota" else openai.RateLimitError):
                    await send()
                # 即使上层又发出一次失败事件，计数失败也不能被误写成生成回执。
                gate.reconcile(None,None)
                assert gate.blocked
                with pytest.raises(RuntimeError):
                    await client.responses.input_tokens.count(model=gate.model_name, input="fixture")
            else:
                await send()
        finally:
            await client.close()

    asyncio.run(run())
    expected = [("quota",100), ("count",103), ("generate",106)]
    assert starts == expected[:{"quota":1, "count":2}.get(failure, 3)]
    rows = [read(path) for path in sorted(tmp_path.glob("*.timing.json"))]
    assert [row["kind"] for row in rows] == [kind for kind, start in starts]
    assert [row["wait_ms"] for row in rows] == [0,2750,2750][:len(starts)]
    assert all(row["elapsed_ms"] == 250 for row in rows)
    assert "secret" not in str(rows) and "sk-cp-" not in str(rows)
    if failure:
        from .ops.reconcile import verify_ledger
        assert verify_ledger(tmp_path)["unresolved"] == [gate.count]
        assert rows[-1]["status"] == 429 and rows[-1]["retry_after_seconds"] == 61
    else:
        assert not gate.blocked and gate.count == 2 and gate.preflights == 1


def test_continuation_counts_quota_towards_total_network_limit(tmp_path):
    path=tmp_path/"aq06-mm02"
    path.mkdir()
    gate=Gate(path,dict(grant(),max_requests=2))
    gate.reserve(preflight=True)
    gate.finish_preflight()
    with pytest.raises(RuntimeError,match="budget"):
        gate.reserve()
    assert gate.count==1 and gate.blocked
    gate=Gate(path,dict(grant(),max_requests=262))
    gate.count=224
    assert gate.has_capacity()
    gate.count=225
    assert not gate.has_capacity()
