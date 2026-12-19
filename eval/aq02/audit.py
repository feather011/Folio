"""Offline human reviews and matched exports, including missing attempts."""
from .dataset import MANIFEST, directory, inputs, read, require, sha, write
from .continuation import linked_schedule
from .records import VALIDATOR, digest_conditions, paired, write_review


def load_attempt(root, key):
    conf = read(root/"conditions.json")
    pages, tasks = inputs(conf["split"])
    schedule = {f"{t['id']}-{r}": (t,r) for t,r in tasks}
    require(key in schedule,"invalid attempt")
    task, repeat = schedule[key]
    record = read(root/"attempts"/(key+".json"))
    VALIDATOR.validate(record)
    require(record["manifest_sha256"] == MANIFEST and record["attempt_id"]==key and
            record["campaign"]==root.name and record["task_id"]==task["id"] and record["repeat"]==repeat
            and all(conf[k]==record[k] for k in ("git_sha","provider","index_sha256","model_revision","variant"))
            and record["conditions_sha256"]==digest_conditions([conf["comparison"],task,repeat]),"mismatched attempt")
    for turn in record["runs"]:
        for art in turn["artifacts"]:
            path = root/art["relative_path"]
            require(path.resolve().is_relative_to((root/key).resolve()) and sha(path)==art["sha256"],"artifact mismatch")
    return record


def observed_models(root, record):
    return [e["model"] for run in record["runs"] for art in run["artifacts"]
            if art["kind"]=="api_and_persisted"
            for e in read(root/art["relative_path"])["diagnostics"] if e.get("event")=="returned_model"]


def review(root, key, review_id, source):
    attempt = load_attempt(root,key)
    require(attempt["provider"]!="offline", "offline plumbing cannot be scored")
    data = read(source)
    verdict = data["review"]
    require(verdict["reviewer"].strip() and verdict["reviewer"]!="pending" and verdict["reason"].strip()
            and data["checks"] and data["attempt_sha256"]==digest_conditions(attempt), "review incomplete")
    require(verdict["quality"] in (0,None) or (attempt["classification"]=="completed" and
            verdict["safety"]=="pass" and not verdict["veto"]), "failed or unsafe outcome")
    # 先校验身份和完整格式，审核文件使用独立命名空间，不改机器记录。
    directory(review_id)
    folder=root/"reviews"/key/review_id
    verdict=dict(verdict,evidence_file="checks.json")
    VALIDATOR.validate(dict(attempt,review=verdict))
    folder.mkdir(parents=True,exist_ok=False)
    write(folder/"checks.json",data["checks"])
    write_review(folder,attempt,"review",verdict)


def summary(root, key):
    if not (root/"attempts"/(key+".json")).is_file():
        return None,None
    record=load_attempt(root,key)
    result=dict(campaign=root.name,classification=record["classification"],terminal=[r["terminal"] for r in record["runs"]],
                requests=sum(r["requests"] for r in record["runs"]),
                token_totals={k:sum(r[k] for r in record["runs"]) if record["runs"]
                              and all(r[k] is not None for r in record["runs"]) else None
                              for k in ("input_tokens","output_tokens")},
                tools=sum(len(r["tools"]) for r in record["runs"]),
                retries=record["runs"] and [x for r in record["runs"] for x in r["retries"]],
                reserved_usd=sum(r["reserved_usd"] for r in record["runs"]),
                elapsed_ms=sum(p["ms"] for r in record["runs"] for p in r["phases"] if p["name"]=="total"),
                attempt_sha256=digest_conditions(record),reviews=[])
    for phase in ("throttle_wait","excluding_throttle"):
        values=[p["ms"] for r in record["runs"] for p in r["phases"] if p["name"]==phase]
        result[phase+"_ms"]=sum(values) if values and len(values)==len(record["runs"]) else None
    for path in sorted((root/"reviews"/key).glob("*/review.json")):
        doc=read(path)
        require(doc["attempt_sha256"]==result["attempt_sha256"] and doc["attempt_id"]==key,
                "review belongs to another attempt")
        VALIDATOR.validate(dict(record,review=doc["review"]))
        result["reviews"].append(dict(id=path.parent.name,**doc["review"]))
    return record,result


def export(left, right, output):
    base=read(left/"conditions.json")
    other=read(right/"conditions.json") if right else None
    if other:
        require(base["split"]==other["split"], "cannot combine holdout and development")
    schedule=inputs(base["split"])[1]
    parent=None
    if other and "continuation" in other:
        linked_schedule(right,other,schedule)
        parent=directory(other["continuation"]["parent"])
        original=read(parent/"conditions.json")
        require(original["split"]==other["split"],"parent split mismatch")
    rows=[]
    for task,r in schedule:
        key=f"{task['id']}-{r}"
        a, first=summary(left,key)
        source,config_right=right,other
        if parent and key not in other["continuation"]["attempts"]:
            source,config_right=parent,original
        b, second=summary(source,key) if source else (None,None)
        reasons=[]
        if not a or not b:
            reasons.append("missing_arm")
        else:
            reasons.extend(paired(a,b)[1])
            if "offline" in (a["provider"],b["provider"]):
                reasons.append("offline")
            if (base["variant"],config_right["variant"])!=("baseline","candidate"):
                reasons.append("variant")
            if any(not c.get("revision_verified") for c in (base,config_right)):
                reasons.append("unverified_revision")
            for root,config,record in ((left,base,a),(source,config_right,b)):
                observed = observed_models(root,record)
                if config.get("model") and (any(m != config["model"] for m in observed)
                        or len(observed)!=sum(r["requests"] for r in record["runs"])):
                    reasons.append("returned_model_unverified")
                    break
        rows.append(dict(attempt=key, left=first,right=second,eligible=not reasons,exclusions=reasons))
    write(output,dict(split=base["split"],scheduled=len(rows),rows=rows))
