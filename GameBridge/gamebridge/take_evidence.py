"""Check raw recordings locally. Rebuild all derived files from verified evidence."""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

from ._shared import evidence
from .benchmark import summarize
from .client import read, write
from .take_frames import analyze_frame, camera_matches, checked, frozen, local, overlay
from .take_plan import (
    MODES,
    capture_ticks,
    checksum,
    digest,
    load,
    material_camera,
    require,
    scene_names,
    timeline,
)

BAD_DATA = (KeyError, ValueError, TypeError, IndexError, OSError, ArithmeticError)


def issue(exc, path):
    return getattr(
        exc,
        "issue",
        dict(
            code="invalid_record",
            path=path,
            actual=str(exc),
            expected="complete original recording",
            hint="Repeat this scene in a new output directory.",
        ),
    )


def stats(values):
    if not values:
        return {"status": "unmeasured", "samples": 0}
    return dict(
        status="measured",
        samples=len(values),
        medianMs=statistics.median(values),
        p95Ms=sorted(values)[math.ceil(0.95 * len(values)) - 1],
    )


def _profile(folder, meta):
    windows = meta.get("windows", [])
    require(
        [w["enabled"] for w in windows] == [False, True, True, False],
        "windows",
        len(windows),
        "off,on,on,off",
        "unmeasured",
    )
    groups = {False: [], True: []}
    fingerprint = None
    for i, w in enumerate(windows):
        raw = read(checked(folder, f"frames-{i}.json", w["sha256"]))
        lock = {
            k: raw.get(k)
            for k in (
                "width",
                "height",
                "fov",
                "fpsCap",
                "vsync",
                "gpu",
                "java",
                "variant",
                "requestedMs",
                "warmupMs",
                "settings",
            )
        }
        if fingerprint is None:
            fingerprint = lock
        require(lock == fingerprint, "profile/settings", lock, fingerprint, "configuration_drift")
        require(
            w["valid"]
            and summarize(raw)["valid"]
            and w["samples"] == len(raw["framesMs"])
            and w["capture"] == "disabled",
            f"windows/{i}",
            w.get("warnings"),
            "valid warmed sample",
            "unmeasured",
        )
        groups[w["enabled"]].extend(raw["framesMs"])
    off, on = stats(groups[False]), stats(groups[True])
    paired = [windows[i]["medianMs"] - windows[j]["medianMs"] for i, j in ((1, 0), (2, 3))]
    return dict(
        status="measured",
        windows=windows,
        settings=fingerprint,
        off=off,
        on=on,
        medianDeltaMs=on["medianMs"] - off["medianMs"],
        pairedDeltaMs=paired,
        consistentDirection=paired[0] * paired[1] > 0,
        recording="no screenshots during sampling",
    )


def _trace(folder, meta):
    tr = meta["trace"]
    path = checked(folder, "trace.jsonl", tr["sha256"])
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    require(
        rows and rows[0]["event"] == "begin" and tr["traceId"] == meta["traceId"],
        "trace",
        tr["traceId"],
        meta["traceId"],
        "mixed_capture",
    )
    for seq, r in enumerate(rows, 1):
        require(
            r["seq"] == seq and all(r[k] == meta[k] for k in ("traceId", "session", "dimension")),
            f"trace/{seq}",
            r.get("seq"),
            "contiguous records from this session",
            "mixed_capture",
        )
        require(
            r["event"] not in ("client.dropped", "client.capture_failed"),
            f"trace/{seq}",
            r["event"],
            "intact capture",
            "missing_layer",
        )
        data = r["data"]
        if "cast" in data or r["event"].startswith(("vfx.", "take.")):
            require(
                data.get("cast") == meta["cast"],
                f"trace/{seq}/cast",
                data.get("cast"),
                meta["cast"],
                "mixed_cast",
            )
        if r["event"].startswith("take."):
            require(
                r.get("uuid") == meta["actor"],
                f"trace/{seq}/actor",
                r.get("uuid"),
                meta["actor"],
                "mixed_cast",
            )
            t = data["skillTick"]
            require(
                type(t) is int and t == r["tick"] and r["gameTime"] == meta["startGameTime"] + t,
                f"trace/{seq}/skillTick",
                t,
                r["gameTime"] - meta["startGameTime"],
                "clock_drift",
            )
    for name, signature in tr["shots"].items():
        require(
            name.startswith("auto_") and name.endswith(".png") and Path(name).name == name,
            "shots",
            name,
            "single PNG",
        )
        checked(folder, "shots/" + name, signature)
    return rows


