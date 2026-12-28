"""Run each strategy from a separate cold copy of a known GameBridge snapshot."""

import uuid
from pathlib import Path

from . import combat, comparison, damage, dungeon, runner


def register(commands):
    p = commands.add_parser("trials", help="Run YAML strategies on independent snapshot branches")
    p.add_argument("snapshot")
    p.add_argument("plans", nargs="+", type=Path)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--out", type=Path)
    p.add_argument("--plan", action="store_true", help="Offline preflight only")
    p.add_argument(
        "--styles", nargs="+", choices=combat.STYLES, help="Expand a single bot step into several play styles"
    )
    p.add_argument("--melee-slot", type=int, choices=range(1, 10))
    p.add_argument("--bow-slot", type=int, choices=range(1, 10))
    p.add_argument(
        "--seed-base", type=int, help="Use the same decision seed per repetition across all strategies"
    )


def run(args):
    runner.toolkit()
    from gamebridge import snapshots
    from gamebridge.client import Bridge, alive, write

    if not 1 <= args.repeat <= 50 or len(args.plans) * args.repeat * len(args.styles or [None]) > 100:
        raise ValueError("Use 1..100 total trials, up to 50 repeats")
    if args.seed_base is not None and not 0 <= args.seed_base <= 2147483648 - args.repeat:
        raise ValueError("All decision seeds must be in 0..2147483647")
    strategies = [
        (path, variant)
        for path in args.plans
        for variant in comparison.variants(dungeon.load(path), args.styles, args.melee_slot, args.bow_slot)
    ]
    plans = [comparison.seeded(p, args.seed_base) for _, p in strategies]
    info = snapshots.verify(args.snapshot)
    if any(combat.bots(p) for p in plans) and not any(
        name.startswith("battlestudio-bot-") for name in info["instance"]["mods"]
    ):
        raise ValueError(
            "Capture the snapshot with the BattleStudio bot JAR installed. Existing snapshot JARs are immutable."
        )
    if any(p.get("seed", info["instance"]["seed"]) != info["instance"]["seed"] for p in plans):
        raise ValueError("Snapshot seed differs from strategy")
    result = {
        "ok": True,
        "snapshot": args.snapshot,
        "strategies": [str(p) for p, _ in strategies],
        "bots": [[combat.configuration(bot) for bot in combat.bots(p)] for p in plans],
        "seedBase": args.seed_base,
        "runs": [],
        "summary": [],
    }
    if args.plan:
        return dict(result, planned=len(plans) * args.repeat, observed=bool(info["checkpoint"]))
    folder = args.out or dungeon.HOME / "out" / ("trials-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True, exist_ok=False)
    result["folder"] = str(folder)
    for i, base in enumerate(plans):
        runs = []
        for repetition in range(args.repeat):
            plan = comparison.seeded(base, None if args.seed_base is None else args.seed_base + repetition)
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
                    h["hpLost"] for h in attacks if h["target"] == "observer" and h["hpLost"] is not None
                )
                row["attacks"] = len(attacks)
                comparison.collect(row, attacks)
                if row.get("outcome") and not row["ok"]:
                    doc = dungeon.read(Path(row["experiment"]["folder"]) / "results.json")
                    failed = doc.get("failure", {}).get("step", -1)
                    row["failedAssertionAfterFight"] = (
                        not doc.get("cleanupError")
                        and failed >= 0
                        and doc["steps"][failed]["action"] == "assert"
                        and any(
                            s["action"] == "bot" and s["ok"] and s["index"] < failed for s in doc["steps"]
                        )
                    )
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                row.update(ok=False, error=str(exc))
            finally:
                b = Bridge(name)
                if alive(b.meta["pid"]):
                    b.stop()
            result["ok"] &= row["ok"]
            write(folder / "trials.json", result)
        agents = combat.bots(base)
        result["summary"].append(comparison.summarize(i, runs, agents[0] if len(agents) == 1 else None))
    result["findings"] = comparison.findings(result)
    result["report"] = str((folder / "index.html").resolve())
    comparison.render(result, folder)
    write(folder / "trials.json", result)
    return result
