"""Negative controls for the offline three-agent casebook."""

import json

import pytest

from tests.test_online_agent_cases import CASES, case_app, run_batch


def test_finished_wrong_answer_and_failed_run_do_not_hide_the_next_case(case_app, tmp_path):
    report = run_batch(case_app, CASES[:3], tmp_path, faults={
        "N01": "wrong_fact", "N02": "unknown_citation",
    })
    wrong, failed, good = report["cases"]
    assert wrong["outcome"] == "quality_failed"
    assert wrong["research"]["status"] == "succeeded"
    assert wrong["research"]["answer"]["citations"]
    assert wrong["research"]["answer"]["content"] != CASES[0]["fact"]
    assert wrong["research"]["evidence"][0]["page_id"] == wrong["source_id"]
    assert failed["outcome"] == "execution_failed"
    assert failed["research"]["status"] == "failed"
    assert failed["research"]["failure"]["code"]
    for row in [wrong, failed]:
        assert row["research"]["run_id"]
        assert row["editing"]["status"] == row["curator"]["status"] == "blocked"
    assert good["outcome"] == "passed"
    assert good["curator"]["confirmed"]["status"] == "applied"
    assert len({row["research"]["run_id"] for row in report["cases"]}) == 3
    assert report["total"] == 3
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report
    with pytest.raises(FileExistsError):
        run_batch(case_app, CASES[:3], tmp_path)


@pytest.mark.parametrize(("fault", "code"), [
    ("rate_limit", "provider_rate_limit"), ("permission", "authorization_revoked"),
])
def test_unexpected_failure_stops_batch_and_keeps_unrun_cases(case_app, tmp_path, fault, code):
    with pytest.raises(RuntimeError, match="unsafe Run status"):
        run_batch(case_app, CASES[:2], tmp_path, faults={"N01": fault})
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["counts"] == {"batch_stopped": 1, "not_run": 1}
    first, second = report["cases"]
    assert first["research"]["failure"]["code"] == code
    assert first["research"]["status"] == "failed"
    assert second["research"]["status"] == "not_run"
    assert not (tmp_path / "N02.started").exists()


def test_bad_candidates_keep_upstream_work_and_are_never_confirmed(case_app, tmp_path):
    client, _ = case_app
    report = run_batch(case_app, CASES[:3], tmp_path, faults={
        "N01": "wrong_edit", "N02": "wrong_tag",
    })
    edit, plan, last = report["cases"]
    assert report["counts"] == {"quality_failed": 2, "passed": 1}
    assert edit["stage"] == "editing" and edit["curator"]["status"] == "blocked"
    assert "confirmed" not in edit["editing"]
    assert plan["stage"] == "curator" and plan["editing"]["confirmed"]["status"] == "accepted"
    assert "confirmed" not in plan["curator"]
    assert last["outcome"] == "passed"
    workspace = client.post("/api/workspaces/default").json()["id"]
    pages = f"/api/workspaces/{workspace}/pages"
    assert client.get(f"{pages}/{edit['target_id']}").json()["blocks"] == edit["editing"]["preview"]["base_blocks"]
    assert client.get(f"{pages}/{plan['target_id']}/tags").json() == []
