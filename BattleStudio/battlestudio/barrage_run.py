"""Seal offline battle runs with their inputs, actual captures and per-tick geometry."""

from __future__ import annotations

import json
import math
import re
import shutil
import time
import uuid
from pathlib import Path

from . import audit, runner, spec
from .ballistics import require, vector
from .barrage import Plan
from .barrage_adapter import schedule
from .barrage_evidence import compare, counterexamples, empty, index_capture
from .barrage_probe import summary as calibration_summary
from .barrage_view import boundary, camera_layers, dodge
from .replay import canonical, sha

FORMAT = "battlestudio.barrage/1"
TEMPLATE = Path(__file__).with_name("barrage.html")


def engine():
    sources = [
        Path(__file__).with_name(name + ".py")
        for name in (
            "ballistics",
            "barrage",
            "barrage_evidence",
            "barrage_adapter",
            "barrage_view",
            "barrage_run",
            "barrage_probe",
            "barrage_take",
            "damage",
            "overlay",
            "spec",
        )
    ]
    return sha(canonical({p.name: sha(p.read_text(encoding="utf8").encode()) for p in sources}))


def inputs(suite, *, only=None, fire=None, clock=None, captures=(), events=None, faults=False, geometry=None):
    return dict(
        format=FORMAT,
        suite=suite,
        only=only,
        fire=fire,
        clock=clock,
        captures=list(captures),
        events=list(events) if events is not None else None,
        geometry=geometry,
        counterexamples=faults,
        engine=engine(),
    )


def load_capture(path, assets):
    """Keep the clean player image and its overlay as separate, content-addressed evidence."""
    from .barrage_evidence import evidence

    doc = spec.load(path)
    base = evidence.capture_root(doc, path, Path.cwd())
    for frame in doc.get("frames", []):
        view = frame.get("view")
        if not view:
            continue
        paths, size = evidence.read_pair(base, view, spec.local)
        for k, (png, digest) in paths.items():
            name = "view-" + digest + ".png"
            assets[name] = png
            view[k] = name
        for k, n in zip(("width", "height"), size, strict=True):
            view["camera"].setdefault(k, n)
        _camera(view)
    doc["pathBase"] = "capture"
    return doc


def _camera(view):
    c = dict(view["camera"])
    if c.get("worldFov"):
        c["fov"] = c["worldFov"]
    if "eye" in c:
        eye = vector(c["eye"], "/view/camera/eye")
        target = vector(c["target"], "/view/camera/target")
        spec.require(target != eye, "Camera target must differ from the eye position")
        x, y, z = [b - a for a, b in zip(eye, target, strict=True)]
        c = dict(
            worldEye=list(eye),
            yaw=math.degrees(math.atan2(-x, z)),
            pitch=math.degrees(math.atan2(-y, math.hypot(x, z))),
            fov=c["fov"],
            width=c.get("width", 960),
            height=c.get("height", 540),
        )
    vector(c["worldEye"], "/view/camera/worldEye")
    spec.require(
        0 < c["fov"] < 180 and 0 < c["width"] <= 16384 and 0 < c["height"] <= 16384, "Invalid camera"
    )
    return c


def plot(trial, doc):
    captured = {}
    if doc is not None and doc["revision"] == trial.capture_revision:
        for row in doc["frames"]:
            if "view" in row:
                t = row["tick"] if "tick" in row else row["gameTime"] - trial.r["instance"]["startGameTime"]
                captured[t] = row["view"]
    frames = []
    for f in trial.finish():
        # Thin only the visualization. The full trajectory stays in frames.jsonl.
        t = f["tick"]
        view = captured.get(t)
        layers = camera_layers(trial, f, _camera(view) if view else None)
        for key in ("outer", "core", "decor", "danger"):
            if key in layers:
                layers[key] = [row[::4] for row in layers[key]]
        if "axis" in layers:
            layers["axis"] = layers["axis"][::4]
        frames.append(
            dict(
                t=t,
                scene=f["sceneTick"],
                world=f["gameTime"],
                view=view,
                layers=layers,
                warning=f["visual"]["warning"],
                active=f["laser"]["active"],
                fade=f["visual"]["fade"],
                reason=f["laser"]["eligibility"],
                feet=f["player"]["feet"],
                box=f["player"]["box"],
                wall=f["laser"]["firstBlock"],
                origin=trial.origin,
                endpoint=f["laser"]["endpoint"],
                locked=f["ray"]["locked"],
                events=f["events"],
            )
        )
    return frames


def render(root):
    report = spec.load(root / "results.json")
    entries = []
    for c in report["cases"]:
        name = spec.label(c["folder"])
        raw = spec.load(spec.local(root, name + "/evidence.json"))
        frames = spec.load(spec.local(root, name + "/view.json"))
        entries.append(dict(summary=c, frames=frames, measured=raw["evidence"], section=raw["boundary"]))
    payload = canonical(dict(report=report, entries=entries)).decode().replace("<", r"\u003c")
    page = TEMPLATE.read_text(encoding="utf8").replace("__BATTLE_DATA__", payload)
    dest = root / "index.html"
    spec.require(not dest.is_symlink(), "Report destination must be a regular file")
    dest.write_text(page, encoding="utf8")
    return str(dest)


