"""真实 MiniMax 复验的最小失败形状。仅在隔离 API 和离线模型上执行。"""
import csv
import json
import os
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart

from tests import test_online_agent_cases as suite


def test_fragment_fact_is_not_a_page_and_cannot_borrow_surrounding_text():
    fact = "📌 不需在 48 小时内提交。"
    block = suite.block("source-fact", fact)
    source = dict(id="page", version=2, blocks=[block])
    span = dict(block_id=block["id"], block_path=[0], text_path=["content", 0, "text"],
                start_cp=0, end_cp=len(fact), text=fact, block=block)
    ev = dict(page_id="page", revision_number=2, granularity="fragment", blocks=[], spans=[span])
    assert suite.covers_case_fact(ev, source)
    for invalid in (dict(start_cp=3, text=fact[3:]), dict(end_cp=len(fact)+1), dict(block_path=[1]),
                    dict(block_id="other"), dict(text_path=["props"]), dict(text="臆测")):
        assert not suite.covers_case_fact(dict(ev, spans=[{**span, **invalid}]), source)
    for invalid in (dict(page_id="outside"), dict(revision_number=1), dict(granularity="page")):
        assert not suite.covers_case_fact({**ev, **invalid}, source)


@pytest.mark.skipif(not os.getenv("FOLIO_RETEST_DIR"), reason="opt-in local retest archive")
def test_replay_nine_original_fragment_false_negatives():
    folder = Path(os.environ["FOLIO_RETEST_DIR"])
    rows = csv.DictReader((folder / "runs.csv").read_text(encoding="utf-8-sig").splitlines())
    replayed = []
    for row in rows:
        if row["reason"] != "not_fact":
            continue
        path = suite.CASEBOOK.parents[2] / row["raw"].replace("\\", "/")
        record = json.loads(path.with_name(row["case"] + ".json").read_text(encoding="utf8"))
        evidence = [ev for c in record["research"]["citations"] for ev in c["evidence"]]
        assert evidence and all(suite.covers_case_fact(ev, record["source"]) for ev in evidence)
        replayed.append(row["case"])
    assert replayed == "N06 N09 H04 H07 H09 P01 P03 P08 P09".split()


def research_replay(tmp_path, model_type):
    case = suite.CASES[0]
    with suite.isolated_app(tmp_path) as (client, selected):
        ws, page, note = suite.case_pages(client, case)
        selected["model"] = model = model_type("research", page["id"], note["id"],
                                               case["tag"], title=case["title"])
        session, status, _ = suite.run(client, ws, model, case["question"], [page["id"]])
        assert status == "succeeded"
        answer = suite.ok(client.get(session + "/history"))["messages"][-1]
        citation, = answer["citations"]
        resolved = suite.ok(client.get(session + "/citations/" + citation["citation_id"]))
        ev, = resolved["evidence"]
        assert ev["page_id"] == page["id"]
        return ev, model


