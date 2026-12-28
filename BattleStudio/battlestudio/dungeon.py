"""Run a dimension experiment using GameBridge's native plan, without implicit arena resets."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections import Counter
from pathlib import Path

from . import combat, runner
from .spec import require

HOME = Path(os.environ.get("BATTLESTUDIO_HOME", Path(__file__).resolve().parents[1])).resolve()


def read(path):
    return json.loads(path.read_bytes())


def load(path):
    from ._protocol.plans import load_document

    return combat.validate_plan(load_document(path))


def check(plan, expand=False):
    agents = combat.bots(plan)
    return {
        "ok": True,
        "format": "gamebridge.experiment/1",
        "dimension": plan["dimension"],
        "steps": len(plan["steps"]),
        "assertions": sum(len(row.get("assert", {})) for row in plan["steps"]),
        "rebuildsTerrain": any("arena" in row for row in plan["steps"]),
        **(
            {"bots": [combat.configuration(bot) for bot in agents], "requires": ["battlestudio"]}
            if agents
            else {}
        ),
        **({"plan": plan} if expand else {}),
    }


def run(bridge, plan, output=None):
    base = Path(output or HOME / "out")
    folder = base / ("dungeon-" + uuid.uuid4().hex[:12])
    if combat.bots(plan):
        result = combat.execute(bridge, plan, folder)
        doc = read(folder / "results.json")
        result["fights"] = [
            dict(s["result"], trace=s.get("trace"))
            for s in doc["steps"]
            if s["action"] == "bot" and "result" in s
        ]
    else:
        result = bridge.experiment(plan, folder)
    try:
        result.update(report=report(folder)["report"])
    except (ValueError, OSError, KeyError, TypeError) as err:
        result.update(ok=False, evidenceError=str(err))
    return result


def demo(args, plan):
    runner.toolkit()
    from gamebridge import launcher

    if not args.no_build:
        launcher.build(offline=not args.online)
    mods = list(args.mod)
    if combat.bots(plan):
        mods.append(launcher.jar(combat.RUNTIME) if args.no_build else combat.build(args.online))
    size = tuple(map(int, args.size.split("x")))
    require(len(size) == 2, "Use WIDTHxHEIGHT")
    name = args.name or "dungeon-" + uuid.uuid4().hex[:10]
    launcher.create(
        name,
        mods=mods,
        seed=int(plan.get("seed", args.seed)),
        size=size,
        visible=args.visible,
        audio=plan.get("audio", "muted"),
        wait=False,
    )
    try:
        client = launcher.Bridge(name, timeout=90)
        client.wait_ready(320)
        return run(client, plan, args.out)
    finally:
        guest = launcher.Bridge(name)
        if launcher.alive(guest.meta["pid"]):
            guest.stop()


def evidence(folder, *, timeline=False):
    folder = folder.resolve()
    hashes = read(folder / "hashes.json")
    require(
        isinstance(hashes, dict) and {"results.json", "plan.json"} <= hashes.keys(),
        "Missing evidence manifest",
    )
    for name, digest in hashes.items():
        require(
            re.fullmatch(
                r"(?:plan|progress|results)\.json|[a-zA-Z0-9_-]{1,48}\.png|events-[1-9][0-9]*\.jsonl",
                name,
            ),
            "Invalid evidence path",
        )
        file = folder / name
        require(
            file.is_file() and file.resolve().parent == folder and not file.is_symlink(),
            f"Missing or linked evidence {name}",
        )
        with file.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                f"Evidence changed: {name}",
            )
    plan = load(folder / "plan.json")
    doc = read(folder / "results.json")
    require(doc.get("format") == "gamebridge.result/1", "Expected GameBridge result")
    trace_files = doc["traces"]
    require(
        trace_files == [f"events-{i + 1}.jsonl" for i in range(len(trace_files))],
        "Trace numbering changed",
    )
    required = {"results.json", "plan.json", *trace_files}
    for img in doc["images"]:
        name = img["file"]
        require(
            name == img["name"] + ".png" and name in hashes and name not in required,
            "Unsealed or repeated screenshot",
        )
        required.add(name)
    require(required == set(hashes) - {"progress.json"}, "Incomplete evidence")
    if doc["ok"]:
        require(
            len(doc["steps"]) == len(plan["steps"]) and all(row["ok"] for row in doc["steps"]),
            "Inconsistent run status",
        )
        require(
            all(t["ok"] for t in doc["checks"]) and len(doc["checks"]) == check(plan)["assertions"],
            "Missing or failed assertion",
        )
        require(len(doc["sessions"]) == len(trace_files) > 0, "Unfinished capture session")
    for n, row in enumerate(doc["steps"]):
        require(
            row["index"] == n and n < len(plan["steps"]) and row["action"] in plan["steps"][n],
            "Unexpected step",
        )
    counts = Counter()
    keyframes = []
    for ix, name in enumerate(trace_files):
        trace_id = None
        n = 0
        with (folder / name).open(encoding="utf8") as stream:
            for n, line in enumerate(stream, 1):
                row = json.loads(line)
                if n == 1:
                    trace_id = row["traceId"]
                    require(row["event"] == "begin", "Missing trace header")
                require(
                    row["seq"] == n
                    and row["session"] == doc["sessions"][ix]["session"]
                    and row["traceId"] == trace_id,
                    "Discontinuous trace",
                )
                event = row["event"]
                counts[event] += 1
                if (
                    timeline
                    and len(keyframes) < 2500
                    and event
                    not in {
                        "client.particle",
                        "client.sound",
                        "client.sound.active",
                        "observer.state",
                        "join",
                        "leave",
                        "sample",
                        "sound",
                    }
                ):
                    keyframes.append(
                        {
                            "trace": ix + 1,
                            "seq": n,
                            "tick": row["tick"],
                            "dimension": row["dimension"],
                            "event": event,
                            "actor": row["actor"],
                            "detail": json.dumps(row["data"], ensure_ascii=False, separators=(",", ":"))[
                                :1100
                            ],
                        }
                    )
        require(n > 0, "Empty trace")
    return plan, doc, counts, keyframes


def audit(folder, compare=None):
    plan, doc, counts, _ = evidence(folder)
    result = {
        "ok": True,
        "intact": True,
        "passed": doc["ok"],
        "checks": len(doc["checks"]),
        "events": sum(counts.values()),
        "images": len(doc["images"]),
    }
    if compare:
        other, second, other_counts, _ = evidence(compare)

        def statuses(data):
            return [(c["step"], c["field"], c["op"], c["ok"]) for c in data["checks"]]

        def environment(data):
            return [
                {k: s.get(k) for k in ("seed", "mods", "minecraft", "loader", "audio")}
                for s in data["sessions"]
            ]

        equivalent = (
            plan == other and environment(doc) == environment(second) and statuses(doc) == statuses(second)
        )
        result.update(
            ok=equivalent and doc["ok"] and second["ok"],
            samePlan=plan == other,
            sameEnvironment=environment(doc) == environment(second),
            sameVerdicts=statuses(doc) == statuses(second),
            eventDeltas={
                k: other_counts[k] - counts[k]
                for k in sorted(set(counts) | set(other_counts))
                if counts[k] != other_counts[k]
            },
        )
    return result


def replay_check(folder, current=None, client=None):
    plan, doc, _, _ = evidence(folder)
    require(doc["sessions"], "Missing original environment")
    mismatches = []
    if current and load(current) != plan:
        mismatches.append("plan")
    if client:
        from gamebridge.experiment import signature

        expected = doc["sessions"][0]
        status = client.call("status")
        actual = {
            **signature(client),
            **{k: status[k] for k in ("minecraft", "loader", "audio")},
        }
        # An explicit absolute landing point in the first step establishes its own origin.
        first = plan["steps"][0].get("teleport")
        relocates = first and (not isinstance(first, dict) or first.get("anchor", True))
        for k, v in actual.items():
            if k in {"origin", "dimension"} and relocates:
                continue
            if v != expected[k]:
                mismatches.append(k)
    return {
        "ok": not mismatches,
        "mismatches": mismatches,
        "live": bool(client),
        "worldStateRestored": False,
        "rebuildsTerrain": check(plan)["rebuildsTerrain"],
    }, plan


def report(folder):
    plan, doc, counts, timeline = evidence(folder, timeline=True)
    rows = []
    for step in doc["steps"]:
        idx = step["index"]
        rows.append(
            {
                "index": idx,
                "action": step["action"],
                "ok": step["ok"],
                "dimension": step.get("dimension"),
                "gameTime": step.get("gameTime"),
                "trace": step.get("trace"),
                "args": plan["steps"][idx][step["action"]],
                "summary": json.dumps(step.get("result"), ensure_ascii=False, indent=2)[:1400],
            }
        )
    from .damage import analyze

    attacks = []
    for ix, trace in enumerate(doc["traces"], 1):
        with (folder / trace).open(encoding="utf8") as stream:
            attacks.extend(analyze((json.loads(line) for line in stream), ix))
    payload = {
        "attacks": attacks,
        "name": doc["name"],
        "dimension": plan["dimension"],
        "description": plan.get("description", ""),
        "ok": doc["ok"],
        "failure": doc.get("failure", {}).get("error") or doc.get("cleanupError"),
        "images": doc["images"],
        "sessions": doc["sessions"],
        "checks": doc["checks"],
        "steps": rows,
        "fights": [s["result"] for s in doc["steps"] if s["action"] == "bot" and "result" in s],
        "counts": counts,
        "timeline": timeline,
        "traces": doc["traces"],
    }
    html = Path(__file__).with_name("dungeon.html").read_text("utf8")
    dest = folder / "index.html"
    require(not dest.is_symlink(), "Refusing linked report")
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    dest.write_text(html.replace("/*PAYLOAD*/null", text), encoding="utf8")
    return {"ok": True, "passed": doc["ok"], "report": str(dest.resolve())}