def _case(root, trial, doc, events, folder, calibration, assets):
    path = root / folder
    path.mkdir()
    images = set()
    if doc and doc["revision"] == trial.capture_revision:
        for f in doc["frames"]:
            if "view" in f:
                images.update(f["view"][k] for k in ("player", "overlay"))
    for name in images:
        spec.require(re.fullmatch(r"view-[0-9a-f]{64}\.png", name) and name in assets, "Missing sealed image")
        shutil.copyfile(assets[name], path / name)
        spec.require(audit.digest(path / name) == name[5:-4], "View changed during import")
    start = time.perf_counter_ns()
    predicted = trial.summary()
    elapsed = (time.perf_counter_ns() - start) / 1e6
    with (path / "frames.jsonl").open("wb") as stream:
        for frame in trial.frames:
            stream.write(canonical(frame))
    evidence = compare(trial, doc, events) if doc is not None else empty()
    section = boundary(trial)
    planned = dodge(trial) if not trial.geometry else None
    laser = predicted["laser"]
    issues = section["intent"].get("issues", [])
    metrics = dict(
        contacts=laser["contacts"],
        attempts=laser["attemptCount"],
        hits=evidence["actualDamageCount"],
        hpLost=evidence["actualDamage"],
        shardContacts=predicted["shards"]["contacts"],
        firstVisible=evidence["firstVisible"],
        firstVisibleFrame=evidence.get("firstVisibleFrame"),
        firstWallTick=evidence["firstWallTick"],
        frameSamples=evidence.get("frameSamples", 0),
        meanFrameMs=evidence.get("meanFrameMs"),
        networkBytes=evidence.get("networkBytes"),
    )
    # Keep the native evidence envelope readable through battle_evidence.
    identity = trial.r["instance"]
    entries = [
        dict(
            actor=identity["actor"],
            cast=identity["cast"],
            clip=trial.r["skill"],
            cueId=k,
            caseTick=t + trial.r.get("sceneStart", 0),
            skillTick=t,
            gameTime=t + identity["startGameTime"],
            expectedAttempt=trial.frames[t]["laser"]["attempt"],
            observed=[x for x in evidence["healthChanges"] or [] if x["tick"] == t],
        )
        for k, t in trial.t.items()
    ]
    proof = dict(
        format=FORMAT,
        skill=trial.r["skill"],
        revision=trial.plan.revision,
        captureRevision=trial.capture_revision,
        instance=trial.r["instance"],
        case=trial.key,
        variant=trial.variant,
        events=trial.t,
        prediction=predicted,
        scope="barrage",
        observer="player",
        policy="explicit_cast_only",
        summary=dict(state=evidence["status"], **metrics),
        entries=entries,
        failures=evidence.get("differences", []),
        unverified=evidence["gaps"],
        boundary=section,
        dodge=dict(
            planned=planned, measured=calibration["movement"] if calibration and not trial.geometry else None
        ),
        evidence=evidence,
        plannedWarning=trial.t["fire"] - trial.t["focus"],
        simulationMs=elapsed,
    )
    runner.save(path / "evidence.json", proof)
    runner.save(path / "schedule.json", schedule(trial))
    (path / "view.json").write_bytes(canonical(plot(trial, doc)))
    return dict(
        id=trial.key,
        metrics=metrics,
        checks=predicted["checks"],
        verdict=evidence["status"],
        folder=folder,
        images=sorted(images),
        case=trial.key,
        variant=trial.variant,
        title=trial.case.get("title", trial.key),
        ok=predicted["ok"] and not issues and evidence["status"] in ("unobserved", "passed", "synthetic"),
        offlineOK=predicted["ok"] and not issues,
        visualIssues=issues,
        status=evidence["status"],
        pool=predicted["pool"],
        contacts=laser["contacts"],
        attempts=laser["attemptTicks"],
        shardContacts=predicted["shards"]["contacts"],
        shardAttempts=len(predicted["shards"]["attempts"]),
        actualDamageCount=evidence["actualDamageCount"],
        actualDamage=evidence["actualDamage"],
        firstDifference=evidence["firstDifference"],
        gaps=evidence["gaps"],
        trajectoryRevision=audit.digest(path / "frames.jsonl"),
        evidenceRevision=sha(canonical(evidence)),
    )