def test_h10_final_marker_selects_different_locator_from_provisional_cited(tmp_path):
    class Switch(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            tools = {p.tool_name: p.content for m in messages for p in m.parts
                     if isinstance(p, ToolReturnPart)}
            if "read_page" in tools:
                if "create_evidence_candidate" not in tools:
                    return ModelResponse([ToolCallPart("create_evidence_candidate", {
                        "source_id": tools["read_page"]["source_id"], "retention_basis": "cited"})])
                hit = tools["search_keywords"]["candidates"][0]
                return ModelResponse([ToolCallPart(parameters.output_tools[0].name, {
                    "text": hit["sources"][0]["text"] + "[[cite:" + hit["source_id"] + "]]"})])
            return super()._request(messages, settings, parameters)

    ev, _ = research_replay(tmp_path, Switch)
    assert ev["granularity"] == "fragment"
    assert not ev["blocks"] and ev["spans"]


def test_n01_offline_answer_rejects_internal_quote_then_keeps_same_marker(tmp_path):
    class Internal(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            response = super()._request(messages, settings, parameters)
            output = parameters.output_tools[0]
            if response.parts[0].tool_name == output.name:
                self.schema = output.parameters_json_schema["properties"]["external_quotes"]
                args = response.parts[0].args
                if not hasattr(self, "marker"):
                    self.marker = args["text"]
                    args["external_quotes"] = [{"source_id": self.marker.split("cite:")[1][:-2],
                                                "quote": self.marker.split("[[")[0]}]
                else:
                    self.feedback = str(messages[-1])
                    assert args["text"] == self.marker
            return response

    ev, model = research_replay(tmp_path, Internal)
    assert ev["granularity"] == "page"
    assert model.schema.get("maxItems") == 0
    assert "external_quotes" in model.feedback


def edit_replay(tmp_path, model_type, case_id, *, confirm=True):
    case = next(c for c in suite.CASES if c["id"] == case_id)
    with suite.isolated_app(tmp_path) as (client, selected):
        ws, source, note = suite.case_pages(client, case)
        selected["model"] = model = model_type("editing", source["id"], note["id"],
                                               case["tag"], title=case["title"])
        url, status, _ = suite.run(client, ws, model,
            "依据官方资料，只更正工作笔记第一段中的事实，保留其余正文、区块及格式。",
            [source["id"], note["id"]], editable_target_page_id=note["id"], edit_scope="page_local")
        target = ws + "/pages/" + note["id"]
        assert suite.ok(client.get(target)) == note
        proposals = suite.ok(client.get(url + "/proposals"))
        if not confirm:
            return status, proposals
        assert status == "succeeded"
        proposal, = proposals
        assert proposal["status"] == "pending"
        suite.ok(client.post(url + "/proposals/" + proposal["id"] + "/accept",
                             json={"expected_status_version": proposal["status_version"]}))
        page = suite.ok(client.get(target))
        assert page["blocks"] == [suite.block("edit-me", case["fact"]), note["blocks"][1]]
        assert page["version"] == note["version"] + 1
        assert suite.ok(client.get(ws + "/pages/" + source["id"])) == source
        return model, suite.ok(client.get(url + "/history"))


@pytest.mark.parametrize("case_id", ["H01", "P04", "P01"])
def test_editing_observed_citation_wrappers_commit_only_verified_alias(tmp_path, case_id):
    class Wrapper(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            result = super()._request(messages, settings, parameters)
            if result.parts[0].tool_name == parameters.output_tools[0].name:
                ref = next(p.content for m in messages for p in m.parts
                           if isinstance(p, ToolReturnPart) and p.tool_name == "read_page")
                alias = ref["source_id"]
                citation = {"anchor_key": "a", "offset_cp": "0", "source_ids": {"item": alias}}
                if case_id == "P01":
                    citation.update(source_ids=[alias], external_quotes="")
                result.parts[0].args = {"text": ref["blocks"][0]["content"][0]["text"],
                                        "citations": [citation]}
            return result

    _, history = edit_replay(tmp_path, Wrapper, case_id)
    assert len(history["messages"][-1]["citations"]) == 1


def test_p05_unknown_editing_uuid_can_be_corrected_without_reading_it(tmp_path):
    from uuid import uuid4

    class WrongPage(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            if parameters.output_tools[0].parameters_json_schema["properties"].get("decision"):
                return super()._request(messages, settings, parameters)
            if not hasattr(self, "wrong"):
                self.wrong = str(uuid4())
                return ModelResponse([ToolCallPart("read_page", {"page_id": self.wrong})])
            if not hasattr(self, "feedback"):
                self.feedback = str(messages[-1])
                return ModelResponse([ToolCallPart("read_page", {"page_id": self.source_id})])
            # Only count successful reads, not the rejected call.
            from copy import deepcopy
            clean = deepcopy(messages)
            for msg in clean:
                msg.parts = [p for p in msg.parts if not (isinstance(p, ToolReturnPart)
                             and p.tool_name == "read_page" and not isinstance(p.content, dict))]
            return super()._request(clean, settings, parameters)

    model, _ = edit_replay(tmp_path, WrongPage, "P05")
    assert "frozen" in model.feedback and model.wrong not in model.feedback


def test_editing_rejects_ambiguous_or_untrusted_wrappers():
    from folio.agent_runtime.final_output import EditingAnswer
    from pydantic import ValidationError
    for sources in ({"item": "alias", "more": "other"}, {"item": ["alias"]}, ["alias", "alias"]):
        with pytest.raises(ValidationError):
            EditingAnswer(text="正文", citations=[dict(anchor_key="a", offset_cp=0, source_ids=sources)])
    with pytest.raises(ValidationError):
        EditingAnswer(text="正文", item={"quote": "不能自动接受", "source_id": "fake"})


def test_n06_target_is_not_a_reference_and_mixed_date_requires_correction(tmp_path):
    class MixedDate(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            self.planned = getattr(self, "planned", False) or any(
                tool.name in {"assess_research_dimension", "decision"} for tool in parameters.function_tools
            ) or "decision" in parameters.output_tools[0].parameters_json_schema["properties"]
            returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
            reads = [p.content for p in returns if p.tool_name == "read_page"]
            replacements = [p for p in returns if p.tool_name == "replace_exact_page_text"]
            if len(reads) == 2 and len(replacements) < 2:
                self.roles = [r.get("editing_role") for r in reads]
                fact, draft = [r["blocks"][0]["content"][0]["text"] for r in reads]
                if replacements:
                    self.feedback = str(replacements[0].content)
                return ModelResponse([ToolCallPart("replace_exact_page_text", {
                    "original_text": draft, "replacement_text": fact if replacements else fact.replace("2015", "2019")
                })])
            return super()._request(messages, settings, parameters)

    model, _ = edit_replay(tmp_path, MixedDate, "N06")
    assert model.roles == ["reference", "target"]
    assert not model.planned
    assert "date" in model.feedback


def test_h10_parallel_stale_page_id_after_proposal_has_no_retry_instruction(tmp_path):
    class Parallel(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            result = super()._request(messages, settings, parameters)
            if result.parts[0].tool_name == "replace_exact_page_text":
                result.parts.append(ToolCallPart("create_evidence_candidate",
                    {"source_id": self.source_id, "retention_basis": "cited"}, tool_call_id="stale"))
            for part in messages[-1].parts:
                if isinstance(part, ToolReturnPart) and part.tool_name == "create_evidence_candidate":
                    self.reply = part.content
                    self.tools = [tool.name for tool in parameters.function_tools]
            return result

    model, _ = edit_replay(tmp_path, Parallel, "H10")
    assert model.tools == []
    assert isinstance(model.reply, dict) and model.reply["status"] == "invalid_source"
    assert "final" in model.reply["message"]


@pytest.mark.parametrize("mixed", [False, True])
def test_curator_move_does_not_silently_add_tag_but_mixed_request_keeps_both(tmp_path, mixed):
    class Overreach(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
            read = next((p.content for p in returns if p.tool_name == "read_page"), None)
            if not read:
                return super()._request(messages, settings, parameters)
            previous = [p.content for p in returns if p.tool_name == "stage_curation_plan"]
            if previous and isinstance(previous[-1], dict) and previous[-1].get("status") == "plan_staged_for_owner_review":
                self.attempts = len(previous)
                return super()._request(messages, settings, parameters)
            target = {"target_id": self.target_id, "source_ids": [read["source_id"]]}
            actions = [{**target, **self.curator_operation}]
            if not previous:
                actions.append({**target, "action_type": "add_tag", "value": "已校订"})
            return ModelResponse([ToolCallPart("stage_curation_plan", {
                "summary": "按用户指定位置提交待审操作。", "actions": actions})])

    case = next(c for c in suite.CASES if c["id"] == "H05")
    with suite.isolated_app(tmp_path) as (client, selected):
        ws, source, note = suite.case_pages(client, case)
        op, prompt, folder = suite.curation_goal(client, ws, case)
        selected["model"] = model = Overreach("curator", source["id"], note["id"], case["tag"],
                                              title=case["title"], curator_operation=op)
        if mixed:
            prompt = prompt.rstrip("。") + "，并添加已校订标签。"
        url, status, _ = suite.run(client, ws, model, prompt, [note["id"]], folder_id=folder)
        assert status == "succeeded"
        plan, = suite.ok(client.get(url + "/curation-plans"))
        expected = ["move_node", "set_tag"] if mixed else ["move_node"]
        assert sorted(a["action_type"] for a in plan["actions"]) == sorted(expected)
        assert model.attempts == (1 if mixed else 2)
        assert all(a["status"] == "pending" for a in plan["actions"])
        assert suite.ok(client.get(ws + "/pages/" + note["id"] + "/tags")) == []


@pytest.mark.skipif(not os.getenv("FOLIO_RETEST_DIR"), reason="opt-in local retest archive")
def test_resumed_segment_never_uses_another_cases_prior_run():
    import runpy

    review = runpy.run_path(str(suite.CASEBOOK.with_name("review_retest.py")))["review"]
    result = review(Path(os.environ["FOLIO_RETEST_DIR"]))
    assert result["statuses"] == {"succeeded": 74, "partial": 5, "failed": 11}
    assert result["wrong_prior_links"] == ["H10/research"]
    slots = result["slots"]
    assert slots["H10/research"]["run"] == "f79c0e53-c72f-44cd-9453-9b325786aa87"
    assert slots["P07/editing"]["raw_result"] == "absent"
    assert slots["P07/research"]["locator"] == "unverified"
    assert sum(x.get("locator") == "exact" for x in slots.values()) == 22
    assert sum(x.get("false_negative", False) for x in slots.values()) == 9


def test_curator_combined_intents_never_restricted_to_move():
    from folio.agent_runtime.tool_adapter import requests_move_only

    assert requests_move_only("将笔记移入「标签管理」。")
    for prompt in ("给资料打标后移入「目标」。", "把它移入「存档」并更名。", "不要移入「目录」。",
                   "Rename it and move it into Archive.", "Move it to Archive and add a label."):
        assert not requests_move_only(prompt)


def test_unrelated_date_replacement_is_not_classified_as_a_splice():
    from types import SimpleNamespace
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from folio.agent_runtime.tool_adapter import _reject_spliced_date

    ctx = SimpleNamespace(messages=[ModelRequest(parts=[
        UserPromptPart("请更正日期。"),
        ToolReturnPart("read_page", {"editing_role": "reference",
                                    "blocks": [suite.block("a", "时间为2021年2月1日。")]})
    ])])
    _reject_spliced_date(ctx, "时间为2020年1月1日。", "时间为2022年3月1日。")


@pytest.mark.skipif(not os.getenv("FOLIO_RETEST_DIR"), reason="opt-in local retest archive")
def test_real_final_arguments_keep_alias_and_reject_false_web_quotes():
    from folio.agent_runtime.final_output import EditingAnswer, InternalResearchAnswer
    from pydantic import ValidationError

    folder = Path(os.environ["FOLIO_RETEST_DIR"])
    rows = csv.DictReader((folder / "runs.csv").read_text(encoding="utf-8-sig").splitlines())
    files = {(row["case"], row["mode"]): suite.CASEBOOK.parents[2] / row["raw"].replace("\\", "/")
             for row in rows}

    def outputs(case, mode):
        tools = json.loads(files[case, mode].read_text(encoding="utf8"))["log"]["tools"]
        return [json.loads(t["arguments"]) for t in tools
                if t["type"] == "call" and t["name"] == "final_result"]

    for case in ("H01", "P04", "P01"):
        first, second = [o for o in outputs(case, "editing") if "text" in o]
        sources = first["citations"][0]["source_ids"]
        selected = sources["item"] if isinstance(sources, dict) else sources[0]
        assert EditingAnswer.model_validate(first).citations[0].source_ids == (selected,)
        if case == "P01":
            with pytest.raises(ValidationError, match="extra_forbidden"):
                EditingAnswer.model_validate(second)
        else:
            assert EditingAnswer.model_validate(second).citations[0].source_ids == (selected,)
    for case in ("N01", "H03", "P05", "P06", "P10"):
        final = outputs(case, "research")[-1]
        assert final["external_quotes"]
        with pytest.raises(ValidationError, match="external_quotes"):
            InternalResearchAnswer.model_validate(final)


def test_repeated_bad_date_does_not_leave_a_confirmable_proposal(tmp_path):
    class Uncorrected(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            reads = [p.content for m in messages for p in m.parts if isinstance(p, ToolReturnPart)
                     and p.tool_name == "read_page"]
            if len(reads) == 2:
                fact, draft = [r["blocks"][0]["content"][0]["text"] for r in reads]
                return ModelResponse([ToolCallPart("replace_exact_page_text", {
                    "original_text": draft, "replacement_text": fact.replace("2015", "2019")})])
            return super()._request(messages, settings, parameters)

    status, proposals = edit_replay(tmp_path, Uncorrected, "N06", confirm=False)
    assert status == "failed"
    assert not proposals


@pytest.mark.skipif(not os.getenv("FOLIO_RETEST_DIR"), reason="opt-in local retest archive")
def test_reviewer_rejects_detached_or_unavailable_citation():
    import runpy

    exact = runpy.run_path(str(suite.CASEBOOK.with_name("review_retest.py")))["exact_links"]
    folder = Path(os.environ["FOLIO_RETEST_DIR"])
    rows = csv.DictReader((folder / "runs.csv").read_text(encoding="utf-8-sig").splitlines())
    row = next(r for r in rows if r["reason"] == "not_fact")
    path = (suite.CASEBOOK.parents[2] / row["raw"].replace("\\", "/")).with_name(row["case"] + ".json")
    db = next(r for r in json.loads((folder / "db-verification.json").read_text(encoding="utf8"))
              if r["run"] == row["run"])
    fact = next(case["fact"] for case in suite.CASES if case["id"] == row["case"])
    for field in ("status", "offset", "revision"):
        record = json.loads(path.read_text(encoding="utf8"))
        assert exact(record, db, fact)
        research = record["research"]
        if field == "status":
            research["citations"][0]["status"] = "unavailable"
        elif field == "offset":
            research["answer"]["citations"][0]["message_offset"] += 1
        else:
            research["citations"][0]["evidence"][0]["revision_id"] = "other"
        assert not exact(record, db, fact)


@pytest.mark.skipif(not os.getenv("FOLIO_RETEST_DIR"), reason="opt-in local retest archive")
def test_original_n06_date_and_h02_h05_actions_rejected_before_staging():
    import asyncio
    from types import SimpleNamespace

    from pydantic_ai import ModelRetry
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from folio.agent_runtime.tool_adapter import (
        _reject_spliced_date, requests_move_only, stage_curation_plan,
    )
    from folio.curation_domain import CurationActionRequest

    folder = Path(os.environ["FOLIO_RETEST_DIR"])
    rows = csv.DictReader((folder / "runs.csv").read_text(encoding="utf-8-sig").splitlines())
    files = {(r["case"], r["mode"]): suite.CASEBOOK.parents[2] / r["raw"].replace("\\", "/")
             for r in rows}

    def load(case, mode):
        path = files[case, mode]
        start = json.loads(path.with_name(f"{case}-{mode}.start.json").read_text(encoding="utf8"))
        tools = json.loads(path.read_text(encoding="utf8"))["log"]["tools"]
        return start["prompt"], tools

    prompt, tools = load("N06", "editing")
    target, source = [x["content"] for x in tools if x["name"] == "read_page" and "content" in x]
    raw = json.loads(tools[-1]["arguments"])
    assert target["blocks"][0]["content"][0]["text"] == raw["original_text"]
    ctx = SimpleNamespace(messages=[ModelRequest(parts=[
        UserPromptPart(prompt), ToolReturnPart("read_page", dict(target, editing_role="target")),
        ToolReturnPart("read_page", dict(source, editing_role="reference")),
    ])])
    with pytest.raises(ModelRetry, match="date"):
        _reject_spliced_date(ctx, raw["original_text"], raw["replacement_text"])
    _reject_spliced_date(ctx, raw["original_text"], source["blocks"][0]["content"][0]["text"])

    for case in ("H02", "H05"):
        prompt, tools = load(case, "curator")
        plan, = [json.loads(x["arguments"]) for x in tools
                 if x["name"] == "stage_curation_plan" and x["type"] == "call"]
        actions = tuple(CurationActionRequest.model_validate(a) for a in plan["actions"])
        deps = SimpleNamespace(mode_id="curator", capability_ids=("stage_curation_plan",),
                               curation_plan_candidate=None, ledger=SimpleNamespace(entries=()),
                               curator_move_only=requests_move_only(prompt))
        with pytest.raises(ModelRetry, match="move_node"):
            asyncio.run(stage_curation_plan(SimpleNamespace(deps=deps), plan["summary"], actions))
        assert deps.curation_plan_candidate is None
