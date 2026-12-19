from decimal import Decimal
import pytest
from .dataset import write
from .ops.reconcile import verify_ledger
from .provider import Gate
from .test_collection import grant


def test_child_audit_keeps_separate_denominator_and_rejects_overlap(tmp_path,monkeypatch):
    from . import dataset, continuation
    from .ops import reconcile
    monkeypatch.setattr(dataset,"OUTPUT",tmp_path)
    monkeypatch.setattr(reconcile,"OUTPUT",tmp_path)
    parent,child=tmp_path/"aq06-mm01",tmp_path/"aq06-mm02"
    ledger=tmp_path/"ledgers"/child.name
    for path in (parent,child,ledger):
        path.mkdir(parents=True)
    missing=[f"{t['id']}-{r}" for t,r in dataset.inputs("dev")[1][3:]]
    write(parent/"closeout.json",dict(missing=missing))
    monkeypatch.setattr(continuation,"PARENT_CLOSEOUT",dataset.sha(parent/"closeout.json"))
    link=dict(parent=parent.name,campaign=child.name,attempts=missing,
              parent_closeout_sha256=dataset.sha(parent/"closeout.json"))
    write(child/"conditions.json",dict(authorization=child.name,split="dev",
          fingerprint=grant()["conditions_sha256"],continuation=link))
    write(ledger/"grant.json",dict(grant(),max_requests=262,max_usd="10.682036"))
    write(ledger/"continuation.json",link)
    result=reconcile.audit(child)
    assert result["missing"]==missing and result["expected"]==16 and result["attempts"]==0
    from .audit import export
    from .test_audit import arm
    from .records import write_attempt, digest_conditions
    base=arm(tmp_path,"baseline")
    conf=dataset.read(tmp_path/"baseline/conditions.json")
    write(parent/"conditions.json",dict(conf,variant="candidate",revision_verified=False))
    for task,repeat in dataset.inputs("dev")[1][:3]:
        write_attempt(parent/"attempts",dict(base,task_id=task["id"],attempt_id=task["id"]+"-1",
            campaign=parent.name,variant="candidate",conditions_sha256=digest_conditions(["same",task,repeat])))
    export(tmp_path/"baseline",child,tmp_path/"joined.json")
    rows=dataset.read(tmp_path/"joined.json")["rows"]
    assert len(rows)==18 and all(not row["eligible"] for row in rows)
    assert [row["right"]["campaign"] for row in rows[:3]]==[parent.name]*3
    assert rows[0]["right"]["throttle_wait_ms"] is None
    assert all(row["right"] is None for row in rows[3:])
    (child/"DR3-1").mkdir()
    with pytest.raises(ValueError,match="overlap"):
        reconcile.audit(child)


def test_continuation_excludes_all_attempted_rows_including_failures():
    from .dataset import inputs
    from .continuation import remaining_schedule
    schedule = inputs("dev")[1]
    keys = [f"{task['id']}-{repeat}" for task,repeat in schedule]
    remaining = remaining_schedule(schedule, keys[3:])
    assert remaining == schedule[3:]
    assert len(remaining) == 15 and sum(len(task["turns"]) for task,repeat in remaining) == 16
    for wrong in (keys[2:], keys[4:], keys[3:][::-1], keys[3:]+[keys[2]]):
        with pytest.raises(ValueError):
            remaining_schedule(schedule, wrong)


def test_continuation_budget_includes_unknown_reservations_and_other_aq_spend():
    from .continuation import check_limits
    limits = dict(grant(),max_requests=262,max_usd="10.682036")
    prior = dict(requests=51,reserved_usd="1.317964")
    check_limits(limits,prior,Decimal("6.908365"))
    for change in (dict(max_requests=263),dict(max_usd="10.682037")):
        with pytest.raises(ValueError):
            check_limits(limits|change,prior,Decimal("6.908365"))
    with pytest.raises(ValueError):
        check_limits(limits,prior,Decimal("19.317965"))


def test_continuation_rejects_changed_conditions():
    from .continuation import check_conditions
    from .dataset import read, REPO
    pin = read(REPO/"eval/aq06/candidate-fingerprint.json")
    previous = dict(provider="minimax",model="MiniMax-M2.7",variant="candidate",split="dev",
                    budget=[24000,4096,512],production_tree=pin["production_tree_fingerprint"],
                    index_sha256=pin["candidate_index_sha256"],fingerprint=pin["offline_plan_fingerprint"],
                    collector="original",git_sha="a"*40)
    current = dict(previous,collector="throttled",fingerprint="b"*64,git_sha="c"*40)
    check_conditions(previous,current,pin)
    for change in (dict(budget=[25000,4096,512]),dict(split="hold"),dict(model="different"),
                   dict(index_sha256="new"),dict(production_tree="new")):
        with pytest.raises(ValueError):
            check_conditions(previous,current|change,pin)


def test_interrupted_counter_remains_reserved_and_gap_detected(tmp_path):
    write(tmp_path/"grant.json",grant())
    gate=Gate(tmp_path,grant())
    gate.reserve()
    gate.reconcile(1200,110)
    gate.reserve(preflight=True)
    audit=verify_ledger(tmp_path)
    assert audit["unresolved"]==[2]
    assert Decimal(audit["reserved_usd"])==gate.price+gate.cost(1200,110)
    assert audit["generations"]==1 and audit["input"]==1200 and audit["output"]==110
    (tmp_path/"0001.reserve.json").rename(tmp_path/"0003.reserve.json")
    with pytest.raises(ValueError,match="sequence"):
        verify_ledger(tmp_path)


def test_preflight_cannot_masquerade_as_a_generated_response(tmp_path):
    write(tmp_path/"grant.json",grant())
    gate=Gate(tmp_path,grant())
    gate.reserve(preflight=True)
    gate.finish_preflight()
    write(tmp_path/"0001.receipt.json",dict(blocked=False,input=1,output=0))
    with pytest.raises(ValueError,match="wrong receipt type"):
        verify_ledger(tmp_path)
