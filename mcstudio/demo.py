"""Exercise real interchange formats without starting a game or claiming live evidence."""

from .workspace import ASSETS, configure, create


def combat(root, out):
    from battlestudio.spec import expand
    from entitystudio.handoff import export
    from entitystudio.workspace import source

    from studio_common.cli import dispatch
    from studio_common.project import read, save
    from VFXStudio import Project

    suite = expand(root / "BattleStudio/scenarios/entity_timeline.json")
    case = next(case for case in suite["cases"] if case["id"] == "TIDE-01")
    clip = "tidal_crush"
    ticks = {
        row["where"]["cue.action"]: row["at"]
        for row in case["expect"]
        if row.get("where", {}).get("clip") == clip and row["where"].get("cue.track") == "combat"
    }
    entity = export(source("crystal_crab"), out / "handoff")
    link = dispatch(
        Project,
        {
            "action": "link",
            "source": out / "handoff/interface.zip",
            "options": {"clip": clip, "tick": ticks["damage"]},
        },
    )
    save(out / "link.json", link)
    contact = link["contact"]
    recipe = root / "VFXStudio/reef.json"
    recipe.write_bytes((ASSETS / "examples/reef.json").read_bytes())
    kit = dispatch(
        Project,
        {
            "action": "pack",
            "source": out / "handoff/interface.zip",
            "output": out / "kit",
        },
    )
    photon = dispatch(
        Project,
        {
            "action": "photon_build",
            "source": recipe,
            "output": out / "reef",
        },
    )
    cues = sorted(item["id"] for item in kit["files"])
    synchronized = bool(cues) and cues == sorted(item["id"] for item in photon["effects"])
    runtime = read(out / "kit/runtime.json")
    return {
        "ok": (
            synchronized
            and entity["revision"] == link["revision"] == runtime["entityRevision"]
            and (contact["warningTick"], contact["tick"]) == (ticks["warning"], ticks["damage"])
        ),
        "effectIds": cues,
        "vfx1": "out/kit/runtime.json",
        "photon": "out/reef/manifest.json",
        "case": case["id"],
        "clip": clip,
        "warningTick": contact["warningTick"],
        "damageTick": contact["tick"],
        "revision": entity["revision"],
        "link": "out/link.json",
    }


def arena(root, out):
    from blockstudio.web import web_export

    from blockstudio import Catalog, Scene
    from studio_common.project import save
    from VFXStudio import paths
    from WorldStudio import Project
    from WorldStudio.placement import load_structure, pack, sample_project

    scene = Scene("demo:arena", [9, 4, 9], origin=[-4, 64, -4], title="Tidal arena")
    scene.box([0, 0, 0], [8, 0, 8], "minecraft:stone", uid="base")
    scene.marker(
        "slab", "region", [0, 0, 0], to=[8, 0, 8], uid="slab", purpose="foundation", role="bearing", maxDrop=1
    )
    scene.marker("boss", "spawn", [4, 1, 4], uid="boss", role="boss", facing="south")
    scene.marker(
        "ring",
        "path",
        [1, 1, 1],
        uid="ring",
        purpose="patrol",
        closed=True,
        path=[(1, 1, 1), (7, 1, 1), (7, 1, 7), (1, 1, 7)],
    )
    scene.save(root / "scenes/demo/arena.json")
    web_export(scene.compile(catalog=Catalog.read(None), strict=False), out / "arena", worldstudio=True)
    structure = load_structure(out / "arena")
    doc = Project.example(preset="ridge", seed="771").doc
    doc["bounds"].update(size=32, step=1)
    doc["terrain"].update(base=63, sea=40, relief=0, river=0, caves=0, trees=0)
    doc["structures"] = []
    save(root / "WorldStudio/terrain.json", doc)
    grid = Project(doc).grid()
    save(out / "grid.json", grid)
    project = sample_project(structure, instance="arena", dimension=grid["dimension"], seed=grid["seed"])
    project.update(spawn=[0, 64, 6], bounds={"x": [-16, 15], "z": [-16, 15]})
    save(root / "WorldStudio/site.json", project)
    site = pack(out / "arena", root / "WorldStudio/site.json", out / "site", terrain=out / "grid.json")
    effect = root / "VFXStudio/ring.json"
    save(
        effect,
        {
            "format": "vfx-flow/1",
            "id": "demo:ring",
            "instanceId": "arena",
            "structureId": structure["bundle"]["id"],
            "structureRevision": structure["bundle"]["revision"],
            "pathUid": "@ring",
            "style": dict(speed=0.1, count=6, trail=1, glow=1, base="#32dfc2", tip="#ffe896"),
        },
    )
    bundle = paths.build(
        [(out / "site/placement.json", effect, [{"at": [0, 0, 0], "block": "minecraft:stone"}])], out / "flow"
    )
    return {
        "ok": not site["issues"] and len(bundle["dependencies"]) == 1,
        "placementVerdict": site["verdict"],
        "evidence": site["summary"]["evidence"],
        "unverified": sorted({item["rule"] for item in site["unknown"]}),
        "preview": "out/site/plan.html",
        "flow": "out/flow",
    }


def experiment(root):
    from gamebridge.cli import run as bridge

    from battlestudio import dungeon

    path = root / "GameBridge/examples/expedition.yaml"
    plan = dungeon.check(dungeon.load(path))
    checked = bridge(["check", str(path)])
    return {
        "ok": checked["ok"] and all(checked[k] == plan[k] for k in ("steps", "dimension")),
        "steps": plan["steps"],
        "dimension": plan["dimension"],
    }


def run(folder):
    from studio_common.project import save

    root = configure(create(folder))
    out = root / "out"
    out.mkdir()
    checks = {"combat": combat(root, out), "arena": arena(root, out), "experiment": experiment(root)}
    report = {"ok": all(check["ok"] for check in checks.values()), "mode": "offline", **checks}
    save(root / "report.json", report)
    return {**report, "root": str(root)}