def _capture(folder, p, meta, entries):
    instance = {k: meta[k] for k in ("actor", "cast", "dimension", "startGameTime")}
    synthetic = p["driver"] == "vanilla"
    revision = meta.get("host", {}).get("captureRevision", p["revision"])
    if synthetic:
        clock = timeline(p)
        source = dict(
            format="mcstudio.combat/1",
            id=p["skill"],
            owner="gamebridge",
            instance=instance,
            seed=p["seed"],
            events={k: clock[k] for k in ("lock", "warning", "fire", "reset", "stop", "fade", "transition")},
            tracks=[dict(id="beam", lane="battle", start="fire", end="stop")],
        )
        revision = digest(dict(source=source, model=None))
        write(local(folder, "source.json"), source)
    frames = []
    for entry in entries:
        row = dict(tick=entry["tick"], observations=entry["observations"])
        if "player" in entry:
            row["view"] = evidence.capture_view(entry)
        frames.append(row)
    write(
        local(folder, "capture.json"),
        dict(
            format="mcstudio.capture/1",
            pathBase="capture",
            skill=p["skill"],
            revision=revision,
            instance=instance,
            synthetic=synthetic,
            frames=frames,
        ),
    )


def _inspect(folder, p, meta, publish):
    result = dict(
        scene=meta["scene"],
        cast=meta["cast"],
        actor=meta["actor"],
        traceId=meta["traceId"],
        errors=list(meta["errors"]),
        startGameTime=meta["startGameTime"],
        sceneTick=meta["startSceneTick"],
        status="insufficient",
    )
    rows = _trace(folder, meta)
    if meta["kind"] == "performance":
        result.update(
            profile=_profile(folder, meta), status="passed" if not result["errors"] else "unmeasured"
        )
        return result, []
    ticks = capture_ticks(p, meta["scene"])
    material = meta["kind"] == "material"
    if material:
        n = 15 if meta["scene"].startswith("control") else int(meta["scene"][1:])
        requested = material_camera(p, meta["subjectFeet"], n)
        require(
            meta["distance"] == n and math.dist(meta["eye"], requested["worldPos"]) < 0.001,
            "eye",
            meta["eye"],
            f"fixed camera at {n} blocks",
            "camera_drift",
        )
    require(meta["ticks"] == ticks, "ticks", meta["ticks"], ticks, "clock_drift")
    samples = [r["data"] for r in rows if r["event"] == "take.sample"]
    probe = meta["probe"]
    require(
        [r["skillTick"] for r in samples] == list(range(ticks[-1] + 1))
        and not probe.get("error")
        and probe["samples"] == len(samples)
        and probe["cast"] == meta["cast"]
        and probe["actor"] == meta["actor"],
        "samples",
        len(samples),
        ticks[-1] + 1,
        "missing_time_mapping",
    )
    for r in samples:
        require(
            r["observer"] == meta["observer"]
            and r["fixture"] == (p["driver"] == "vanilla")
            and r["mode"] == ("spectator" if material else "survival"),
            "target",
            r["mode"],
            "constant mode and player",
            "mixed_capture",
        )
        if material:
            require(
                math.dist(r["subjectFeet"], meta["subjectFeet"]) < 0.001,
                "subject",
                r["subjectFeet"],
                meta["subjectFeet"],
                "subject_moved",
            )
    observations = defaultdict(list)
    for r in rows:
        d = r["data"]
        t = d.get("skillTick", r["tick"])
        if type(t) is int and 0 <= t < len(samples) and r["event"] != "begin":
            observations[t].append(
                dict(seq=r["seq"], event=r["event"], arrivalTick=r["tick"], uuid=r.get("uuid"), data=d)
            )
    entries = [
        dict(
            tick=t,
            gameTime=meta["startGameTime"] + t,
            sceneTick=meta["startSceneTick"] + t,
            observations=observations[t],
        )
        for t in range(len(samples))
    ]
    frames = {f["tick"]: f for f in meta["frames"]}
    require(
        len(frames) == len(meta["frames"]) and frames.keys() <= set(ticks),
        "frames",
        len(frames),
        "unique requested frames",
        "clock_drift",
    )
    missing = []
    lock = None
    captures = []
    for t in ticks:
        frame = frames.get(t, dict(tick=t, missing=True))
        try:
            entry = analyze_frame(p, meta, frame, samples[t], folder)
            camera = frozen(entry["camera"])
            if lock is None:
                lock = camera
            if material:
                require(
                    camera_matches(lock, camera),
                    "camera",
                    t,
                    "same view, light, weather and render settings",
                    "camera_drift",
                )
            ray = next((o["data"] for o in observations[t] if o["event"] == "take.ray"), None)
            if publish:
                dest = local(folder, entry["overlay"])
                overlay(local(folder, entry["player"]), dest, entry, ray)
                entry["overlaySha256"] = checksum(dest)
            entries[t].update(entry)
            captures.append(entry["captureMs"])
        except BAD_DATA as exc:
            missing.append(t)
            result["errors"].append(dict(issue(exc, f"frames/{t}"), tick=t))
    result.update(
        requested=len(ticks),
        frames=len(captures),
        missing=missing,
        retried=[f["tick"] for f in frames.values() if f["attempts"]],
        capture=stats(captures),
        index=meta["scene"] + "/index.json",
    )
    if not material:
        from .take_combat import analyze, battle_observations

        try:
            result.update(analyze(p, meta, rows, samples, result["errors"]))
            battle_observations(entries, result, meta["scene"])
        except BAD_DATA as exc:
            # Preserve valid player frames even if the adapter did not supply a damage or VFX link.
            result["errors"].append(issue(exc, meta["scene"]))
    if not result["errors"]:
        result["status"] = "passed"
    if publish:
        if result["status"] == "passed":
            _capture(folder, p, meta, entries)
            result["captureFile"] = meta["scene"] + "/capture.json"
        write(local(folder, "index.json"), dict(format="gamebridge.frames/1", summary=result, frames=entries))
        files = ["index.json"]
        if "captureFile" in result:
            files.append("capture.json")
            if p["driver"] == "vanilla":
                files.append("source.json")
        result["artifacts"] = {name: checksum(local(folder, name)) for name in files}
    return result, entries


