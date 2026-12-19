import shutil
import pytest

from .dataset import ROOT, directory, inputs, payload, verify
from .seed import database_url


@pytest.mark.parametrize("raw", [
    "sqlite:///local", "postgresql+psycopg://127.0.0.1:18790/folio",
    "postgresql+psycopg://127.0.0.1:5432/folio_test", "postgresql+psycopg://other:18790/folio_test",
    "postgresql+psycopg://127.0.0.1:18790/folio_test?host=other",
])
def test_no_business_db_or_override(raw):
    with pytest.raises(ValueError):
        database_url(raw)


def test_no_path_escape_or_schema_fallback():
    with pytest.raises(ValueError):
        directory("../outside")
    with pytest.raises(ValueError):
        database_url("postgresql+psycopg://127.0.0.1:18790/folio_test","public")


def test_changed_gold_stops_before_seeding(tmp_path):
    shutil.copytree(ROOT, tmp_path/"changed")
    (tmp_path/"changed/dev/gold.jsonl").write_text("[]")
    with pytest.raises(ValueError,match="changed"):
        verify(tmp_path/"changed")


@pytest.mark.parametrize("split,attempts,runs", [("dev",18,19),("hold",24,25)])
def test_schedule_and_requests_do_not_mix_splits_or_gold(split,attempts,runs):
    from folio.agent_runtime.runtime_api import StartRunRequest
    from uuid import uuid4
    pages, schedule = inputs(split)
    mapping = {key: {"page_id": str(uuid4())} for key in pages}
    assert len(schedule) == attempts and sum(len(t["turns"]) for t,_ in schedule) == runs
    assert len({(task["id"], repeat) for task,repeat in schedule}) == attempts
    for task, _ in schedule:
        assert task["id"][0] == split[0].upper()
        for prompt in task["turns"]:
            req = StartRunRequest.model_validate(payload(task,pages,mapping,prompt))
            assert req.prompt == prompt and req.web_enabled is False
            if req.editable_anchor:
                seg = req.editable_anchor.segments[0]
                body = pages[task["edit"]["page"]]["paragraphs"][seg.block_path[0]]
                assert body[seg.start_cp:seg.end_cp] == seg.expected_text
