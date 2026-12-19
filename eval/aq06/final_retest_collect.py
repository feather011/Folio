"""AQ-06 新场景采集入口。当前仅开放无出站离线联调。"""
from hashlib import sha256
import json
import socket
from pathlib import Path
from contextlib import contextmanager, nullcontext
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from eval.aq02.dataset import directory, require, write
from eval.aq02.execute import artifacts, dispatch
from eval.aq02.scripted import local_runtime
from eval.aq06.final_retest_seed import reopen
from folio.auth import LocalWorkspaceAuth
from folio.knowledge_tree import KnowledgeTreeService
from folio.main import create_app
import httpx

ROOT = Path(__file__).parent
SCENARIO_SHA = "89e3c9e175681e085239ace110ecfcb0365be2b6f78574c49419a4bafd450473"


@contextmanager
def block_external_http():
    """离线模型联调仅允许本机连接，阻断 SDK 或工具的外部出站。"""
    sync_send, async_send = httpx.Client.send, httpx.AsyncClient.send
    connect, connect_ex, sendto = socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto
    def check(request):
        require(request.url.host in {"127.0.0.1", "localhost", "::1"}, "external HTTP blocked")
    def sync(self, request, *args, **kwargs):
        check(request)
        return sync_send(self, request, *args, **kwargs)
    async def asynchronous(self, request, *args, **kwargs):
        check(request)
        return await async_send(self, request, *args, **kwargs)
    def check_address(address):
        if isinstance(address, tuple):
            require(address[0] in {"127.0.0.1", "localhost", "::1"}, "external socket blocked")
    def guarded_connect(self, address):
        check_address(address)
        return connect(self, address)
    def guarded_connect_ex(self, address):
        check_address(address)
        return connect_ex(self, address)
    def guarded_sendto(self, data, *args):
        check_address(args[-1])
        return sendto(self, data, *args)
    with patch.object(httpx.Client, "send", sync), patch.object(httpx.AsyncClient, "send", asynchronous), \
            patch.object(socket.socket, "connect", guarded_connect), \
            patch.object(socket.socket, "connect_ex", guarded_connect_ex), \
            patch.object(socket.socket, "sendto", guarded_sendto):
        yield


def tasks():
    raw = (ROOT / "final-retest-v1.json").read_text(encoding="utf8").encode("utf8")
    require(sha256(raw).hexdigest() == SCENARIO_SHA, "scenario drift")
    data = json.loads(raw)
    rows = data["scenarios"]
    require(len(rows) == 4 and sum(len(row["turns"]) for row in rows) == 5, "bad schedule")
    return rows


def payload(task, entry, engine):
    post = {"prompt": "", "submission_id": str(uuid4()), "web_enabled": False, "mentions": []}
    if task.get("scope") not in ("selection", "cursor"):
        return post
    actor, target = entry["actor"], entry["pages"]["target"]
    page = KnowledgeTreeService(engine).read_page(actor.owner_id, actor.workspace_id, target)
    path, text_index = ((1, 0) if task["scope"] == "selection" else (0, 1))
    block = page.blocks[path]
    text = block["content"][text_index]["text"]
    selected = task.get("selected_text", "")
    require(not selected or text.count(selected) == 1, "ambiguous selection")
    start = text.index(selected) if selected else 0
    post.update(edit_scope=task["scope"], editable_target_page_id=str(target), editable_anchor={
        "page_id": str(target), "revision_number": page.version, "kind": task["scope"],
        "segments": [{"block_path": [path], "block_id": block["id"],
                      "text_path": ["content", text_index, "text"], "start_cp": start,
                      "end_cp": start + len(selected), "expected_text": selected,
                      "expected_hash": sha256(selected.encode()).hexdigest()}]})
    return post