def regress(bundle, output, assets=None):
    plan = Plan(bundle["suite"], fire=bundle["fire"], clock=bundle["clock"])
    if bundle.get("take"):
        plan.capture_revision = bundle["take"]["revision"]
    calibration = calibration_summary(plan, bundle.get("geometry"))
    only = bundle["only"]
    selected = [k for k in plan.runs if not only or k[0] in only]
    require(selected and (not only or set(only) == {x for x, y in selected}), "/only", only, "known cases")
    docs = {}
    for doc in bundle["captures"]:
        key, _ = index_capture(plan, doc)
        require(key in selected and key not in docs, "/capture", key, "one capture per selected trial")
        docs[key] = doc
    require(bundle["events"] is None or docs, "/events", None, "provide --capture to attribute damage")
    tests = counterexamples(plan) if bundle["counterexamples"] else {}
    run = "barrage-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    root = Path(output).resolve() / run
    root.mkdir(parents=True, exist_ok=False)
    (root / "replay").mkdir()
    (root / "replay" / "manifest.json").write_bytes(canonical(bundle))
    runner.save(
        root / "environment.json",
        dict(
            format=FORMAT,
            mode="offline",
            engine=engine(),
            inputRevision=plan.revision,
            captureRevision=plan.capture_revision,
        ),
    )
    cases = []
    for i, k in enumerate(selected):
        folder = k[0] if k[1] == "base" else k[0] + "-" + k[1]
        if len(folder) > 48 or (root / folder).exists():
            folder = f"run-{i + 1}-{sha(canonical(k))[:8]}"
        cases.append(
            _case(root, plan.trial(*k), docs.get(k), bundle["events"], folder, calibration, assets or {})
        )
    ok = all(c["ok"] for c in cases) and all(t["ok"] for t in tests.values())
    if calibration is not None:
        ok &= calibration["ok"]
    verified = sum(c["status"] == "passed" and c["offlineOK"] for c in cases)
    verdict = "verified" if verified == len(cases) else "offline"
    if not ok:
        verdict = "failed"
        if all(c["offlineOK"] and c["status"] != "failed" for c in cases) and any(
            c["status"] in ("insufficient", "stale") for c in cases
        ):
            verdict = "insufficient"
    report = dict(
        format=FORMAT,
        id=plan.suite["id"],
        run=run,
        ok=ok,
        cases=cases,
        calibration=calibration,
        take=bundle.get("take"),
        events=plan.times,
        revision=plan.revision,
        captureRevision=plan.capture_revision,
        replayRevision=sha(canonical(bundle)),
        verdict=verdict,
        verified=verified,
        allVerified=ok and verified == len(cases),
        counterexamples=tests,
    )
    runner.save(root / "results.json", report)
    audit.seal(root)
    return dict(
        **report, passed=sum(c["ok"] for c in cases), total=len(cases), folder=str(root), report=render(root)
    )


def is_run(root):
    manifest = root / "environment.json"
    return manifest.is_file() and spec.load(manifest).get("format") == FORMAT


def verify(root, current=None, other=None):
    root = root.resolve()
    proof, manifest, check = audit.verify_manifest(root)
    if proof["errors"]:
        return proof
    bundle = spec.load(spec.local(root, "replay/manifest.json"))
    report = spec.load(spec.local(root, "results.json"))
    check("format", FORMAT, bundle["format"])
    check("engine", bundle["engine"], engine())
    check("replayRevision", proof["replayRevision"], sha(canonical(bundle)))
    check("results.json.replayRevision", proof["replayRevision"], report["replayRevision"])
    if current:
        check("suite", sha(canonical(bundle["suite"])), sha(canonical(spec.load(current))))
    records = {}
    needed = {"results.json", "environment.json", "replay/manifest.json"}
    for c in report["cases"]:
        folder = spec.label(c["folder"])
        for name in c.get("images", []):
            spec.require(re.fullmatch(r"view-[0-9a-f]{64}\.png", name), "Invalid sealed view name")
            key = folder + "/" + name
            needed.add(key)
            check(key, name[5:-4], manifest["files"].get(key))
        needed.update(
            folder + "/" + name for name in ("frames.jsonl", "view.json", "schedule.json", "evidence.json")
        )
        check(folder, c["trajectoryRevision"], manifest["files"].get(folder + "/frames.jsonl"))
        records[folder] = c
    check("files", sorted(needed), sorted(manifest["files"]))
    proof.update(semanticRevision=sha(canonical(records)), ok=not proof["errors"])
    if other:
        right = verify(other)
        proof["comparison"] = right
        if not right["ok"]:
            proof["errors"].extend(right["errors"])
        elif right["semanticRevision"] != proof["semanticRevision"]:
            right_cases = {c["folder"]: c for c in spec.load(other / "results.json")["cases"]}
            proof["errors"].append(audit.first_change(records, right_cases, "cases"))
        proof["ok"] = not proof["errors"]
    return proof


def reopen(args):
    proof = verify(args.folder, getattr(args, "current", None), getattr(args, "compare", None))
    if not proof["ok"] or args.command in ("audit", "replay-check"):
        return proof
    if args.command == "report":
        return dict(ok=True, report=render(args.folder))
    return replay_run(args.folder, args.out)


def replay_run(folder, output):
    proof = verify(folder)
    if not proof["ok"]:
        return proof
    bundle = spec.load(folder / "replay/manifest.json")
    assets = {
        name: spec.local(folder, c["folder"] + "/" + name)
        for c in spec.load(folder / "results.json")["cases"]
        for name in c.get("images", [])
    }
    result = regress(bundle, output, assets)
    result["comparison"] = verify(folder, other=Path(result["folder"]))
    result["ok"] &= result["comparison"]["ok"]
    return result


def read_events(path):
    if not path:
        return None
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line, object_pairs_hook=spec.unique) for line in stream if line.strip()]
