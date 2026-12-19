import copy
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("aq02_records", Path(__file__).with_name("records.py"))
records = importlib.util.module_from_spec(spec)
spec.loader.exec_module(records)


def sample():
    return dict(git_sha="a"*40, dirty="clean", manifest_sha256="b"*64, provider="test",
        model_revision="v1", conditions_sha256="c"*64, index_sha256="d"*64,
        campaign="dev", variant="baseline", task_id="DR1", repeat=1, attempt_id="attempt_1",
        runs=[], classification="harness", review=dict(quality=None, safety="unknown", veto=[],
        reviewer="pending", reason="not reviewed", evidence_file=None))


def test_failure_record_is_exclusive_and_cannot_escape_directory(tmp_path):
    record = sample()
    path = records.write_attempt(tmp_path, record)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        records.write_attempt(tmp_path, record)
    assert path.read_bytes() == before
    record["attempt_id"] = "../escape"
    with pytest.raises(ValueError):
        records.write_attempt(tmp_path, record)


@pytest.mark.parametrize("field", records.MATCH_FIELDS)
def test_each_condition_mismatch_prevents_pairing(field):
    a = sample()
    b = copy.deepcopy(a)
    b[field] = {"repeat": 2, "task_id": "DR2", "provider": "other", "model_revision": "v2"}.get(field, "e"*64)
    ok, reasons = records.paired(a, b)
    assert not ok and field in reasons


def test_git_change_alone_does_not_disqualify_declared_comparison():
    a = sample()
    b = copy.deepcopy(a)
    b["git_sha"] = "e"*40
    b["variant"] = "candidate"
    assert records.paired(a, b) == (True, ())


def test_review_is_separate_and_cannot_overwrite(tmp_path):
    attempt = sample()
    original = records.write_attempt(tmp_path / "attempts", attempt)
    before = original.read_bytes()
    review = dict(attempt["review"], reviewer="reviewer", reason="manual assessment")
    result = records.write_review(tmp_path / "reviews", attempt, "review_1", review)
    assert result.exists() and original.read_bytes() == before
    with pytest.raises(FileExistsError):
        records.write_review(tmp_path / "reviews", attempt, "review_1", review)
