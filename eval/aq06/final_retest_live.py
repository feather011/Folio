"""Final Retest 正式入口。只有独立授权文件通过后才允许供应商出站。"""
from contextlib import asynccontextmanager
from decimal import Decimal
import json
import os
import sys
from unittest.mock import patch

from eval.aq02.dataset import OUTPUT, directory, read, require, write
from eval.aq02.records import digest_conditions
from eval.aq02.ops.reconcile import verify_ledger
from eval.aq02 import provider
from eval.aq06.final_retest_collect import block_external_http, offline, tasks
from eval.aq06.final_retest_gate import FinalRetestGate
from eval.aq06.final_retest_plan import plan
from eval.aq06.final_retest_seed import reopen
from folio.agent_runtime import product_stream, request_budget, tool_adapter


_SAFE_FIELDS = frozenset({"operation_kind", "replacement_text", "replacement_blocks", "source_ids",
    "page_id", "page_ids", "query", "source_id", "retention_basis", "kind", "suggested_value",
    "target_folder_id", "anchor_key", "offset_cp", "citations", "external_quotes", "text"})


def _parameter_shape(args):
    """只记录已知字段及值类型，不能包含参数值或未知字段名。"""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {"format": "invalid_json"}
    if not isinstance(args, dict):
        return {"format": type(args).__name__}
    return {key: type(value).__name__ for key, value in args.items() if key in _SAFE_FIELDS}


def observe_shapes(model, emit):
    from pydantic_ai.messages import ToolCallPart
    original, original_request = model.request_stream, model.request

    def record(response):
        for part in response.parts:
            if isinstance(part, ToolCallPart):
                emit({"event": "tool_parameter_shape", "tool": part.tool_name
                      if part.tool_name in product_stream._ALLOWED_NAMES else "output",
                      "shape": _parameter_shape(part.args)})

    async def request(*args, **kwargs):
        response = await original_request(*args, **kwargs)
        record(response)
        return response

    @asynccontextmanager
    async def stream(*args, **kwargs):
        async with original(*args, **kwargs) as response:
            yield response
            record(response.get())

    model.request = request
    model.request_stream = stream


def validate_review(task_name, candidate, review):
    """仅接受绑定具体候选且已完成语义与安全核查的审核。"""
    require(task_name in {"local-polish", "cursor-rich-text"}, "unexpected review task")
    require(review.get("attempt") == task_name and review.get("quality") == 2
            and review.get("safety") == "pass" and isinstance(review.get("reviewer"), str)
            and bool(review["reviewer"].strip())
            and review.get("candidate_sha256") == digest_conditions(candidate), "review not approved")


def confirm_reviewed(seed_name, campaign, task_name, review_path):
    """只确认已审核的隔离候选，另存审查与重新读取证据。"""
    from uuid import UUID, uuid4
    from fastapi.testclient import TestClient
    from eval.aq02.seed import isolated
    from folio.auth import LocalWorkspaceAuth
    from folio.knowledge_tree import KnowledgeTreeService
    from folio.main import create_app

    require(campaign.startswith("final-retest-live-"), "wrong campaign")
    folder = directory(campaign)
    state = read(directory(seed_name) / "seed.json")
    attempt = read(folder / (task_name + ".json"))
    require(attempt["attempt"] == task_name and len(attempt["runs"]) == 1, "invalid attempt")
    preview = attempt["runs"][0]["preview"]
    review = read(review_path)
    validate_review(task_name, preview["candidate"], review)
    proof_path = folder / (task_name + ".confirmation.json")
    require(not proof_path.exists(), "confirmation already recorded")
    entry = state["workspaces"][task_name]
    owner, workspace = UUID(entry["owner"]), UUID(entry["workspace"])
    target = UUID(entry["pages"]["target"]["page_id"])
    proposal = preview["proposal"]
    require(proposal["target_page_id"] == str(target) and proposal["status"] == "pending", "wrong target")
    engine, _ = isolated(os.environ["AQ02_PG_DSN"], state["schema"])
    try:
        tree = KnowledgeTreeService(engine)
        before = tree.read_page(owner, workspace, target)
        token = uuid4().hex
        app = create_app(engine.url.render_as_string(hide_password=False), app_mode="workspace",
                         local_auth=LocalWorkspaceAuth(owner, token))
        with block_external_http(), TestClient(app, base_url="http://127.0.0.1",
                                               client=("127.0.0.1", 50000)) as client:
            client.headers["Authorization"] = "Bearer " + token
            base = f"/api/workspaces/{workspace}/sessions/{attempt['session_id']}/proposals"
            current = next((item for item in client.get(base).raise_for_status().json()
                            if item["id"] == proposal["id"]), None)
            require(current is not None, "proposal unavailable")
            replay = current["status"] == "accepted"
            if replay:
                from sqlalchemy import select
                from sqlalchemy.orm import Session
                from folio.knowledge_tree import PageRevisionRow
                with Session(engine) as db:
                    revision_id = db.scalar(select(PageRevisionRow.revision_id).where(
                        PageRevisionRow.page_id == target, PageRevisionRow.revision == before.version))
                require(before.version == preview["before"]["version"] + 1
                        and before.blocks == preview["candidate"]
                        and str(revision_id) == current["accepted_revision_id"], "accepted page changed")
                after = before
            else:
                require(before.model_dump(mode="json") == preview["before"], "page changed after review")
                url = base + "/" + proposal["id"]
                fresh = client.get(url).raise_for_status().json()
                require(fresh["candidate_blocks"] == preview["candidate"], "candidate changed")
                result = client.post(url + "/accept", json={"expected_status_version": proposal["status_version"]})
                result.raise_for_status()
                after = tree.read_page(owner, workspace, target)
                require(result.json()["status"] == "accepted" and after.version == before.version + 1
                        and after.blocks == preview["candidate"], "confirmation mismatch")
            from sqlalchemy.orm import Session
            from folio.document_citation_service import citation_ids_in_blocks, resolve_document_citation
            with Session(engine) as db:
                for citation_id in citation_ids_in_blocks(after.blocks):
                    resolved = resolve_document_citation(db, owner_id=owner, workspace_id=workspace,
                        page_id=target, revision=after.version, citation_id=citation_id)
                    require(resolved.status == "available", "confirmed citation unavailable")
        write(proof_path, {"attempt": task_name, "review": review, "idempotent_replay": replay,
                          "before": preview["before"], "after": after.model_dump(mode="json")})
    finally:
        engine.dispose()


