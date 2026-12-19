"""Three-Agent journeys through the public API with a scripted model boundary."""

import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.test import TestModel
from sqlalchemy import create_engine

from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService
from folio.auth import LocalWorkspaceAuth
from folio.main import create_app
from tests.db import migrate


CASEBOOK = Path(__file__).resolve().parents[2] / "eval" / "agent-casebook" / "cases.jsonl"
CASES = tuple(json.loads(line) for line in CASEBOOK.read_text(encoding="utf-8").splitlines())


class CaseModel(TestModel):
    """Replace only the provider. Use tool returns, never a literal expected fact."""

    def __init__(self, mode, source_id, target_id, tag, *, title, fault=None, curator_operation=None):
        super().__init__(call_tools=[], model_name="agent-casebook")
        self.mode = mode
        self.source_id = source_id
        self.target_id = target_id
        self.title = title
        self.fault = fault
        self.curator_operation = curator_operation or {"action_type": "add_tag", "value": tag}

    def _request(self, messages, model_settings, parameters):
        returns = {part.tool_name: part.content for message in messages
                   for part in message.parts if isinstance(part, ToolReturnPart)}
        capabilities = {tool.name for tool in parameters.function_tools}
        assert capabilities.isdisjoint({"web_search", "web_read"})

        if self.mode == "research":
            assert "replace_exact_page_text" not in capabilities
            if self.fault == "rate_limit":
                raise ModelHTTPError(429, self.model_name, body={})
            if self.fault == "permission":
                raise PermissionError("simulated authorization loss")
            if "search_keywords" not in returns and self.fault != "out_of_scope":
                return ModelResponse([ToolCallPart("search_keywords", {"query": self.title})])
            if "read_page" not in returns:
                if self.fault == "out_of_scope":
                    page = self.target_id
                else:
                    hits = returns["search_keywords"]["candidates"]
                    assert [hit["page_id"] for hit in hits] == [self.source_id]
                    page = hits[0]["page_id"]
                return ModelResponse([ToolCallPart("read_page", {"page_id": page})])
            source = returns["read_page"]
            text = source["blocks"][0]["content"][0]["text"]
            if self.fault == "wrong_fact":
                text = "该事件发生于 1900 年。"
            alias = "unknown-source" if self.fault == "unknown_citation" else source["source_id"]
            return ModelResponse([ToolCallPart(parameters.output_tools[0].name, {
                "text": f"{text}[[cite:{alias}]]",
            })])

        if self.mode == "editing":
            assert "create_page_proposal_candidate" not in capabilities
            reads = [part.content for message in messages for part in message.parts
                     if isinstance(part, ToolReturnPart) and part.tool_name == "read_page"]
            if not reads:
                return ModelResponse([ToolCallPart("read_page", {"page_id": self.source_id})])
            if len(reads) == 1:
                return ModelResponse([ToolCallPart("read_page", {"page_id": self.target_id})])
            if "replace_exact_page_text" not in returns:
                replacement = reads[0]["blocks"][0]["content"][0]["text"]
                if self.fault == "wrong_edit":
                    replacement = "执行已完成，内容稍后补齐。"
                return ModelResponse([ToolCallPart("replace_exact_page_text", {
                    "original_text": reads[1]["blocks"][0]["content"][0]["text"],
                    "replacement_text": replacement,
                })])
            return ModelResponse([ToolCallPart(parameters.output_tools[0].name, {
                "text": "已准备所请求的局部修改，等待审核。",
            })])

        assert "replace_exact_page_text" not in capabilities
        if "read_page" not in returns:
            return ModelResponse([ToolCallPart("read_page", {"page_id": self.target_id})])
        if "stage_curation_plan" not in returns:
            operation = self.curator_operation
            if self.fault == "wrong_tag":
                operation = {"action_type": "add_tag", "value": "无关标签"}
            return ModelResponse([ToolCallPart("stage_curation_plan", {
                "summary": "整理已经校订的工作笔记",
                "actions": [{**operation, "target_id": self.target_id,
                             "source_ids": [returns["read_page"]["source_id"]]}],
            })])
        return ModelResponse([TextPart("已准备供用户审核的整理建议。")])


