"""One-shot continuation of the frozen AQ-06 development campaign."""
from decimal import Decimal

from .dataset import OUTPUT, REPO, directory, read, require, sha
from .records import digest_conditions

PARENT = "aq06-mm01"
CHILD = "aq06-mm02"
PARENT_CLOSEOUT = "e1b85929c9c824a0574a348c854f12fb2230c7d39c9102f09f396cc70f560dcb"
PARENT_QUERIES = 8
MAX_NETWORK = 313 - 51 - PARENT_QUERIES


def remaining_schedule(schedule, missing):
    keys = [f"{task['id']}-{repeat}" for task, repeat in schedule]
    require(keys[:3] == ["DR1-1", "DR2-1", "DR3-1"] and missing == keys[3:],
            "unexpected parent schedule")
    remaining = schedule[3:]
    require(len(remaining) == 15 and sum(len(task["turns"]) for task, _ in remaining) == 16,
            "unexpected continuation size")
    return remaining


def linked_schedule(child, config, schedule):
    link = config["continuation"]
    require(config["split"]=="dev" and child.name==link["campaign"]==CHILD
            and link["parent"]==PARENT, "wrong campaign link")
    path = directory(PARENT)/"closeout.json"
    require(sha(path)==link["parent_closeout_sha256"]==PARENT_CLOSEOUT
            and read(path)["missing"]==link["attempts"], "parent closeout changed")
    remaining = remaining_schedule(schedule,link["attempts"])
    for task, repeat in schedule[:3]:
        key = f"{task['id']}-{repeat}"
        require(not (child/key).exists() and not (child/"attempts"/(key+".json")).exists(),
                "continuation overlap")
    return remaining


def check_limits(grant, parent, prior_spend):
    amount = Decimal(str(grant["max_usd"]))
    require(parent["requests"] == 51 and parent["reserved_usd"] == "1.317964",
            "parent totals changed")
    require(grant["max_requests"] + parent["requests"] <= 313
            and amount + Decimal(parent["reserved_usd"]) <= 12
            and amount + prior_spend <= 30, "continuation cap exceeded")


def check_conditions(previous, current, pin):
    require(previous["fingerprint"] == pin["offline_plan_fingerprint"]
            and previous["production_tree"] == pin["production_tree_fingerprint"]
            and previous["index_sha256"] == pin["candidate_index_sha256"], "parent drift")
    require(current["model"] == "MiniMax-M2.7" and current["provider"] == "minimax"
            and current["variant"] == "candidate" and current["split"] == "dev", "wrong batch")
    # 采集器与提交号允许变化，核对所有实验条件（含 SDK、工具策略和原始日程）。
    excluded = {"authorization", "collector", "comparison", "fingerprint", "git_sha",
                "dirty", "model_revision", "revision_verified", "outbound_interval_seconds"}
    def stable(config):
        return digest_conditions({key:value for key,value in config.items() if key not in excluded})
    require(stable(previous) == stable(current), "changed experimental conditions")


def prepare(config, schedule):
    from .ops.reconcile import audit, verify_ledger
    parent = directory(PARENT)
    pin = read(REPO/"eval/aq06/candidate-fingerprint.json")
    check_conditions(read(parent/"conditions.json"), config, pin)
    require(all(sha(REPO/path) == expected for path,expected in pin["sha256"].items()),
            "frozen files changed")
    totals = audit(parent)
    closeout = read(parent/"closeout.json")
    require(sha(parent/"closeout.json")==PARENT_CLOSEOUT
            and all(closeout[key] == value for key,value in totals.items())
            and totals["failures"] == {"DR3-1":"provider"}, "parent closeout changed")
    remaining = remaining_schedule(schedule, totals["missing"])
    require(all(not (parent/key).exists() for key in totals["missing"]), "partial attempt present")
    ledgers = OUTPUT/"ledgers"
    require((OUTPUT/"authorizations"/(PARENT+"-check.json")).is_file() and
            1+len(list((ledgers/PARENT).glob("*.quota.json")))==PARENT_QUERIES,
            "parent quota history changed")
    require(not directory(CHILD).exists() and not (ledgers/CHILD).exists(), "continuation already used")
    historical = verify_ledger(ledgers/"v1-mm01")
    require(historical["requests"]==232 and historical["reserved_usd"]=="5.590401"
            and historical["unresolved"]==[51,102,232], "historical ledger changed")
    prior = sum(Decimal(verify_ledger(path)["reserved_usd"]) for path in ledgers.iterdir() if path.is_dir())
    check_limits(dict(max_requests=262, max_usd="10.682036"), totals, prior)
    config["continuation"] = dict(parent=PARENT, campaign=CHILD,
        parent_closeout_sha256=sha(parent/"closeout.json"), parent_requests=totals["requests"],
        parent_reserved_usd=totals["reserved_usd"], prior_aq_reserved_usd=str(prior),
        attempts=totals["missing"], expected_runs=16, max_requests=262, max_usd="10.682036",
        parent_quota_queries=PARENT_QUERIES, max_network_requests=MAX_NETWORK)
    config["fingerprint"] = digest_conditions([config["fingerprint"],config["continuation"]])
    return remaining