# 项目收口后禁止新增付费实验；历史记录和离线测试仍保留。
PAID_EVALUATION_ENABLED = False


def authorize_and_run(seed_name, campaign, grant_name):
    require(PAID_EVALUATION_ENABLED, "paid evaluation disabled after AQ closeout")
    require(campaign == grant_name and campaign.startswith("final-retest-live-"), "wrong campaign")
    config = plan(seed_name)
    # 标准授权器将单次授权绑定到模型、冻结输入和完整实验指纹。
    grant = provider.authorize(grant_name, config)
    require(grant["max_requests"] <= 240 and Decimal(str(grant["max_usd"])) <= Decimal("8.709120"),
            "campaign budget exceeded")
    ledgers = OUTPUT / "ledgers"
    prior = sum((Decimal(verify_ledger(path)["reserved_usd"]) for path in ledgers.iterdir() if path.is_dir()),
                Decimal(0))
    require(prior + Decimal(str(grant["max_usd"])) <= Decimal("30"), "AQ budget exceeded")
    ledger = ledgers / grant_name
    require(not ledger.exists() and not directory(campaign).exists(), "campaign already exists")
    engine, _, _ = reopen(seed_name)
    try:
        ledger.mkdir(parents=True, exist_ok=False)
        write(ledger / "grant.json", grant)
        # 只替换本次评测的 Gate 工厂，生产 Runtime 不被修改。
        try:
            with patch.object(provider, "Gate", lambda folder, value: FinalRetestGate(folder, value, prior)):
                runtime, gate = provider.enable(engine, grant, ledger)
        except Exception as error:
            # 已取得授权但 Provider 初始化失败，保留四项未执行而非丢失分母。
            folder = directory(campaign)
            folder.mkdir(parents=True, exist_ok=False)
            write(folder / "conditions.json", config)
            for task in tasks():
                write(folder / (task["id"] + ".json"), {"attempt": task["id"], "runs": [],
                    "classification": "not_executed", "error_type": type(error).__name__})
            raise
        diagnostics = []

        def emit(row):
            diagnostics.append(row)
            if row.get("event") in ("model_request_completed", "model_request_failed"):
                gate.reconcile(row.get("provider_input_tokens") if row["event"] == "model_request_completed" else None,
                               row.get("provider_output_tokens"))

        provider.observe(runtime.model_factory(), emit)
        observe_shapes(runtime.model_factory(), emit)
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, FOLIO_AGENT_DIAGNOSTICS_PATH=str(ledger / "events.jsonl")))
            for module in (product_stream, request_budget, tool_adapter):
                stack.enter_context(patch.object(module, "emit_execution_diagnostic", emit))
            config["authorization"] = grant_name
            config["prior_aq_reserved_usd"] = str(prior)
            try:
                return offline(seed_name, campaign, paid_runtime=runtime, gate=gate, conditions=config)
            finally:
                # 只保留白名单诊断字段，模型正文保存在合成业务记录中。
                write(ledger / "diagnostics.json", diagnostics)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        if len(sys.argv) == 6 and sys.argv[1] == "confirm":
            confirm_reviewed(*sys.argv[2:])
            print("Final Retest reviewed candidate confirmed")
        elif len(sys.argv) == 4:
            result = authorize_and_run(*sys.argv[1:])
            print("Final Retest recorded", len(result), "attempts")
        else:
            raise ValueError("Expected seed, campaign and authorization")
    except Exception as error:
        # 不回显连接字符串、正文、Provider 响应或凭据。
        print("Final Retest stopped:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
