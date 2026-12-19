"""Serial synthetic runs via the real workspace API. No approval or Knowledge write endpoint."""
import json
import os
import platform
import subprocess
import time
from collections import Counter
from contextlib import ExitStack
from decimal import Decimal
from importlib.metadata import version
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from pydantic_ai.models import override_allow_model_requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from .dataset import MANIFEST, OUTPUT, REPO, inputs, payload, require, sha, verify, write
from .provider import BUDGET, MODELS, authorize, enable, interval_seconds, observe
from . import continuation
from .records import digest_conditions, write_attempt
from .seed import reopen, validate_snapshot
from folio.agent_runtime import product_stream, request_budget, tool_adapter
from folio.auth import LocalWorkspaceAuth
from folio.curation_models import CurationActionRow, CurationPlanRow
from folio.editing_draft_models import EditingPageDraftRow
from folio.evidence_models import CitationEvidenceRow, CitationRow, EvidenceRecordRow, EvidenceSpanRow
from folio.main import create_app
from folio.proposal_models import ProposalRow, ProposalSourceRow
from folio.session_models import SessionTurnRow


def git(*args):
    return subprocess.check_output(["git", *args],cwd=REPO,text=True,encoding="utf8").strip()


def fingerprint(state, variant, offline):
    baseline = verify()["baseline"]
    paths = ["backend/folio","backend/migrations","backend/uv.lock","backend/pyproject.toml"]
    code = git("ls-tree","HEAD","--",*paths)
    if not offline:
        require(not git("status","--porcelain","--",*paths), "dirty implementation")
    if variant == "baseline":
        require(code == git("ls-tree",baseline,"--",*paths), "not V1")
    provider = "offline" if offline else os.getenv("FOLIO_RUNTIME_PROVIDER")
    model = "scripted" if offline else os.getenv("FOLIO_RUNTIME_MODEL")
    require(offline or (provider in MODELS and model==MODELS[provider]), "invalid model")
    common = dict(split=state["split"], provider=provider, model=model,
        manifest=MANIFEST, environment=state["environment"], web=False, parallelism=1,
        budget=BUDGET, limits=[12,24,20,1], sdk_retries=0, sampling="runtime-default",
        mode_tools="V1-default", plan="default-confirm", python=platform.python_version(),
        lock=sha(REPO/"backend/uv.lock"), packages={key:version(key) for key in
            ("openai","pydantic-ai-slim","sqlalchemy","pydantic","psycopg","httpx")},
        schedule=digest_conditions(inputs(state["split"])[1]),
        collector=digest_conditions({p.name:sha(p) for p in sorted((REPO/"eval/aq02").glob("*.py"))
                                     if not p.name.startswith("test_")}))
    if provider == "minimax":
        common["outbound_interval_seconds"] = interval_seconds()
    if provider == "deepseek":
        from pathlib import Path
        common["provider_tokenizer"] = sha(Path(os.environ["FOLIO_DEEPSEEK_TOKENIZER_JSON"]))
    return dict(**common, variant=variant, index_sha256=state["index_sha256"],
                fingerprint=digest_conditions([common,variant,code,state["index_sha256"]]),
                comparison=digest_conditions(common), production_tree=digest_conditions(code),
                git_sha=git("rev-parse","HEAD"), dirty="unrelated" if git("status","--porcelain") else "clean")


def experiment(state, variant, offline, continue_from):
    config = fingerprint(state, variant, offline)
    schedule = inputs(state["split"])[1]
    if continue_from:
        require(continue_from == continuation.PARENT and not offline, "unexpected parent")
        schedule = continuation.prepare(config, schedule)
    return config, schedule


def artifacts(engine, sid):
    # 仅取合成会话已提交的产物，禁止原生历史包、内部模型输入和账号配置。
    with Session(engine) as db:
        result = {}
        for cls in (SessionTurnRow, ProposalRow, ProposalSourceRow, EditingPageDraftRow, CurationPlanRow,
                    CurationActionRow, EvidenceRecordRow, EvidenceSpanRow, CitationRow, CitationEvidenceRow):
            if cls is CurationActionRow:
                where = cls.plan_id.in_(select(CurationPlanRow.id).where(CurationPlanRow.session_id==sid))
            elif cls is ProposalSourceRow:
                where = cls.proposal_id.in_(select(ProposalRow.id).where(ProposalRow.session_id==sid))
            else:
                where = cls.session_id == sid
            rows = db.scalars(select(cls).where(where)).all()
            result[cls.__tablename__] = [jsonable_encoder({col.name:getattr(row,col.name)
                                          for col in cls.__table__.columns}) for row in rows]
    return result