def _verify_outputs(folder, result, entries, prior):
    """Check the optional derived archive as well as the mandatory raw evidence."""
    signatures = prior.get("artifacts", {})
    if not signatures or result["status"] != "passed":
        return
    expected = {"index.json", "capture.json"}
    if prior.get("target", {}).get("fixture"):
        expected.add("source.json")
    require(
        expected <= signatures.keys() <= {"index.json", "capture.json", "source.json"},
        "artifacts",
        list(signatures),
        sorted(expected),
        "incomplete_archive",
    )
    for name, signature in signatures.items():
        checked(folder, name, signature)
    index = read(local(folder, "index.json"))
    require(
        index["summary"]["cast"] == result["cast"] and len(index["frames"]) == len(entries),
        "index",
        index["summary"]["cast"],
        result["cast"],
        "mixed_capture",
    )
    for entry, stored in zip(entries, index["frames"], strict=True):
        if "player" in entry:
            require(
                entry["sha256"] == stored["sha256"] and stored["tick"] == entry["tick"],
                "index",
                stored.get("tick"),
                entry["tick"],
                "mixed_capture",
            )
            checked(folder, entry["overlay"], stored["overlaySha256"])
    result.update(artifacts=signatures, captureFile=result["scene"] + "/capture.json")


def inspect_run(path, *, expect=None, publish=False):
    folder = Path(path).resolve(strict=True)
    run = read(local(folder, "run.json"))
    p = load(read(local(folder, "plan.json")))
    arena = p["camera"].get("arena")
    if arena:
        from .take_arena import verify_run

        verify_run(folder, run, arena)
    require(
        run["format"] == "gamebridge.record/1"
        and run["mode"] in MODES
        and run["variant"] in (("A", "B") if run["mode"] == "material" else ("A",)),
        "format",
        run.get("format"),
        "gamebridge.record/1",
    )
    require(
        run["planHash"] == digest(p) and (expect is None or expect in (run["planHash"], p["revision"])),
        "revision",
        p["revision"],
        expect or run["planHash"],
        "stale_revision",
        "Re-record after changing the plan or source.",
    )
    report = dict(
        format="gamebridge.evidence/1",
        run=folder.name,
        skill=p["skill"],
        revision=p["revision"],
        planHash=run["planHash"],
        mode=run["mode"],
        variant=run["variant"],
        synthetic=p["driver"] == "vanilla",
        scenes={},
        cleanup=run["cleanup"],
        environment=run["environment"],
        errors=list(run["errors"]),
    )
    tables = {}
    prior = {}
    if not publish and local(folder, "evidence.json").is_file():
        saved = read(local(folder, "evidence.json"))
        require(
            saved["planHash"] == run["planHash"],
            "evidence",
            saved["planHash"],
            run["planHash"],
            "stale_revision",
        )
        prior = saved["scenes"]
    names = scene_names(p, run["mode"], run["variant"])
    require(run["scenes"].keys() <= set(names), "scenes", list(run["scenes"]), names)
    seen = set()
    for name in names:
        try:
            scene = local(folder, name)
            require(name in run["scenes"], name, None, "completed scene", "missing_scene")
            m = read(checked(scene, "record.json", run["scenes"][name]))
            env = run["environment"]
            require(
                m["kind"] == run["mode"]
                and m["variant"] == run["variant"]
                and name == m["scene"]
                and m["cast"] not in seen
                and m["session"] == env["session"]
                and m["dimension"] == env["dimension"]
                and m["subjectFeet"] == (arena["placement"]["anchors"]["boss"] if arena else env["origin"])
                and (not arena or m["layout"] == run["layout"]),
                name,
                m.get("scene"),
                "unique scene from this run",
                "mixed_capture",
            )
            seen.add(m["cast"])
            if p["driver"] == "host":
                for k, val in dict(
                    skill=p["skill"],
                    revision=p["revision"],
                    seed=p["seed"],
                    cast=m["cast"],
                    actor=m["actor"],
                    startGameTime=m["startGameTime"],
                    variant=run["variant"],
                ).items():
                    require(m["host"].get(k) == val, "host/" + k, m["host"].get(k), val, "host_mismatch")
            if m["errors"]:
                report["scenes"][name] = dict(
                    scene=name,
                    status="unmeasured" if run["mode"] == "performance" else "insufficient",
                    errors=m["errors"],
                    cleanup=m.get("cleanup", []),
                )
                continue
            result, tables[name] = _inspect(scene, p, m, publish)
            if name in prior and run["mode"] != "performance":
                _verify_outputs(scene, result, tables[name], prior[name])
        except BAD_DATA as exc:
            tables.pop(name, None)
            result = dict(
                scene=name,
                status="unmeasured" if run["mode"] == "performance" else "insufficient",
                errors=[issue(exc, name)],
            )
        report["scenes"][name] = result
    if run["mode"] == "combat":
        trials = {
            int(k[5:]): s["hitTicks"]
            for k, s in report["scenes"].items()
            if k.startswith("side-") and s["status"] == "passed"
        }
        avoided = [t for t, h in trials.items() if not h]
        hit = [t for t, h in trials.items() if h]
        report["sidestep"] = dict(
            method="server_position_samples",
            stepSize=p["combat"].get("stepSize"),
            lastAvoided=max(avoided, default=None),
            firstHit=min(hit, default=None),
            samples=trials,
            bracketed=bool(hit and avoided and min(hit) == max(avoided) + 1),
        )
    report["ok"] = (
        bool(run.get("complete"))
        and not report["errors"]
        and all(s["status"] == "passed" for s in report["scenes"].values())
    )
    report["firstFailure"] = next(iter(report["errors"]), None) or next(
        ({**s["errors"][0], "scene": k} for k, s in report["scenes"].items() if s["errors"]), None
    )
    if not report["ok"] and not report["firstFailure"]:
        report["firstFailure"] = dict(
            code="incomplete_run", hint="Check the recording process and final cleanup receipt."
        )
    if publish:
        write(local(folder, "evidence.json"), report)
    return report, tables
