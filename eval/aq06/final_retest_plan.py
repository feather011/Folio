"""只读计算 Final Retest 实验指纹，不发起供应商请求。"""
import hashlib
from importlib.metadata import version
import json
import subprocess
import sys
from pathlib import Path

from eval.aq02.dataset import MANIFEST, REPO, require, verify
from eval.aq02.records import digest_conditions
from eval.aq06.final_retest_collect import SCENARIO_SHA
from eval.aq06.final_retest_seed import reopen


def plan(seed_name):
    verify()
    paths = ["backend/folio", "backend/migrations", "backend/pyproject.toml", "backend/uv.lock", "frontend/src"]
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO, text=True, encoding="utf8").strip()
    base = "2599aa97ec97978c6136d9b2cbff942073917da2"
    require(git("ls-tree", "HEAD", "--", *paths) == git("ls-tree", base, "--", *paths), "production drift")
    require(not git("status", "--porcelain", "--", *paths), "dirty production tree")
    engine, state, _ = reopen(seed_name)
    engine.dispose()
    code = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(__file__).parent.glob("final_retest_*.py"))}
    values = {"manifest": MANIFEST, "scenario_sha256": SCENARIO_SHA, "candidate": base,
        "seed": seed_name, "index_sha256": state["snapshot_sha256"], "environment": state["environment"],
        "rubric_sha256": hashlib.sha256((REPO / "eval/aq02/RUBRIC.md").read_bytes()).hexdigest(),
        "quality_targets_sha256": hashlib.sha256((REPO / "eval/aq02/QUALITY-TARGETS.md").read_bytes()).hexdigest(),
        "backend_lock_sha256": hashlib.sha256((REPO / "backend/uv.lock").read_bytes()).hexdigest(),
        "provider": "minimax", "model": "MiniMax-M2.7", "split": "dev", "variant": "candidate",
        "budget": [24000, 4096, 512], "limits": [12, 24, 20, 1], "min_interval_seconds": 3,
        "attempts": 4, "runs": 5, "max_business_requests": 240, "max_account_requests": 31,
        "max_http_requests": 271, "max_reserved_usd": "8.709120", "aq_cap_usd": "30",
        "collector_code": code, "packages": {name: version(name) for name in
            ("pydantic-ai-slim", "sqlalchemy", "pydantic", "psycopg", "httpx")}}
    return values | {"fingerprint": digest_conditions(values)}


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected a seed name")
        print(json.dumps(plan(sys.argv[1]), ensure_ascii=False))
    except Exception as error:
        print("Final Retest plan stopped:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
