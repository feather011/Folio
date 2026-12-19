"""Evaluation-only, single-use authorization and outbound accounting."""
import asyncio
import math
import os
import threading
from urllib.parse import urlsplit
from asyncio import sleep
from contextlib import asynccontextmanager
from decimal import Decimal
from email.utils import parsedate_to_datetime
from time import monotonic, time
import httpx

from .dataset import MANIFEST, OUTPUT, directory, read, require, write
from .continuation import CHILD, MAX_NETWORK
from folio.agent_runtime.runtime_service import AgentRuntimeService

MODELS = {"minimax": "MiniMax-M2.7", "deepseek": "deepseek-flash"}
BUDGET = (24000,4096,512)
MIN_INTERVAL = 3.0
QUOTA_PERIOD = 8


def interval_seconds():
    value = float(os.getenv("AQ06_MIN_INTERVAL_SECONDS", str(MIN_INTERVAL)))
    require(math.isfinite(value) and value >= MIN_INTERVAL, "invalid MiniMax spacing")
    return value


def retry_delay(headers):
    delays = []
    for name, divisor in (("retry-after-ms", 1000), ("retry-after", 1)):
        value = headers.get(name)
        if not value:
            continue
        try:
            seconds = float(value) / divisor
            if math.isfinite(seconds) and seconds >= 0:
                delays.append(seconds)
        except ValueError:
            if name == "retry-after":
                try:
                    stamp = parsedate_to_datetime(value)
                    if stamp.tzinfo:
                        delays.append(max(0, stamp.timestamp() - time()))
                except (ValueError, TypeError, OverflowError, OSError):
                    pass
    return max(delays, default=None)


def validate_billing(grant):
    """分别核验套餐模式、官方按量费率和用于上限的压力假设。"""
    billing = grant.get("billing")
    require(isinstance(billing, dict) and set(billing) == {
        "mode", "plan_terms_verified", "official_rates_verified", "official_rates_usd",
        "terms_source", "stress_rates_are_assumptions"}, "invalid billing evidence")
    require(type(billing["plan_terms_verified"]) is bool
            and type(billing["official_rates_verified"]) is bool
            and billing["stress_rates_are_assumptions"] is True, "invalid billing status")
    url = urlsplit(billing["terms_source"] if isinstance(billing["terms_source"], str) else "")
    require(url.scheme == "https" and bool(url.hostname) and not url.username and not url.password,
            "invalid billing source")
    official_domains = {"minimax": ("minimax.cn", "minimaxi.com", "minimax.io"),
                        "deepseek": ("deepseek.com",)}
    require(any(url.hostname == domain or url.hostname.endswith("." + domain)
                for domain in official_domains.get(grant.get("provider"), ())), "billing source not official")
    if billing["mode"] == "token_plan":
        require(billing["plan_terms_verified"] is True, "plan terms not verified")
    else:
        require(billing["mode"] == "paygo" and billing["official_rates_verified"] is True,
                "official paygo price not verified")
    rates = billing["official_rates_usd"]
    if billing["official_rates_verified"]:
        require(isinstance(rates, dict) and set(rates) == {"input_per_million", "output_per_million"},
                "invalid official prices")
        for key in rates:
            rate = Decimal(str(rates[key]))
            require(rate.is_finite() and rate >= 0 and Decimal(str(grant[key])) >= rate,
                    "stress rate below official price")
    else:
        require(rates is None, "unverified price must not be presented as official")


def authorize(name, conditions):
    # 仅接受本机用户单独提供的一次性授权，不能由命令行选择模型而默认开启计费。
    require(name, "authorization missing")
    token = directory(name).name
    path = OUTPUT / "authorizations" / (token + ".json")
    require(path.resolve() == path and path.is_file(), "authorization missing")
    grant = read(path)
    require(set(grant) == {"approved","conditions_sha256","manifest","model","provider",
                            "max_requests","max_usd","input_per_million","output_per_million",
                            "billing","revision","revision_verified","split","variant"}, "invalid grant")
    require(grant["approved"] is True and
            grant["manifest"] == MANIFEST and grant["conditions_sha256"] == conditions["fingerprint"]
            and all(grant[k] == conditions[k] for k in ("provider","model","split","variant"))
            and grant["model"] == MODELS.get(grant["provider"])
            and isinstance(grant["revision"],str) and grant["revision"].strip()
            and type(grant["revision_verified"]) is bool, "authorization mismatch")
    require(type(grant["max_requests"]) is int and 0 < grant["max_requests"] <= (
        313 if grant["split"]=="dev" else 413), "invalid cap")
    for key in ("max_usd","input_per_million","output_per_million"):
        value = Decimal(str(grant[key]))
        require(value.is_finite() and value > 0, "invalid amount")
    validate_billing(grant)
    require(Decimal(str(grant["max_usd"])) <= 12 and Decimal(str(grant["input_per_million"])) >= 1
            and Decimal(str(grant["output_per_million"])) >= 3, "unsafe spending parameters")
    return grant


