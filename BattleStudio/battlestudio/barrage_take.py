"""Read a published GameBridge take. Never run the game or alter the source archive."""

from __future__ import annotations

import math
from copy import deepcopy

from . import audit, runner, spec
from .ballistics import require
from .barrage import Plan
from .barrage_run import inputs, load_capture, read_events, regress


def _route(changes):
    """GameBridge scripts reposition the player instantaneously at tick boundaries."""
    route = {0: 0}
    previous = 0
    for change in changes:
        t = change["at"]
        if t:
            route[t - 1] = previous
        previous = route[t] = change["pos"][0]
    return [dict(at=t, offset=x) for t, x in sorted(route.items())]


def bind(suite, plan, meta, scenario, clock):
    """Use the authored setup and stimulus schedule, never the observed ray or hit results."""
    suite = deepcopy(suite)
    name, _, variant = meta["scene"].partition("-")
    case = next((c for c in suite["cases"] if c["id"] == name), None)
    require(case is not None, "/scene", name, "case in suite")
    suite["cases"] = [case]
    r = suite["barrage"]
    t = Plan(suite).times
    expected = dict(
        lock=t["lock"],
        warning=t["focus"],
        fire=t["fire"],
        reset=t["reset"],
        stop=t["end"],
        fade=t["fadeEnd"],
        transition=t["transition"],
    )
    for k, v in expected.items():
        require(clock[k] == v, "/timeline/" + k, clock[k], v)
    require(case["ticks"] == clock["last"] + 1, "/timeline/last", clock["last"], case["ticks"] - 1)
    x, y, z = base = meta["subjectFeet"]
    r["sceneStart"] = meta["startSceneTick"]
    r["instance"] = {k: meta[k] for k in ("actor", "cast", "dimension", "startGameTime")}
    r["skill"] = plan["skill"]
    r["seed"] = plan["seed"]
    r["boss"].update(feet=base, yaw=0)
    r["player"]["feet"] = [x, y, z + plan["combat"]["distance"]]
    r.pop("dodge", None)
    if plan["driver"] == "vanilla":
        # The GameBridge instrument uses a horizontal 20-block ray from a sheep, no fan.
        r.update(range=20, laserInflation=0.84)
        r["boss"].update(forward=0, up=1, aimHeight=1)
        r["emission"]["rows"] = []
        case["expect"] = [rule for rule in case["expect"] if rule["path"].startswith("laser.")]
    else:
        rows = [t[row["at"]] for row in r["emission"]["rows"]]
        require(rows == clock["volleys"], "/timeline/volleys", clock["volleys"], rows)
    for k in ("walls", "moves", "variants"):
        case.pop(k, None)
    moves = _route(scenario.get("moves", []))
    if variant:
        case["variants"] = {variant: moves}
    else:
        case["moves"] = moves
    if "wall" in scenario:
        low = [min(cell[i] for cell in scenario["wall"]) + math.floor(base[i]) for i in range(3)]
        high = [max(cell[i] for cell in scenario["wall"]) + math.floor(base[i]) + 1 for i in range(3)]
        case["walls"] = [dict(id="stone", box=low + high, start=scenario["wallAt"])]
    return suite


def run(args):
    runner.toolkit()
    from gamebridge.take_evidence import inspect_run
    from gamebridge.take_plan import digest, scenarios, timeline

    root = args.recording.resolve()
    report, tables = inspect_run(root, publish=False)
    name = args.scene
    state = report["scenes"].get(name, {})
    require(
        report["mode"] == "combat" and name in tables and state.get("status") == "passed",
        "/take/" + name,
        state.get("errors"),
        "intact published combat scene",
    )
    path = root / name
    plan = spec.load(spec.local(root, "plan.json"))
    meta = spec.load(spec.local(root, name + "/record.json"))
    suite = bind(spec.load(args.suite), plan, meta, scenarios(plan)[name], timeline(plan))
    assets = {}
    doc = load_capture(spec.local(root, name + "/capture.json"), assets)
    synthetic = plan["driver"] == "vanilla"
    require(doc["synthetic"] is synthetic, "/capture/synthetic", doc["synthetic"], synthetic)
    revision = meta.get("host", {}).get("captureRevision", plan["revision"])
    if synthetic:
        source = spec.load(spec.local(root, name + "/source.json"))
        require(
            source["instance"] == suite["barrage"]["instance"],
            "/source/instance",
            None,
            "recorded actor and cast",
        )
        revision = digest(dict(source=source, model=None))
    require(doc["revision"] == revision, "/capture/revision", doc["revision"], revision)
    require(
        len(doc["frames"]) == len(tables[name]), "/capture/frames", len(doc["frames"]), "full recorded cast"
    )
    for frame, reference in zip(doc["frames"], tables[name], strict=True):
        t = reference["tick"]
        require(
            frame.get("tick") == t and frame["observations"] == reference["observations"],
            f"/frames/{t}",
            None,
            "observations matching the verified trace",
        )
        if "player" in reference:
            view = frame.get("view", {})
            for k in ("player", "overlay"):
                image = spec.local(path, reference[k])
                require(
                    view.get(k) == "view-" + audit.digest(image) + ".png",
                    f"/frames/{t}/view/{k}",
                    None,
                    "verified PNG pair",
                )
            require(
                view.get("camera") == reference["camera"], f"/frames/{t}/view/camera", None, "verified camera"
            )
        else:
            require("view" not in frame, f"/frames/{t}/view", None, "no unverified view")
    events = read_events(spec.local(root, name + "/trace.jsonl"))
    bundle = inputs(suite, captures=[doc], events=events)
    bundle["take"] = dict(
        revision=revision,
        scene=name,
        driver=plan["driver"],
        planHash=report["planHash"],
        synthetic=synthetic,
        sourceRevision=plan["revision"],
        sidestep=report.get("sidestep"),
        sourceTrace=meta["trace"]["sha256"],
    )
    return regress(bundle, args.out or args.suite.resolve().parents[1] / "out", assets)
