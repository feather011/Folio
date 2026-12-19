"""Read-only ledger verifier. Never imports a provider, connects to SQL or sends a request."""
from decimal import Decimal
import json
import sys

from ..audit import load_attempt
from ..continuation import linked_schedule
from ..dataset import OUTPUT, directory, inputs, read, require


def verify_ledger(ledger):
    grant = read(ledger/"grant.json")
    price_in, price_out = (Decimal(str(grant[k])) for k in ("input_per_million","output_per_million"))

    def cost(i,o):
        return (i*price_in + o*price_out)/1_000_000

    spent = Decimal(0)
    counts = calls = i_total = o_total = 0
    unresolved = []
    rows = sorted(ledger.glob("*.reserve.json"))
    require(len(rows)<=grant["max_requests"], "request limit exceeded")
    for n,file in enumerate(rows,1):
        row = read(file)
        require(row["request"]==n and file.name==f"{n:04}.reserve.json", "reservation sequence")
        pending = spent+cost(24000,4096)
        require(pending<=Decimal(str(grant["max_usd"])), "spending cap exceeded")
        require(pending==Decimal(row["reserved_usd"])<=Decimal(str(grant["max_usd"])), "reservation mismatch")
        spent = pending
        if row["preflight"]:
            counts+=1
            receipt = ledger/f"{n:04}.count.json"
            require(not (ledger/f"{n:04}.receipt.json").exists(),"wrong receipt type")
        else:
            calls+=1
            receipt = ledger/f"{n:04}.receipt.json"
            require(not (ledger/f"{n:04}.count.json").exists(),"wrong receipt type")
        if not receipt.exists():
            unresolved.append(n)
            continue
        obj = read(receipt)
        if not row["preflight"]:
            if obj["blocked"]:
                unresolved.append(n)
            else:
                require(type(obj["input"]) is int and 0 < obj["input"] <= 24000
                        and type(obj["output"]) is int and 0 <= obj["output"] <= 4096,
                        "invalid receipt")
                i_total+=obj["input"]
                o_total+=obj["output"]
                spent += cost(obj["input"],obj["output"])-cost(24000,4096)
        require(Decimal(obj["reserved_usd"])==spent,"receipt mismatch")
    return dict(requests=len(rows),counts=counts,generations=calls,input=i_total,output=o_total,
                unresolved=unresolved,reserved_usd=str(spent))


def audit(folder):
    cfg=read(folder/"conditions.json")
    ledger=OUTPUT/"ledgers"/cfg["authorization"]
    grant=read(ledger/"grant.json")
    require(grant["conditions_sha256"]==cfg["fingerprint"],"wrong campaign")
    totals=verify_ledger(ledger)
    runs=[]
    missing=[]
    sessions=set()
    expected=0
    failures={}
    n=0
    checks=0
    returned=0
    measured=[0,0]
    schedule=inputs(cfg["split"])[1]
    timings=[]
    if "continuation" in cfg:
        require(cfg["authorization"]==folder.name and
                read(ledger/"continuation.json")==cfg["continuation"],"continuation ledger mismatch")
        schedule=linked_schedule(folder,cfg,schedule)
    for task,repeat in schedule:
        expected+=len(task["turns"])
        key=f"{task['id']}-{repeat}"
        if not (folder/"attempts"/(key+".json")).exists():
            missing.append(key)
            continue
        record=load_attempt(folder,key)
        n+=1
        session=None
        if record["classification"]!="completed":
            failures[key]=record["classification"]
        else:
            require(len(record["runs"])==len(task["turns"]),"missing follow-up")
        for ordinal,run in enumerate(record["runs"],1):
            runs.append(run)
            evidence=read(folder/run["artifacts"][0]["relative_path"])
            require(run["turn"]==evidence["turn"]==ordinal,"turn sequence")
            if not session:
                session=evidence["session_id"]
                require(session and session not in sessions,"reused session")
                sessions.add(session)
            require(session==evidence["session_id"],"different follow-up session")
            checks+=evidence["count_requests"]
            if "outbound_interval_seconds" in cfg:
                timings.extend(evidence["provider_timings"])
            for event in evidence["diagnostics"]:
                if event["event"]=="returned_model":
                    require(event["model"]==cfg["model"],"model mismatch")
                    returned+=1
                if event["event"]=="model_request_completed":
                    for idx,key_name in enumerate(("provider_input_tokens","provider_output_tokens")):
                        measured[idx]+=event.get(key_name) or 0
            if "persisted" in evidence:
                committed=[t for t in evidence["persisted"]["session_turns"] if t["run_id"]==run["run_id"]]
                require(len(committed)==int(run["terminal"]=="run-completed"),"commit mismatch")
    require(checks==totals["counts"] and sum(r["requests"] for r in runs)==totals["generations"],
            "dispatch totals mismatch")
    require(measured==[totals["input"],totals["output"]],"token receipts mismatch")
    require(sum(Decimal(str(r["reserved_usd"])) for r in runs)==Decimal(totals["reserved_usd"]),
            "cost mismatch")
    if "outbound_interval_seconds" in cfg:
        require(timings==[read(path) for path in sorted(ledger.glob("*.timing.json"))],
                "outbound timing mismatch")
        totals["throttle_wait_ms"]=sum(t["wait_ms"] for t in timings)
        totals["outbound"]=sum(t["sent"] for t in timings)
        if "continuation" in cfg:
            require(totals["outbound"]<=min(grant["max_requests"],cfg["continuation"]["max_network_requests"]),
                    "network limit exceeded")
        totals["excluding_throttle_ms"]=sum(p["ms"] for run in runs for p in run["phases"]
                                           if p["name"]=="excluding_throttle")
        totals["provider_activity"]={}
        for kind in ("quota","count","generate"):
            sent=[t for t in timings if t["sent"] and t["kind"]==kind]
            totals["provider_activity"][kind]=dict(sent=len(sent),elapsed_ms=sum(t["elapsed_ms"] for t in sent))
    return dict(totals,attempts=n,missing=missing,expected=expected,submitted_turns=len(runs),
                sessions=len(sessions),failures=failures,matched_model_returns=returned,
                admitted=sum(bool(r["run_id"]) for r in runs),
                completed=sum(r["terminal"]=="run-completed" for r in runs))


if __name__ == "__main__":
    print(json.dumps(audit(directory(sys.argv[1])),indent=2))