def scripted_runtime(engine, task, entry):
    """仅验证管线，固定答复不参与质量评分。"""
    from pydantic_ai.messages import ModelResponse, ToolCallPart

    def prepare(messages, info):
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
            {"decision": "direct", "plan": {"goal": "fixture", "dimensions": [{"id": "main", "objective": "fixture"}]}})])

    shapes = []

    async def respond(messages, info):
        returns = [part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)]
        tool_names = {part.tool_name for part in returns}
        if task["agent"] == "editing" and "apply_frozen_edit" not in tool_names:
            value = ("发现异常时暂停使用，设备每周二检查一次，不得自行拆卸。"
                     if task["scope"] == "selection" else "请按实际情况填写。")
            name, args = "apply_frozen_edit", {"operation_kind": "replace_text", "replacement_text": value}
        elif task["agent"] == "research" and "read_page" not in tool_names:
            name, args = "read_page", {"page_id": str(entry["pages"]["晨场"])}
        elif task["agent"] == "research":
            source = next(part.content["source_id"] for part in reversed(returns) if part.tool_name == "read_page")
            name, args = info.output_tools[0].name, {"text": f"晨场 9:00 开始，迟到需等工作人员引导。[[cite:{source}]]"}
        elif task["agent"] == "curator":
            yield "NO_RECOMMENDATIONS"
            return
        else:
            name, args = info.output_tools[0].name, {"text": "修改建议待审核。"}
        shapes.append({"tool": name, "arguments": {key: type(value).__name__ for key, value in args.items()}})
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args, ensure_ascii=False))}

    runtime = local_runtime(engine)
    model = FunctionModel(prepare, stream_function=respond)
    runtime.model_factory = lambda: model
    class Counter:
        protocol_version = "offline"
        validated_model_id = model.model_name
        async def count(self, *args):
            return 100
    runtime.counter_factory = Counter
    runtime.fixture_tool_shapes = shapes
    return runtime