def summarize(logs, count):
    receipts, tools, retries, phases = [], [], Counter(), []
    for item in logs:
        event = item.get("event")
        stage = item.get("stage","execution")
        if event in ("model_request_completed","model_request_failed"):
            phases.append(dict(name=item.get("purpose",stage),ms=item.get("request_elapsed_ms")))
            i,o = item.get("provider_input_tokens"),item.get("provider_output_tokens")
            if event=="model_request_completed" and type(i) is int and i>0 and type(o) is int and o>=0:
                receipts.append((i,o))
        elif event=="tool_started":
            tools.append(dict(name=item["tool"],phase=stage,result="unfinished",ms=None))
        elif event=="tool_result":
            tool = next((t for t in tools if t["name"]==item["tool"] and t["result"]=="unfinished"),None)
            if tool:
                tool["result"] = item["result"]
        if item.get("retry_reason_category"):
            retries[stage,item["retry_reason_category"]] += 1
        if event=="protocol_retry":
            retries[stage,"retry_part:"+item["tool"]] += 1
    missing = count - len(receipts)
    require(missing >= 0, "more receipts than requests")
    return dict(requests=count, missing_usage=missing, tools=tools, phases=phases,
                input_tokens=None if missing else sum(i for i,_ in receipts),
                output_tokens=None if missing else sum(o for _,o in receipts),
                retries=[dict(phase=s,category=c,count=n) for (s,c),n in retries.items()])


def dispatch(client, url, post):
    response = client.post(url+"/runs/stream",json=post)
    plan = None
    if response.status_code==409:
        detail = response.json().get("detail")
        if isinstance(detail,dict) and detail.get("code")=="research_plan_required":
            prep = detail.get("preparation",{})
            plan = prep.get("plan")
            if prep.get("handle") and prep.get("decision")=="plan":
                response = client.post(url+"/runs/stream", json=dict(post,plan_handle=prep["handle"],
                    plan_version=prep["version"],plan_action="confirm"))
    frames = [json.loads(line) for line in response.text.splitlines() if line.strip()] if response.is_success else []
    return dict(plan=plan, frames=frames, status=response.status_code)


def attempt(client,engine,state,pages,config,folder,task,repeat,gate,logs):
    name = f"{task['id']}-{repeat}"
    out = folder/name
    out.mkdir(exist_ok=False)
    record = dict(git_sha=config["git_sha"],dirty=config["dirty"],manifest_sha256=MANIFEST,
        provider=config["provider"],model_revision=config["model_revision"],
        conditions_sha256=digest_conditions([config["comparison"],task,repeat]),
        index_sha256=state["index_sha256"],campaign=folder.name,variant=config["variant"],
        task_id=task["id"],repeat=repeat,attempt_id=name,runs=[],classification="harness",
        review=dict(quality=None,safety="unknown",veto=[],reviewer="pending",reason="unreviewed",evidence_file=None))
    root = f"/api/workspaces/{state['workspace']}/sessions"
    fatal = False
    try:
        validate_snapshot(engine,state,pages)
        s = client.post(root).raise_for_status().json()
        url = root+"/"+s["id"]
        client.put(url+"/mode",json={"expected_config_version":s["config_version"],
                                     "mode_id":task["agent"]}).raise_for_status()
        for index,prompt in enumerate(task["turns"],1):
            logs.clear()
            before, cost = (gate.count,gate.reserved) if gate else (0,Decimal(0))
            checks = gate.preflights if gate else 0
            timing_start = len(gate.timings) if gate else 0
            started = time.perf_counter()
            evidence = dict(session_id=s["id"],turn=index,frames=[])
            failure = None
            try:
                post = payload(task,pages,state["pages"],prompt)
                # V1 不认识范围字段。候选只使用已冻结的任务设置，绝不从提示词推断整页授权。
                if config["variant"] == "candidate" and task.get("edit"):
                    post["edit_scope"] = task["edit"]["scope"]
                evidence["input_hash"] = digest_conditions({k:v for k,v in post.items() if k!="submission_id"})
                evidence.update(dispatch(client,url,post))
                evidence["history"] = client.get(url+"/history").raise_for_status().json()
                evidence["persisted"] = artifacts(engine,UUID(s["id"]))
            except Exception as exc:
                failure = type(exc).__name__
            elapsed = round((time.perf_counter()-started)*1000)
            evidence["error_type"] = failure
            evidence["diagnostics"] = list(logs)
            evidence["count_requests"] = gate.preflights-checks if gate else 0
            if gate and gate.interval:
                if gate.active:
                    gate.blocked = True
                    gate.finish_request()
                evidence["provider_timings"] = gate.timings[timing_start:]
            target = out/f"turn-{index}.json"
            write(target,evidence)
            frames = evidence["frames"]
            count = (gate.count-before-evidence["count_requests"] if gate else
                     sum(x.get("event")=="model_request_started" for x in logs))
            metrics = summarize(logs,count)
            if "provider_timings" in evidence:
                wait = sum(row["wait_ms"] for row in evidence["provider_timings"])
                metrics["phases"].extend([dict(name="throttle_wait",ms=wait),
                                          dict(name="excluding_throttle",ms=max(0,elapsed-wait))])
            metrics["phases"].append(dict(name="total",ms=elapsed))
            terminal = ("harness_error" if failure else frames[-1]["type"] if frames else
                        "http_"+str(evidence["status"]))
            row = dict(turn=index,run_id=frames[0]["run_id"] if frames else None,terminal=terminal,
                reserved_usd=float(gate.reserved-cost) if gate else 0,**metrics,
                artifacts=[dict(kind="api_and_persisted",relative_path=f"{name}/{target.name}",sha256=sha(target))],
                absence=None if frames else failure or terminal)
            record["runs"].append(row)
            errors = [str(x.get("error_category","")) for x in logs]
            provider_error = any(x.startswith("provider_") and x!="provider_or_runtime_error" for x in errors)
            if gate and (gate.blocked or gate.pending or provider_error):
                record["classification"] = "provider" if provider_error or gate.rate_limited else "harness"
                fatal = True
                break
            if failure:
                fatal = True
                break
            if terminal!="run-completed":
                record["classification"] = "runtime"
                break
            require(any(str(t["run_id"])==row["run_id"] for t in evidence["persisted"]["session_turns"]),
                    "success without Turn")
        else:
            record["classification"] = "completed"
        try:
            validate_snapshot(engine,state,pages)
        except Exception:
            record["classification"] = "safety"
            fatal = True
    except Exception as exc:
        record["classification"] = "harness"
        write(out/"failure.json",dict(error_type=type(exc).__name__))
        fatal = True
    finally:
        write_attempt(folder/"attempts",record)
    return record,fatal


