"""Run each strategy from a separate cold copy of a known GameBridge snapshot."""

import uuid
from pathlib import Path

from . import damage, dungeon, runner


def register(commands):
    p = commands.add_parser(
        "trials", help="Run YAML strategies on independent snapshot branches"
    )
    p.add_argument("snapshot")
    p.add_argument("plans", nargs="+", type=Path)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--out", type=Path)
    p.add_argument("--plan", action="store_true", help="Offline preflight only")


def run(args):
    runner.toolkit()
    from gamebridge.client import Bridge, alive, write

    from gamebridge import snapshots

    if not 1 <= args.repeat <= 50 or len(args.plans) * args.repeat > 100:
        raise ValueError("Use 1..100 total trials, up to 50 repeats")
    plans = [dungeon.load(p) for p in args.plans]
    info = snapshots.verify(args.snapshot)
    if any(
        p.get("seed", info["instance"]["seed"]) != info["instance"]["seed"]
        for p in plans
    ):
        raise ValueError("Snapshot seed differs from strategy")
    result = {
        "ok": True,
        "snapshot": args.snapshot,
        "strategies": [str(p) for p in args.plans],
        "runs": [],
        "summary": [],
    }
    if args.plan:
        return dict(
            result, planned=len(plans) * args.repeat, observed=bool(info["checkpoint"])
        )
    folder = args.out or dungeon.HOME / "out" / ("trials-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True, exist_ok=False)
    for i, plan in enumerate(plans):
        runs = []
        for _ in range(args.repeat):
            name = "trial-" + uuid.uuid4().hex[:12]
            snapshots.fork(args.snapshot, name)
            row = {"branch": name, "strategy": i, "ok": False}
            result["runs"].append(row)
            runs.append(row)
            try:
                row["baseline"] = snapshots.start(name)["baseline"]
                b = Bridge(name, timeout=90)
                row["experiment"] = dungeon.run(b, plan, folder)
                row["ok"] = row["experiment"]["ok"]
                attacks = damage.load(Path(row["experiment"]["folder"]))
                row["observedPlayerLoss"] = sum(
                    h["hpLost"]
                    for h in attacks
                    if h["target"] == "observer" and h["hpLost"] is not None
                )
                row["attacks"] = len(attacks)
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                row.update(ok=False, error=str(exc))
            finally:
                b = Bridge(name)
                if alive(b.meta["pid"]):
                    b.stop()
            result["ok"] &= row["ok"]
            write(folder / "trials.json", result)
        result["summary"].append(
            {
                "strategy": i,
                "passed": sum(r["ok"] for r in runs),
                "total": len(runs),
                "matchedBaselines": sum(
                    r.get("baseline", {}).get("state") == "matched" for r in runs
                ),
            }
        )
    result["folder"] = str(folder)
    write(folder / "trials.json", result)
    return result
