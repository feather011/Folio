"""离线审核记录与同条件配对，不执行模型请求。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
SCHEMA = json.loads((ROOT / "record.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
MATCH_FIELDS = ("manifest_sha256", "provider", "model_revision", "conditions_sha256", "index_sha256", "task_id", "repeat")


def write_attempt(directory: Path, record: dict) -> Path:
    """每个尝试使用独占创建，失败记录也不能被后续尝试覆盖。"""
    VALIDATOR.validate(record)
    directory.mkdir(parents=True, exist_ok=True)
    name = record["attempt_id"]
    if not name or name in {".", ".."} or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in name):
        raise ValueError("Invalid attempt identity")
    path = directory / (name + ".json")
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return path


def paired(left: dict, right: dict) -> tuple[bool, tuple[str, ...]]:
    """版本可不同，条件与任务身份必须完全一致。"""
    VALIDATOR.validate(left)
    VALIDATOR.validate(right)
    reasons = tuple(field for field in MATCH_FIELDS if left[field] != right[field])
    return not reasons, reasons


def digest_conditions(value: dict) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def write_review(directory: Path, attempt: dict, review_id: str, review: dict) -> Path:
    """审核作为独立追加记录，不改变原始尝试和失败原因。"""
    VALIDATOR.validate(attempt)
    if not review_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in review_id):
        raise ValueError("Invalid review identity")
    candidate = dict(attempt, review=review)
    VALIDATOR.validate(candidate)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (review_id + ".json")
    document = {
        "attempt_id": attempt["attempt_id"],
        "attempt_sha256": digest_conditions(attempt),
        "review": review,
    }
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(document, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    return path
