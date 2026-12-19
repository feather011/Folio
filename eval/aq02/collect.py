"""AQ-02 CLI. Run from the repository root with the backend interpreter."""
import argparse
import json
import sys
from pathlib import Path

from .dataset import MANIFEST, directory, inputs, require, verify
from .seed import reopen, seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="action", required=True)
    cmds.add_parser("verify")
    cmd = cmds.add_parser("review")
    for key in ("campaign","attempt","review_id","source"):
        cmd.add_argument(key)
    cmd = cmds.add_parser("export")
    cmd.add_argument("campaign")
    cmd.add_argument("name")
    cmd.add_argument("--against")
    for action in ("offline","plan","run"):
        cmd = cmds.add_parser(action)
        cmd.add_argument("seed")
        cmd.add_argument("--variant", choices=("baseline","candidate"),default="baseline")
        cmd.add_argument("--split",choices=("dev","hold"),default="dev")
        if action!="plan":
            cmd.add_argument("campaign")
        if action in ("run", "plan"):
            cmd.add_argument("--continue-from",choices=["aq06-mm01"])
        if action=="run":
            cmd.add_argument("--grant",required=True)
    for action in ("seed", "check"):
        cmd = cmds.add_parser(action)
        cmd.add_argument("name")
        cmd.add_argument("--split", choices=("dev","hold"), default="dev")
    args = parser.parse_args()
    verify()
    if args.action in ("review","export"):
        from .audit import review, export
        base = directory(args.campaign)
        if args.action=="review":
            review(base,args.attempt,args.review_id,Path(args.source))
        else:
            export(base,directory(args.against) if args.against else None,
                   base/(directory(args.name).name+".json"))
        return
    if args.action == "verify":
        for split in ("dev", "hold"):
            pages, schedule = inputs(split)
            counts = len(pages), len(schedule), sum(len(t["turns"]) for t, _ in schedule)
            require(counts == ((8,18,19) if split == "dev" else (16,24,25)), "invalid schedule")
            print(split, "pages/attempts/runs", counts)
        print(MANIFEST)
        return
    if args.action in ("offline","plan","run"):
        from .execute import experiment, run
        if args.action=="plan":
            engine,state = reopen(directory(args.seed),args.split)
            engine.dispose()
            config, _ = experiment(state,args.variant,False,args.continue_from)
            print(json.dumps(config,ensure_ascii=False))
            return
        run(directory(args.seed),directory(args.campaign),args.split,args.variant,
            getattr(args,"grant",None),offline=args.action=="offline",
            continue_from=getattr(args,"continue_from",None))
        return
    path = directory(args.name)
    if args.action == "seed":
        state = seed(path, args.split)
    else:
        engine, state = reopen(path, args.split)
        engine.dispose()
    print(json.dumps(dict(split=args.split, pages=len(state["pages"]),
                          chunks=sum(p["chunk_count"] for p in state["pages"].values()),
                          index_sha256=state["index_sha256"])))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # 不输出异常中的 URL、HTTP 正文、SQL 参数或提供方凭证。
        print("AQ-02 stopped:", type(exc).__name__, file=sys.stderr)
        sys.exit(1)