class Gate:
    def __init__(self, folder, grant):
        self.folder, self.model_name = folder, grant["model"]
        self.max_count, self.limit = grant["max_requests"], Decimal(str(grant["max_usd"]))
        self.in_rate = Decimal(str(grant["input_per_million"]))
        self.out_rate = Decimal(str(grant["output_per_million"]))
        self.price = self.cost(*BUDGET[:2])
        self.lock = threading.Lock()
        self.count = 0
        self.preflights = 0
        self.reserved = Decimal(0)
        self.blocked = False
        self.pending = None
        self.dispatched = 0
        self.next_start = 0.0
        self.timings = []
        self.active = None
        self.interval = interval_seconds() if grant["provider"]=="minimax" else 0
        self.continuation = folder.name == CHILD
        self.rate_limited = False

    def has_capacity(self):
        # 续批将账户查询一并占用网络名额，计数与生成另外做费用预留。
        next_count = self.count + 1
        if self.continuation:
            slots = next_count + 1 + self.count // QUOTA_PERIOD
            if slots > min(self.max_count, MAX_NETWORK):
                return False
        return next_count <= self.max_count and self.reserved+self.price <= self.limit

    async def start_request(self, kind):
        # 同一批仅允许一个在途预留。账户、试算和生成共享出站时钟，跨 Turn 不重置。
        require(self.active is None and not self.blocked, "provider busy or stopped")
        queued = monotonic()
        try:
            while (remaining := self.next_start - monotonic()) > 0:
                await sleep(remaining)
            require(not self.blocked, "provider stopped")
        except BaseException:
            self.blocked = True
            self.record_timing(dict(request=self.pending,kind=kind,sent=False,status=None,
                wait_ms=round((monotonic()-queued)*1000),elapsed_ms=0,retry_after_seconds=None))
            raise
        started = monotonic()
        self.next_start = started + self.interval
        self.active = dict(request=self.pending, kind=kind, started=started, sent=True,
                           wait_ms=round((started-queued)*1000), status=None, retry_after_seconds=None)

    def response_headers(self, response):
        self.active["status"] = response.status_code
        self.active["headers_ms"] = round((monotonic()-self.active["started"])*1000)
        self.active["retry_after_seconds"] = retry_delay(response.headers)
        if not response.is_success:
            self.blocked = True
            self.rate_limited = response.status_code == 429
        if self.active["retry_after_seconds"] is not None:
            self.next_start = max(self.next_start, monotonic()+self.active["retry_after_seconds"])

    def finish_request(self):
        if self.active is None:
            return
        row = self.active
        self.active = None
        row["elapsed_ms"] = round((monotonic()-row.pop("started"))*1000)
        self.record_timing(row)

    def record_timing(self, row):
        self.timings.append(row)
        write(self.folder/f"{len(self.timings):04}.timing.json", row)

    def cost(self, incoming, outgoing):
        return (incoming * self.in_rate + outgoing * self.out_rate) / 1_000_000

    def reserve(self, *, preflight=False):
        with self.lock:
            if self.blocked or self.pending is not None or not self.has_capacity():
                self.blocked = True
                raise RuntimeError("AQ02 budget unavailable")
            # 先落独占预留，再出站。缺回执、中断和取消均不释放。
            self.count += 1
            self.reserved += self.price
            self.pending = self.count
            self.preflights += int(preflight)
            write(self.folder/f"{self.count:04}.reserve.json",
                  {"reserved_usd":str(self.reserved),"request":self.count,"preflight":preflight})

    def finish_preflight(self):
        # 计数调用不计作生成用量，保守保留整笔费用，不虚构供应商账单。
        with self.lock:
            self.finish_request()
            write(self.folder/f"{self.pending:04}.count.json", {"reserved_usd":str(self.reserved)})
            self.pending = None

    def reconcile(self, incoming, outgoing):
        with self.lock:
            if self.pending is None:
                return
            self.finish_request()
            if (not self.blocked and type(incoming) is int and type(outgoing) is int and incoming > 0 and outgoing >= 0
                    and incoming <= BUDGET[0] and outgoing <= BUDGET[1]):
                self.reserved += self.cost(incoming,outgoing) - self.price
            else:
                self.blocked = True
            write(self.folder/f"{self.pending:04}.receipt.json", {"reserved_usd":str(self.reserved),
                  "input":incoming, "output":outgoing, "blocked":self.blocked})
            self.pending = None


