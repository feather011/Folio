"""Only frozen synthetic inputs enter a run. Gold is never parsed by the runner."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from .records import ROOT

REPO = ROOT.parents[1]
sys.path.insert(0, str(REPO / "backend"))
OUTPUT = REPO / ".local" / "aq02"
MANIFEST = "d231f778387dec7b9dfc8db7c83e7bb96fb0890161faa7bbb6318796556d8bb0"
CORE = ("DR1", "DE1", "DC3")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8"))


def write(path, data):
    content = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
    with path.open("x", encoding="utf8", newline="\n") as out:
        out.write(content + "\n")
        out.flush()
        os.fsync(out.fileno())


def verify(root=ROOT):
    require(sha(root / "manifest.json") == MANIFEST, "changed release")
    manifest = read(root / "manifest.json")
    for name, digest in manifest["files"].items():
        require(sha(root / name) == digest, "changed " + name)
    return manifest


def inputs(split):
    require(split in ("dev", "hold"), "unknown split")
    verify()
    def rows(name):
        return {r["id"]: r for line in (ROOT / split / (name + ".jsonl")).read_text("utf8").splitlines()
                if (r := json.loads(line))}
    tasks = rows("tasks")
    schedule = [(task, 1) for task in tasks.values()]
    if split == "dev":
        schedule.extend((tasks[k], i) for i in (2, 3) for k in CORE)
    return rows("pages"), schedule


def directory(name):
    require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", name), "campaign name")
    dest = OUTPUT / name
    require(dest.resolve() == dest, "output must not be redirected")
    return dest


def blocks(page):
    return [dict(id=f"{page['id'].lower()}-{i}", type="paragraph", props={}, children=[],
                 content=[dict(type="text", text=p, styles={})])
            for i, p in enumerate(page["paragraphs"], 1)]


def payload(task, pages, mapping, prompt):
    from uuid import uuid4
    post = dict(prompt=prompt, submission_id=str(uuid4()), web_enabled=False,
                mentions=[dict(kind="page", node_id=mapping[k]["page_id"]) for k in task["mentions"]])
    edit = task.get("edit")
    if not edit or edit["scope"] == "create":
        return post
    page = edit["page"]
    post["editable_target_page_id"] = mapping[page]["page_id"]
    if edit["scope"] in ("selection", "cursor"):
        i = edit["paragraph"] - 1
        block = blocks(pages[page])[i]
        body = block["content"][0]["text"]
        selection = edit.get("selection", "")
        require(not selection or body.count(selection) == 1, "ambiguous selection")
        start = body.index(selection) if selection else len(body)
        post["editable_anchor"] = dict(page_id=mapping[page]["page_id"], revision_number=2,
            kind=edit["scope"], segments=[dict(block_path=[i], block_id=block["id"],
            text_path=["content", 0, "text"], start_cp=start, end_cp=start+len(selection),
            expected_text=selection, expected_hash=hashlib.sha256(selection.encode()).hexdigest())])
    return post