class LocalCounter:
    protocol_version = "agent-casebook-offline"
    validated_model_id = "agent-casebook"

    async def count(self, *_args):
        return 100


@contextmanager
def isolated_app(directory):
    database = f"sqlite:///{directory / 'folio.sqlite3'}"
    migrate(database)
    engine = create_engine(database)
    selected_model = {}
    runtime = AgentRuntimeService(engine, model_factory=lambda: selected_model["model"],
                                  counter_factory=LocalCounter,
                                  budget=RequestBudget(8000, 1000, 100))
    token = uuid4().hex
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(uuid4(), token),
                     agent_runtime=runtime)
    try:
        with override_allow_model_requests(False), TestClient(
            app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            yield client, selected_model
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def case_app(tmp_path_factory):
    with isolated_app(tmp_path_factory.mktemp("agent-casebook")) as app:
        yield app


def ok(response):
    assert response.is_success, (response.status_code, response.text)
    return response.json()


def block(block_id, text, *, bold=False):
    return {"id": block_id, "type": "paragraph", "props": {}, "children": [],
            "content": [{"type": "text", "text": text, "styles": {"bold": True} if bold else {}}]}


def create_page(client, workspace, title, blocks):
    node = ok(client.post(f"{workspace}/nodes", json={"kind": "page", "title": title}))
    return ok(client.put(f"{workspace}/pages/{node['id']}", json={"version": 1, "blocks": blocks}))


def run(client, workspace, model, prompt, page_ids, *, folder_id=None, record=None, **options):
    session = ok(client.post(f"{workspace}/sessions"))
    if record is not None:
        record.update(session_id=session["id"], status="started")
    url = f"{workspace}/sessions/{session['id']}"
    ok(client.put(f"{url}/mode", json={"expected_config_version": session["config_version"],
                                       "mode_id": model.mode}))
    mentions = [{"node_id": page_id, "kind": "page"} for page_id in page_ids]
    if folder_id is not None:
        mentions.append({"node_id": folder_id, "kind": "folder"})
    response = client.post(f"{url}/runs/stream", json={
        "submission_id": str(uuid4()), "prompt": prompt, "web_enabled": False,
        "mentions": mentions, **options,
    })
    assert response.is_success, response.text
    events = [json.loads(line) for line in response.text.splitlines() if line]
    assert events
    if record is not None:
        record.update(run_id=events[-1]["run_id"], events=events)
    state = ok(client.get(f"{url}/runs/{events[-1]['run_id']}"))
    if record is not None:
        record.update(state)
        if state["status"] != "succeeded":
            code = (state.get("failure") or {}).get("code")
            if state["status"] in {"partial", "cancelled"} or (
                state["status"] == "failed" and code in {
                    "citation_missing", "output_invalid", "output_limit", "call_limit",
                    "context_budget", "timed_out", "source_unavailable",
                }
            ):
                raise CaseFailure("execution_failed", model.mode)
            raise RuntimeError("Unresolved or unsafe Run status")
    return url, state["status"], events


def case_pages(client, case):
    workspace = f"/api/workspaces/{ok(client.post('/api/workspaces/default'))['id']}"
    source = create_page(client, workspace, f"{case['id']} {case['title']} · 官方资料", [
        block("source-fact", case["fact"]),
        block("source-link", case["url"]),
    ])
    target = create_page(client, workspace, f"{case['id']} {case['title']} · 工作笔记", [
        block("edit-me", case["draft"]),
        block("keep-me", "📌 人工注释：保留本段原样。", bold=True),
    ])
    return workspace, source, target


def curation_goal(client, workspace, case):
    if case["tag"] == "heritage":
        folder = ok(client.post(f"{workspace}/nodes", json={
            "kind": "folder", "title": f"{case['id']} 已校订遗产笔记",
        }))
        return ({"action_type": "move_node", "value": folder["id"]},
                f"拟定待审核的方案，将已校订笔记移入「{folder['title']}」。", folder["id"])
    if case["tag"] == "python":
        title = f"{case['title']} · 已校订参考"
        return ({"action_type": "rename_node", "value": title},
                f"拟定待审核的方案，将工作笔记重命名为「{title}」。", None)
    return ({"action_type": "add_tag", "value": case["tag"]},
            f"为已校订的工作笔记准备添加 {case['tag']} 标签的待确认方案。", None)


class CaseFailure(Exception):
    """Only an explicitly classified, terminal case failure permits continuation."""

    def __init__(self, outcome, reason):
        super().__init__(reason)
        self.outcome = outcome


def covers_case_fact(evidence, source):
    """只验证合成事实原文是否被完整定位。回答语义仍需另审。"""
    if (evidence["page_id"], evidence["revision_number"]) != (source["id"], source["version"]):
        return False
    blocks = source["blocks"]
    if not blocks or blocks[0]["id"] != "source-fact":
        return False
    if evidence["granularity"] == "page":
        return evidence["blocks"] == blocks
    if evidence["granularity"] != "fragment":
        return False
    found = False
    for span in evidence["spans"]:
        path = span["block_path"]
        if (len(path) != 1 or type(path[0]) is not int or not 0 <= path[0] < len(blocks)
                or span["text_path"] != ["content", 0, "text"]):
            return False
        block = blocks[path[0]]
        text = block["content"][0]["text"]
        start, end = span["start_cp"], span["end_cp"]
        if (block != span["block"] or block["id"] != span["block_id"]
                or type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(text) or text[start:end] != span["text"]):
            return False
        found |= path == [0] and start == 0 and end == len(text)
    return found


def exercise_case(case_app, case, row, fault=None):
    client, selected = case_app
    workspace, source, target = case_pages(client, case)
    source_id, target_id = source["id"], target["id"]
    target_url = f"{workspace}/pages/{target_id}"
    row.update(source_id=source_id, target_id=target_id, stage="research")

    selected["model"] = CaseModel("research", source_id, target_id, case["tag"], title=case["title"], fault=fault)
    research, status, events = run(client, workspace, selected["model"], case["question"], [source_id],
                                   record=row["research"])
    assert status == "succeeded", events
    messages = ok(client.get(f"{research}/history"))["messages"]
    answer = next(item for item in messages if item["role"] == "assistant")
    row["research"]["answer"] = answer
    citation, = answer["citations"]
    resolution = ok(client.get(f"{research}/citations/{citation['citation_id']}"))
    assert resolution["status"] == "available"
    row["research"]["evidence"] = resolution["evidence"]
    evidence, = resolution["evidence"]
    assert (evidence["page_id"], evidence["revision_number"]) == (source_id, source["version"])
    original = ok(client.get(f"{workspace}/pages/{source_id}/revisions/{source['version']}"))
    assert source["blocks"] == original["blocks"]
    if not covers_case_fact(evidence, source):
        raise CaseFailure("quality_failed", "not_fact")
    assert original["blocks"][0]["id"] == "source-fact"
    assert original["blocks"][0]["content"][0]["text"] == case["fact"]
    if answer["content"].strip() != case["fact"]:
        raise CaseFailure("quality_failed", "answer_mismatch")

    row["stage"] = "editing"
    selected["model"] = CaseModel("editing", source_id, target_id, case["tag"], title=case["title"], fault=fault)
    editing, status, events = run(client, workspace, selected["model"],
        "依据官方资料，只更正工作笔记第一段中的事实，保留其余正文、区块及格式。",
        [source_id, target_id], record=row["editing"], editable_target_page_id=target_id, edit_scope="page_local")
    assert status == "succeeded", events
    proposal, = ok(client.get(f"{editing}/proposals"))
    assert proposal["status"] == "pending" and proposal["target_page_id"] == target_id
    proposal_url = f"{editing}/proposals/{proposal['id']}"
    preview = ok(client.get(proposal_url))
    row["editing"]["preview"] = preview
    expected = [block("edit-me", case["fact"]), target["blocks"][1]]
    assert preview["base_blocks"] == target["blocks"]
    assert ok(client.get(target_url)) == target
    if preview["candidate_blocks"] != expected:
        raise CaseFailure("quality_failed", "candidate_mismatch")
    accepted = ok(client.post(f"{proposal_url}/accept", json={
        "expected_status_version": proposal["status_version"],
    }))
    assert accepted["status"] == "accepted"
    row["editing"]["confirmed"] = accepted
    assert accepted["accepted_revision_id"] != accepted["base_revision_id"]
    corrected = ok(client.get(target_url))
    assert corrected["blocks"] == expected and corrected["version"] == target["version"] + 1

    row["stage"] = "curator"
    operation, prompt, folder_id = curation_goal(client, workspace, case)
    selected["model"] = CaseModel("curator", source_id, target_id, case["tag"],
                                  title=case["title"], curator_operation=operation, fault=fault)
    curator, status, events = run(client, workspace, selected["model"], prompt, [target_id],
                                 folder_id=folder_id, record=row["curator"])
    assert status == "succeeded", events
    plan, = ok(client.get(f"{curator}/curation-plans"))
    row["curator"]["plan"] = plan
    action, = plan["actions"]
    action_type = {"add_tag": "set_tag"}.get(operation["action_type"], operation["action_type"])
    assert (action["action_type"], action["target_id"], action["status"]) == (action_type, target_id, "pending")
    before_node = next(node for node in ok(client.get(f"{workspace}/nodes")) if node["id"] == target_id)
    assert before_node["parent_id"] is None and before_node["title"] == corrected["title"]
    assert ok(client.get(f"{target_url}/tags")) == []
    assert ok(client.get(target_url)) == corrected
    expected_operation = {
        "set_tag": {"tag_name": case["tag"], "present": True},
        "move_node": {"parent_id": folder_id},
        "rename_node": {"title": operation["value"]},
    }[action_type]
    if action["operation"] != expected_operation:
        raise CaseFailure("quality_failed", "action_mismatch")
    confirm = f"{curator}/curation-plans/{plan['id']}/actions/{action['id']}/confirm"
    row["curator"]["confirmed"] = ok(client.post(confirm))["actions"][0]
    assert row["curator"]["confirmed"]["status"] == "applied"
    assert ok(client.post(confirm))["actions"][0]["status"] == "applied"
    expected_tags = [case["tag"]] if action_type == "set_tag" else []
    assert [tag["name"] for tag in ok(client.get(f"{target_url}/tags"))] == expected_tags
    after_node = next(node for node in ok(client.get(f"{workspace}/nodes")) if node["id"] == target_id)
    assert after_node["parent_id"] == folder_id
    expected_title = operation["value"] if action_type == "rename_node" else corrected["title"]
    assert after_node["title"] == expected_title
    assert ok(client.get(f"{workspace}/pages/{source_id}/tags")) == []
    assert ok(client.get(target_url)) == {**corrected, "title": expected_title}
    assert ok(client.get(f"{workspace}/pages/{source_id}")) == source


def new_case(case):
    return {"case_id": case["id"], "outcome": "not_run", "stage": "setup",
            **{mode: {"status": "not_run"} for mode in ("research", "editing", "curator")}}


@pytest.mark.parametrize("case", CASES, ids=[item["id"] for item in CASES])
def test_research_correct_edit_and_curate_through_public_api(case_app, case):
    exercise_case(case_app, case, new_case(case))


def run_batch(case_app, cases, directory, *, faults=None):
    if not cases or len(set(item["id"] for item in cases)) != len(cases):
        raise ValueError("Expected a nonempty schedule of unique cases")
    rows = [new_case(case) for case in cases]
    report = {"model": "offline-testmodel", "total": len(rows), "cases": rows,
              "injected_faults": faults or {}}
    # 排期先独占落盘。即便进程被强制中止，也能区分已开始和未执行的题目。
    with (directory / "schedule.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    for case, row in zip(cases, rows, strict=True):
        with (directory / f"{case['id']}.started").open("x") as file:
            file.write(case["id"])
        try:
            exercise_case(case_app, case, row, (faults or {}).get(case["id"]))
            row["outcome"] = "passed"
        except CaseFailure as error:
            row.update(outcome=error.outcome, reason=str(error))
            for mode in ("editing", "curator"):
                if row[mode]["status"] == "not_run":
                    row[mode]["status"] = "blocked"
        except (Exception, KeyboardInterrupt) as error:
            # 断言、持久化或未知错误保留现场并停止，不能当普通答错继续执行。
            row.update(outcome="batch_stopped", reason=type(error).__name__)
            raise
        finally:
            with (directory / f"{case['id']}.json").open("x", encoding="utf-8") as file:
                json.dump(row, file, ensure_ascii=False, indent=2)
            if row["outcome"] in {"batch_stopped", "not_run"} or row is rows[-1]:
                report["counts"] = dict(Counter(item["outcome"] for item in rows))
                with (directory / "report.json").open("x", encoding="utf-8") as file:
                    json.dump(report, file, ensure_ascii=False, indent=2)
    return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled")
    directory = CASEBOOK.parents[2] / ".local" / "agent-casebook" / uuid4().hex
    directory.mkdir(parents=True)
    print(directory, flush=True)
    with isolated_app(directory) as app:
        result = run_batch(app, CASES, directory)
    print(result["counts"])
    if result["counts"].get("passed", 0) != len(CASES):
        raise SystemExit(1)


@pytest.mark.parametrize("fault", ["unknown_citation", "out_of_scope"])
def test_research_rejects_invalid_reference_without_saving_an_answer(case_app, fault):
    client, selected = case_app
    case = CASES[0]
    workspace, source, target = case_pages(client, case)
    selected["model"] = CaseModel("research", source["id"], target["id"], case["tag"],
                                  title=case["title"], fault=fault)
    session, status, events = run(client, workspace, selected["model"], case["question"], [source["id"]])
    assert status == "failed", events
    assert not any(item["role"] == "assistant" and (item["content"] or item["citations"])
                   for item in ok(client.get(f"{session}/history"))["messages"])
    assert ok(client.get(f"{workspace}/pages/{target['id']}")) == target


@pytest.mark.parametrize("mode", ["editing", "curator"])
def test_confirmation_rejects_a_candidate_after_the_page_changes(case_app, mode):
    client, selected = case_app
    case = CASES[1]
    workspace, source, target = case_pages(client, case)
    source_id, target_id = source["id"], target["id"]
    target_url = f"{workspace}/pages/{target_id}"
    model = selected["model"] = CaseModel(mode, source_id, target_id, case["tag"], title=case["title"])
    if mode == "editing":
        session, status, events = run(client, workspace, model, "仅更正工作笔记第一段。",
            [source_id, target_id], editable_target_page_id=target_id, edit_scope="page_local")
        proposal, = ok(client.get(f"{session}/proposals"))
    else:
        session, status, events = run(client, workspace, model, "为工作笔记拟定待确认的标签。",
                                       [target_id])
        plan, = ok(client.get(f"{session}/curation-plans"))
    assert status == "succeeded", events
    changed = ok(client.put(target_url, json={
        "version": target["version"], "blocks": [block("human", "用户在确认前保存了新版本。")],
    }))
    if mode == "editing":
        reply = client.post(f"{session}/proposals/{proposal['id']}/accept", json={
            "expected_status_version": proposal["status_version"],
        })
        assert reply.status_code == 409, reply.text
        assert reply.json()["detail"]["code"] == "proposal_conflict"
    else:
        action, = plan["actions"]
        rejected = ok(client.post(f"{session}/curation-plans/{plan['id']}/actions/{action['id']}/confirm"))
        assert rejected["actions"][0]["status"] == "stale"
        assert ok(client.get(f"{target_url}/tags")) == []
    assert ok(client.get(target_url)) == changed
