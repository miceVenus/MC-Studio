"""Reproduce the existing BattleStudio fixture in scratch space, then optionally exercise a fresh lab."""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

from blockstudio import compile_scene, import_template
from blockstudio.common import dumps, load, require, save
from blockstudio.markers import digest
from blockstudio.state import add
from blockstudio.web_io import check, dependency, publish, read_doc, sha256, verify_dependencies


def _suite(battle):
    # Preserve the existing actions, names and assertions. Move players and camera with the second placement.
    original = read_doc(battle / "scenarios/crystal_crab.json", "battlestudio/1")
    case = next(c for c in original["cases"] if c["id"] == "CRAB-15")
    moved = copy.deepcopy(case)
    moved["id"] = "CRAB-15-moved"
    delta = (6, 0, -4)
    for action in moved["setup"]:
        if action["op"] in ("paste", "player"):
            action["pos"] = list(add(action["pos"], delta))
    for k in ("pos", "look"):
        moved["camera"][k] = list(add(moved["camera"][k], delta))
    return {
        "format": original["format"],
        "id": "blockstudio_relocation",
        "title": "I-03a · 祭坛重定位",
        "camera": original["camera"],
        "cases": [case, moved],
    }


def baseline(battle, output):
    """Re-run the trusted local example outside its project. Pin exact producer bytes and project revision."""
    battle = Path(battle).resolve()
    recipe = battle / "examples/altar.py"
    with publish(output) as dest, tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        saved = save(cwd / "examples/altar.py", recipe.read_bytes())
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONUTF8": "1"}
        subprocess.run([sys.executable, "-B", str(saved)], env=env, cwd=cwd, check=True, timeout=60)
        fresh = cwd / "out/fixture"
        manifest = read_doc(fresh / "manifest.json", "blockstudio.build/1")
        check("manifest.json", "id", "lab:altar", manifest["id"])
        revision = manifest["project_revision"]
        files = {
            "altar.nbt": "resources/data/lab/structure/altar.nbt",
            "altar.markers.json": "resources/data/lab/blockstudio/markers/altar.json",
        }
        for filename, rel in files.items():
            source = battle / "scenarios" / filename
            check(
                "manifest.json",
                "files." + rel,
                manifest["files"][rel],
                sha256(source),
                "Use the matching BattleStudio example, template and marker files from one revision.",
            )
            check(filename, "sha256", sha256(source), sha256(cwd / "scenarios" / filename))
            save(dest / filename, source.read_bytes())
            save(dest / rel, source.read_bytes())
        save(dest / "manifest.json", (fresh / "manifest.json").read_bytes())
        markers = read_doc(dest / "altar.markers.json", "blockstudio.markers/1")
        check("altar.markers.json", "sha256", markers["sha256"], digest(markers["markers"]))
        check("altar.markers.json", "id", manifest["id"], markers["id"])
        check("altar.markers.json", "origin", manifest["origin"], markers["origin"])
        check("altar.markers.json", "markers", manifest["points"], markers["markers"])
        scene = compile_scene(import_template((dest / "altar.nbt").read_bytes(), manifest["id"]))
        check("altar.nbt", "size", list(scene.size), markers["size"])
        suite = _suite(battle)
        save(dest / "battle.json", suite)
        placements = []
        for case in suite["cases"]:
            origin = next(a["pos"] for a in case["setup"] if a["op"] == "paste")
            pos = {key: list(add(origin, m["at"])) for key, m in markers["markers"].items()}
            placements.append(
                {
                    "case": case["id"],
                    "space": "arena",
                    "origin": origin,
                    "markers": pos,
                    "worldFeet": list(add(pos["guardian"], (0.5, 208, 0.5))),
                }
            )
        check("battle.json", "guardian.at", [0, 0, 0], placements[0]["markers"]["guardian"])
        check("battle.json", "offering.at", [0, -1, 0], placements[0]["markers"]["offering"])
        summary = {
            "format": "web-altar-fixture/1",
            "id": scene.id,
            "revision": revision,
            "origin": markers["origin"],
            "size": markers["size"],
            "space": "structure",
            "marker_sha256": markers["sha256"],
            "recipe": {"project": "BattleStudio", "source": "examples/altar.py", "sha256": sha256(recipe)},
            "dependencies": [
                dependency(dest, f, "lab:altar/" + role, revision if role != "battle" else None)
                for f, role in (
                    ("altar.nbt", "template"),
                    ("altar.markers.json", "markers"),
                    ("manifest.json", "manifest"),
                    ("battle.json", "battle"),
                )
            ],
            "placements": placements,
        }
        save(dest / "fixture.json", summary)
        verify_dependencies(dest, summary, "fixture.json", required=files)
    return summary


