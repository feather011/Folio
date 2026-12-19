"""离线旁路复核。以同案例同模式的原始 Run 为准，绝不修改首次评分或发起模型请求。"""
import argparse
import csv
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from tests.test_online_agent_cases import CASES, covers_case_fact  # noqa: E402


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def exact_links(record, db, fact):
    source = record["source"]
    frozen = db["frozen"][source["id"]]
    if (not db["commit"] or source["blocks"][0]["content"][0]["text"] != fact
            or frozen["revision_number"] != source["version"]):
        return False
    research = record["research"]
    if research["answer"]["citations"] != [c["citation"] for c in research["citations"]]:
        return False
    actual = []
    for detail in research["citations"]:
        link = detail["citation"]
        if (detail["status"] != "available" or not detail["evidence"] or detail["external_sources"] or
                link["external_source_ids"] or
                sorted(link["evidence_ids"]) != sorted(ev["id"] for ev in detail["evidence"])):
            return False
        for ev in detail["evidence"]:
            if ev["revision_id"] != frozen["revision_id"] or not covers_case_fact(ev, source):
                return False
            actual.append([link["citation_id"], ev["id"], ev["granularity"], link["message_offset"]])
    return bool(actual) and sorted(actual) == sorted(db["citations"])


def review(folder):
    with (folder / "runs.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    facts = {case["id"]: case["fact"] for case in CASES}
    runs = {(r["case"], r["mode"]): r["run"] for r in rows}
    expected = {(case, mode) for case in facts for mode in ("research", "editing", "curator")}
    snapshots = read(folder / "db-verification.json")
    db = {x["run"]: x for x in snapshots}
    if (set(runs) != expected or len(rows) != len(expected) or len(snapshots) != len(rows)
            or len(set(runs.values())) != len(rows) or set(db) != set(runs.values())
            or len({r["session"] for r in rows}) != len(rows)):
        raise ValueError("incomplete or duplicate case, mode, session or run")
    hashes = read(folder / "evidence-hashes.json")
    hashes = {key.replace("\\", "/"): digest for key, digest in hashes.items()}
    for relative, digest in hashes.items():
        if sha256((ROOT / relative).read_bytes()).hexdigest() != digest:
            raise ValueError("archive changed: " + relative)
    slots, wrong = {}, set()
    for row in rows:
        case, mode, run = row["case"], row["mode"], row["run"]
        key = case + "/" + mode
        slot = slots[key] = dict(run=run, status=row["status"], original_reason=row["reason"],
                                 standalone=row["standalone"], raw_result="verified")
        relative = row["raw"].replace("\\", "/")
        path = ROOT / relative
        if relative not in hashes:
            raise ValueError("unverified raw path " + key)
        if db[run].get("missing_raw"):
            if row["status"] != "failed" or not path.name.endswith(".start.json"):
                raise ValueError("missing result cannot be counted as success")
            slot["raw_result"] = "absent"
            continue
        raw = read(path)["result"]
        if (raw["run_id"], raw["session_id"], raw["mode"], raw["status"]) != (
                run, row["session"], mode, row["status"]):
            raise ValueError("mismatched raw result " + key)
        companion = path.with_name(case + ".json")
        if mode == "research" and raw["status"] == "succeeded":
            slot["locator"] = "unverified"
        if companion.relative_to(ROOT).as_posix() not in hashes:
            continue
        record = read(companion)
        if record["case_id"] != case or record[mode].get("run_id") != run:
            raise ValueError("mismatched companion " + key)
        for prior in ("research", "editing"):
            if "prior_run" in record[prior] and record[prior]["prior_run"] != runs[case, prior]:
                wrong.add(case + "/" + prior)
        if "locator" in slot:
            if record[mode]["answer"] != raw["history"]["messages"][-1]:
                raise ValueError("mismatched assistant response " + key)
            matched = exact_links(record, db[run], facts[case])
            slot.update(locator="exact" if matched else "mismatch",
                        false_negative=matched and row["reason"] == "not_fact")
    return dict(statuses=Counter(r["status"] for r in rows), wrong_prior_links=sorted(wrong),
                files_checked=len(hashes), slots=slots)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = review(args.analysis)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(result["statuses"], result["wrong_prior_links"], result["files_checked"])