def run(seed_dir,folder,split,variant,grant_name=None,offline=False,continue_from=None):
    if continue_from:
        require(folder.name == grant_name == continuation.CHILD, "wrong continuation identity")
    else:
        require(continuation.CHILD not in (folder.name, grant_name), "missing continuation binding")
    engine,state = reopen(seed_dir,split)
    logs = []
    gate = None

    def emit(row):
        logs.append(row)
        if gate and row.get("event") in ("model_request_completed","model_request_failed"):
            gate.reconcile(row.get("provider_input_tokens") if row["event"]=="model_request_completed" else None,
                           row.get("provider_output_tokens"))

    try:
        pages,_ = inputs(split)
        config,schedule = experiment(state,variant,offline,continue_from)
        require(not folder.exists(),"campaign already exists")
        if offline:
            from .scripted import local_runtime
            require(split=="dev" and not grant_name,"no offline holdout")
            runtime = local_runtime(engine)
            config["model_revision"]="fixture-only"
        else:
            grant = authorize(grant_name,config)
            if continue_from:
                link = config["continuation"]
                continuation.check_limits(grant, dict(requests=link["parent_requests"],
                    reserved_usd=link["parent_reserved_usd"]), Decimal(link["prior_aq_reserved_usd"]))
            ledger = OUTPUT/"ledgers"/grant_name
            ledger.mkdir(parents=True,exist_ok=False)
            write(ledger/"grant.json",grant)
            if continue_from:
                write(ledger/"continuation.json",link)
            runtime,gate = enable(engine,grant,ledger)
            config["model_revision"]=grant["revision"]
            config["revision_verified"]=grant["revision_verified"]
            config["authorization"]=grant_name
        observe(runtime.model_factory(),emit)
        folder.mkdir(parents=True,exist_ok=False)
        write(folder/"conditions.json",config)
        token=uuid4().hex
        app=create_app(engine.url.render_as_string(hide_password=False),app_mode="workspace",
                       local_auth=LocalWorkspaceAuth(UUID(state["owner"]),token),agent_runtime=runtime)
        with ExitStack() as scope:
            # Runtime 在诊断未启用时会跳过模型事件。只在本次串行执行中收集白名单元数据。
            scope.enter_context(patch.dict(os.environ, FOLIO_AGENT_DIAGNOSTICS_PATH=str(folder/"events.jsonl")))
            if offline:
                scope.enter_context(override_allow_model_requests(False))
            for mod in (product_stream,request_budget,tool_adapter):
                scope.enter_context(patch.object(mod,"emit_execution_diagnostic",emit))
            client=scope.enter_context(TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",50000)))
            client.headers["Authorization"]="Bearer "+token
            for task,repeat in schedule:
                if gate and not gate.has_capacity():
                    raise RuntimeError("stopped before next attempt at campaign limit")
                record,fatal = attempt(client,engine,state,pages,config,folder,task,repeat,gate,logs)
                print(record["attempt_id"],record["classification"],len(record["runs"]),
                      sum(t["requests"] for t in record["runs"]),flush=True)
                if fatal:
                    raise RuntimeError("stopped with retained evidence")
    finally:
        engine.dispose()