def enable(engine, grant, ledger):
    provider = grant["provider"]
    require(os.getenv("FOLIO_RUNTIME_PROVIDER") == provider and
            os.getenv("FOLIO_RUNTIME_MODEL") == MODELS[provider], "wrong provider")
    runtime = AgentRuntimeService.from_environment(engine)
    require(runtime.enabled and (runtime.budget.max_total_tokens,runtime.budget.reserve_output_tokens,
            runtime.budget.safety_margin_tokens) == BUDGET, "wrong runtime budget")
    model = runtime.model_factory()
    require(str(model.client.base_url).rstrip("/") == {
        "minimax":"https://api.minimax.cn/v1","deepseek":"https://api.deepseek.com"
    }[provider], "provider endpoint mismatch")
    model.client.max_retries = 0
    gate = Gate(ledger,grant)
    client = model.client._client

    async def record_response(response):
        gate.response_headers(response)
        if gate.blocked:
            gate.finish_request()

    async def check_dispatch(request):
        if (gate.pending is None or gate.blocked or gate.dispatched == gate.pending
                or request.url.host != model.client.base_url.host or request.url.scheme != "https"):
            gate.blocked = True
            raise RuntimeError("unreserved SDK request")
        gate.dispatched = gate.pending
        if provider == "minimax" and (gate.count-1) % QUOTA_PERIOD == 0:
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=8) as quota:
                    await gate.start_request("quota")
                    response = await quota.get("https://www.minimaxi.com/v1/token_plan/remains",
                        headers={"Authorization":"Bearer "+os.environ["MINIMAX_API_KEY"]})
                    gate.response_headers(response)
                    remaining = check_quota(response.raise_for_status().json())
                    write(ledger/f"{gate.count:04}.quota.json",remaining)
            except Exception:
                gate.blocked=True
                raise RuntimeError("quota not verified") from None
            finally:
                gate.finish_request()
        if provider=="minimax":
            await gate.start_request("count" if request.url.path.endswith("/input_tokens") else "generate")

    def install_hooks(http_client):
        # SDK 在事件循环切换时可能更换自己的客户端。必须在接入前安装同一门禁。
        http_client.follow_redirects = False
        http_client.event_hooks["request"].append(check_dispatch)
        if provider == "minimax":
            http_client.event_hooks["response"].append(record_response)

    install_hooks(client)
    provider_instance = model._provider
    replace_client = provider_instance._set_http_client

    def replace_guarded_client(new_client):
        try:
            install_hooks(new_client)
            replace_client(new_client)
        except BaseException:
            gate.blocked = True
            raise

    provider_instance._set_http_client = replace_guarded_client

    def require_hooks():
        active = model.client._client
        if (active.follow_redirects is not False or check_dispatch not in active.event_hooks["request"]
                or (provider == "minimax" and record_response not in active.event_hooks["response"])):
            gate.blocked = True
            raise RuntimeError("Evaluation HTTP gate unavailable")

    # 最靠近 SDK 请求的两个入口均验证当前客户端。缺失 hooks 时先拒绝，再预留。
    responses = model.client.responses
    create = responses.create

    async def guarded_create(*args, **kwargs):
        require_hooks()
        gate.reserve()
        return await create(*args, **kwargs)

    responses.create = guarded_create
    if provider=="minimax":
        require(os.environ["MINIMAX_API_KEY"].startswith("sk-cp-"),"Token Plan key required")
        counts = model.client.responses.input_tokens
        original = counts.count
        serial = asyncio.Lock()
        async def counted(**kwargs):
            # 同批工具可能同时申请试算，串行记账，避免回执归入另一请求。
            async with serial:
                require_hooks()
                gate.reserve(preflight=True)
                try:
                    response = await original(**kwargs)
                except BaseException:
                    gate.blocked=True
                    gate.finish_request()
                    # 计数预留保持未决，后续模型失败事件不能将它结算成生成回执。
                    gate.pending=None
                    raise
                gate.finish_preflight()
                return response
        counts.count = counted
    return runtime,gate


def check_quota(data):
    require(data.get("base_resp",{}).get("status_code")==0,"quota unavailable")
    row = next((x for x in data["model_remains"] if x["model_name"]=="general"),{})
    remaining = {k:row.get(k) for k in ("current_interval_remaining_percent","current_weekly_remaining_percent")}
    require(all(type(x) in (float,int) and 20 <= x <= 100 for x in remaining.values()),"quota low")
    return remaining


def observe(model, emit):
    """Observe returned model identity and retry parts without retaining prompts or arguments."""
    from pydantic_ai.messages import RetryPromptPart
    original, original_stream = model.request, model.request_stream
    seen = set()

    def before(messages, params):
        from .records import digest_conditions
        schemas = [(t.name,t.parameters_json_schema) for t in [*params.function_tools,*params.output_tools]]
        emit(dict(event="request_schema", schema_sha256=digest_conditions(schemas)))
        for m in messages:
            for part in m.parts:
                if isinstance(part,RetryPromptPart) and id(part) not in seen:
                    seen.add(id(part))
                    emit(dict(event="protocol_retry",tool=part.tool_name or "output"))

    def after(response):
        emit(dict(event="returned_model", model=response.model_name))

    async def request(messages, model_settings, model_request_parameters):
        before(messages, model_request_parameters)
        response = await original(messages, model_settings, model_request_parameters)
        after(response)
        return response

    @asynccontextmanager
    async def stream(messages, model_settings, model_request_parameters, run_context=None):
        before(messages, model_request_parameters)
        async with original_stream(messages,model_settings,model_request_parameters,run_context) as response:
            yield response
            after(response.get())

    model.request, model.request_stream = request, stream