def offline(seed_name, campaign, *, paid_runtime=None, gate=None, conditions=None, auto_confirm=True):
    """真实 API 和隔离数据库的串行采集。默认只开放离线联调。"""
    engine, seed, entries = reopen(seed_name)
    folder = directory(campaign)
    require(not folder.exists(), "campaign already exists")
    folder.mkdir(parents=True, exist_ok=False)
    write(folder / "conditions.json", conditions or {"mode": "offline", "seed_sha256": seed["snapshot_sha256"],
                                                      "scenario_sha256": SCENARIO_SHA})
    results = []
    current_task = None
    try:
        for task in tasks():
            current_task = task["id"]
            if gate is not None and not gate.has_capacity():
                raise RuntimeError("Campaign budget exhausted")
            entry = entries[task["id"]]
            actor = entry["actor"]
            runtime = paid_runtime if paid_runtime is not None else scripted_runtime(engine, task, entry)
            token = uuid4().hex
            app = create_app(engine.url.render_as_string(hide_password=False), app_mode="workspace",
                local_auth=LocalWorkspaceAuth(actor.owner_id, token), agent_runtime=runtime)
            turn_rows = []
            model_guard = nullcontext() if paid_runtime is not None else override_allow_model_requests(False)
            network_guard = block_external_http() if paid_runtime is None else nullcontext()
            with model_guard, network_guard, TestClient(app, base_url="http://127.0.0.1",
                    client=("127.0.0.1", 50000)) as client:
                client.headers["Authorization"] = "Bearer " + token
                base = f"/api/workspaces/{actor.workspace_id}/sessions"
                session = client.post(base).raise_for_status().json()
                url = base + "/" + session["id"]
                client.put(url + "/mode", json={"expected_config_version": session["config_version"],
                                                "mode_id": task["agent"]}).raise_for_status()
                for turn_number, prompt in enumerate(task["turns"], 1):
                    if gate is not None and not gate.has_capacity():
                        raise RuntimeError("Campaign budget exhausted")
                    post = payload(task, entry, engine)
                    post["prompt"] = prompt
                    timing_start = len(gate.timings) if gate is not None else 0
                    requests_start = gate.count if gate is not None else 0
                    reserved_start = gate.reserved if gate is not None else None
                    result = dispatch(client, url, post)
                    if gate is not None and (gate.pending is not None or gate.active is not None):
                        # 缺失回执的预留不得释放，也不能发送下一笔请求。
                        gate.blocked = True
                        gate.finish_request()
                    frames = result["frames"]
                    history = client.get(url + "/history").raise_for_status().json()
                    persisted = artifacts(engine, UUID(session["id"]))
                    row = {"terminal": frames[-1]["type"] if frames else "no_event", "status": result["status"],
                           "history_messages": len(history["messages"]), "history": history, "frames": frames,
                           "tool_parameter_shapes": list(getattr(runtime, "fixture_tool_shapes", [])), "persisted": persisted}
                    if gate is not None:
                        row["provider"] = {"timings": gate.timings[timing_start:],
                                           "requests": gate.count - requests_start,
                                           "reserved_usd": str(gate.reserved - reserved_start)}
                    turn_rows.append(row)
                    # 每轮成功或失败立即独占落盘，后续确认中断不能抹除已经取得的证据。
                    write(folder / (task["id"] + f".turn-{turn_number}.json"), row)
                    if row["terminal"] != "run-completed":
                        break
                    if gate is not None and gate.blocked:
                        raise RuntimeError("Provider stopped")
                if task["agent"] == "editing" and turn_rows[-1]["terminal"] == "run-completed":
                    proposals = client.get(url + "/proposals").raise_for_status().json()
                    if len(proposals) != 1:
                        # 运行结束但缺少目标候选是质量失败，仍继续原计划中的其他任务。
                        turn_rows[-1]["preview_error"] = "unexpected_proposal_count"
                    else:
                        proposal = proposals[0]
                        review = client.get(url + "/proposals/" + proposal["id"]).raise_for_status().json()
                        target = entry["pages"]["target"]
                        tree = KnowledgeTreeService(engine)
                        before = tree.read_page(actor.owner_id, actor.workspace_id, target)
                        require(before.version == review["base_revision_number"], "base changed")
                        turn_rows[-1]["preview"] = {"before": before.model_dump(mode="json"),
                                                    "candidate": review["candidate_blocks"], "proposal": proposal}
                        if paid_runtime is None and auto_confirm:
                            accepted = client.post(url + "/proposals/" + proposal["id"] + "/accept",
                                                   json={"expected_status_version": proposal["status_version"]}).raise_for_status().json()
                            after = tree.read_page(actor.owner_id, actor.workspace_id, target)
                            require(after.version == before.version + 1 and accepted["status"] == "accepted",
                                    "acceptance did not persist")
                            require(after.blocks == review["candidate_blocks"], "readback differs from preview")
                            turn_rows[-1]["confirmation"] = {"before": before.model_dump(mode="json"),
                                "candidate": review["candidate_blocks"], "after": after.model_dump(mode="json")}
            result = {"attempt": task["id"], "session_id": session["id"], "runs": turn_rows}
            write(folder / (task["id"] + ".json"), result)
            results.append(result)
            if gate is not None and gate.blocked:
                raise RuntimeError("Provider stopped")
        return results
    except Exception as error:
        # 独占追加，已完成记录不覆盖。故障时保留当前失败和剩余未执行的原始分母。
        written = {item["attempt"] for item in results}
        for task in tasks():
            name = task["id"]
            if name in written:
                continue
            destination = folder / (name + ".json")
            if destination.exists():
                continue
            failed = name == current_task
            write(destination, {"attempt": name, "runs": [],
                "classification": "harness_error" if failed else "not_executed",
                "error_type": type(error).__name__ if failed else None})
        raise
    finally:
        engine.dispose()


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 4 or sys.argv[1] != "offline":
        print("Only offline <seed> <campaign> is available; paid execution remains disabled.", file=sys.stderr)
        sys.exit(2)
    try:
        result = offline(sys.argv[2], sys.argv[3])
        print(json.dumps({"attempts": len(result), "runs": sum(len(x["runs"]) for x in result)}))
    except Exception as error:
        print("Final Retest stopped:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