def run_game(altar, game, output, *, jdk=None, runtime=None):
    """Use unmodified sibling runners and a private GAMEBRIDGE_HOME. No existing lab is opened."""
    game = Path(game).resolve()
    altar = Path(altar).resolve()
    output = Path(output).resolve()
    manifest = read_doc(altar / "fixture.json", "web-altar-fixture/1")
    verify_dependencies(
        altar,
        manifest,
        "fixture.json",
        required=("altar.nbt", "altar.markers.json", "manifest.json", "battle.json"),
    )
    from .web_lab import private_lab

    with private_lab(game, output, jdk=jdk, runtime=runtime, battle=True) as client:
        from battlestudio import runner

        name = client.name
        with redirect_stdout(sys.stderr):
            report = runner.execute(altar / "battle.json", name, client=client, output=output / "battle")
        base = Path(report["report"]).parent
        evidence = {
            "format": "web-altar-test/1",
            "id": manifest["id"],
            "revision": manifest["revision"],
            "fixtureSha256": sha256(altar / "fixture.json"),
            "session": client.meta["session"],
            "world": client.meta["id"],
            "seed": str(client.meta["seed"]),
            "mods": client.meta["mods"],
            "protocol": client.call("status")["protocol"],
            "ok": report["ok"],
            "cases": [],
        }
        for placement in manifest["placements"]:
            case = placement["case"]
            folder = base / case
            detail = load(folder / "result.json")
            state = load(folder / "state.json")["result"]
            require(detail["ok"], "BattleStudio case failed", "fixture", case=case, report=report["report"])
            markers = state["stage"]["markers"]
            actual = {k: m["at"] for k, m in markers.items()}
            check(case, "markers", placement["markers"], actual)
            count = state["one"]["count"]
            check(case, "count", 1, count)
            events = [json.loads(line) for line in (folder / "events.jsonl").read_text("utf8").splitlines()]
            events = [e for e in events if e["event"] == "altar"]
            check(case, "altar events", 1, len(events))
            entity = state["one"]["entities"][0]
            check(case, "entity", markers["guardian"]["data"]["entity"], entity["type"])
            check(case, "observedFeet", actual["guardian"], entity["pos"])
            if "resolved" in state["stage"]:
                check(
                    case,
                    "resolved.guardian.feet",
                    placement["worldFeet"],
                    state["stage"]["resolved"]["guardian"]["feet"],
                )
                check(
                    case,
                    "resolved.offering.at",
                    list(add(actual["offering"], (0, 208, 0))),
                    state["stage"]["resolved"]["offering"]["at"],
                )
            evidence["cases"].append(
                {
                    "case": case,
                    "space": "arena",
                    "origin": placement["origin"],
                    "stage": state["stage"],
                    "actualFeet": entity["pos"],
                    "computedWorldFeet": placement["worldFeet"],
                    "count": count,
                    "entity": entity["type"],
                    "uuid": entity["uuid"],
                    "events": events,
                    "assertions": detail["checks"],
                    "ok": True,
                }
            )
        save(output / "proof.json", evidence)
        return {
            "ok": True,
            "cases": len(evidence["cases"]),
            "proof": str(output / "proof.json"),
            "report": report["report"],
        }


def attach_evidence(altar, evidence, *, receipt=False):
    """Attach only the portable result from a matching, successful GameBridge session."""
    root = Path(altar)
    manifest = read_doc(root / "fixture.json", "web-altar-fixture/1")
    verify_dependencies(
        root,
        manifest,
        "fixture.json",
        required=("altar.nbt", "altar.markers.json", "manifest.json", "battle.json"),
    )
    record = read_doc(evidence, "web-altar-test/1")
    for key in ("id", "revision"):
        check("proof.json", key, manifest[key], record.get(key))
    check("proof.json", "fixtureSha256", sha256(root / "fixture.json"), record.get("fixtureSha256"))
    check("proof.json", "ok", True, record.get("ok"))
    check("proof.json", "cases", len(manifest["placements"]), len(record["cases"]))
    for i, (expected, actual) in enumerate(zip(manifest["placements"], record["cases"])):
        for key in ("case", "space", "origin"):
            check("proof.json", f"cases[{i}].{key}", expected[key], actual[key])
        check(
            "proof.json",
            f"cases[{i}].stage.markers",
            expected["markers"],
            {k: m["at"] for k, m in actual["stage"]["markers"].items()},
        )
        check("proof.json", f"cases[{i}].count", 1, actual["count"])
        check(
            "proof.json",
            f"cases[{i}].assertions",
            True,
            bool(actual["assertions"]) and all(a["ok"] for a in actual["assertions"]),
        )
        check(
            "proof.json",
            f"cases[{i}].events",
            [(0, "altar", actual["uuid"])],
            [(e["tick"], e["event"], e["actor"]) for e in actual["events"]],
        )
        if receipt:
            stage = actual["stage"]
            for key, value in (
                ("structureId", record["id"]),
                ("origin", expected["origin"]),
                ("markerSha256", manifest["marker_sha256"]),
                ("sha256", sha256(root / "altar.nbt")),
            ):
                check("receipt.json", f"cases[{i}].stage.{key}", value, stage.get(key))
            check(
                "receipt.json",
                f"cases[{i}].worldFeet",
                expected["worldFeet"],
                stage["resolved"]["guardian"]["feet"],
            )
            check(
                "receipt.json", f"cases[{i}].context.session", record["session"], stage["context"]["session"]
            )
    if receipt:
        check(
            "receipt.json",
            "distinctInstances",
            len(record["cases"]),
            len({row["stage"]["instanceId"] for row in record["cases"]}),
        )
    record["dependencies"] = [dependency(root, "fixture.json", record["id"], record["revision"])]
    save(root / ("receipt.json" if receipt else "proof.json"), record)
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "-o", "--out", type=Path, required=True, help="new directory for the reproducible altar files"
    )
    p.add_argument(
        "--game",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="workspace with trusted sibling studios",
    )
    p.add_argument(
        "--run-game", action="store_true", help="also run CRAB-15 twice in an isolated NeoForge world"
    )
    p.add_argument(
        "--evidence", type=Path, help="new private directory for client, logs and original test report"
    )
    p.add_argument("--jdk", type=Path)
    p.add_argument("--runtime", type=Path)
    args = p.parse_args()
    if args.run_game and not args.evidence:
        p.error("--run-game requires a fresh private --evidence directory")
    result = {"fixture": baseline(args.game / "BattleStudio", args.out)}
    if args.run_game:
        result["test"] = run_game(args.out, args.game, args.evidence, jdk=args.jdk, runtime=args.runtime)
        attach_evidence(args.out, result["test"]["proof"])
    print(dumps(result))


if __name__ == "__main__":
    main()
