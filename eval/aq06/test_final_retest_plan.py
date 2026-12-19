"""冻结场景草案的离线完整性检查，不访问模型或数据库。"""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path


FILE = Path(__file__).with_name("final-retest-v1.json")
EXPECTED = "89e3c9e175681e085239ace110ecfcb0365be2b6f78574c49419a4bafd450473"


def test_new_scenario_plan_is_unchanged_and_has_four_attempts_five_runs():
    raw = FILE.read_text(encoding="utf-8").encode("utf-8")
    assert sha256(raw).hexdigest() == EXPECTED
    data = json.loads(raw)
    tasks = data["scenarios"]
    assert len(tasks) == data["attempts"] == 4
    assert sum(len(item["turns"]) for item in tasks) == data["runs"] == 5
    assert len({item["id"] for item in tasks}) == 4
    assert data["web_enabled"] is False
    assert data["split"] == "new-synthetic-only"
    assert {item["agent"] for item in tasks} == {"research", "editing", "curator"}


def test_request_cap_and_cost_arithmetic():
    cost = (Decimal(24000) + Decimal(4096) * 3) / Decimal(1_000_000)
    requests = 5 * (12 + 12) * 2
    assert requests == 240
    assert cost * requests == Decimal("8.709120")
    assert requests + 1 + requests // 8 == 271
    assert Decimal("12.023373") + cost * requests == Decimal("20.732493")
