"""Explicit host for the BattleStudio and VFXStudio adapters. Run explicitly with -m."""

from pathlib import Path

from mcstudio.cli import main
from mcstudio.workspace import ASSETS, configure
from studio_common.project import read, save

ROOT = ASSETS
SUITE = ROOT / "BattleStudio/scenarios/refraction.json"


def project(case="T4"):
    """Make the trajectory the sole provider of the clipped beam endpoints."""
    from battlestudio import barrage_adapter
    from battlestudio.barrage import Plan
    from VFXStudio.beam import declaration

    doc = barrage_adapter.source(Plan(read(SUITE)).trial(case))
    doc["camera"] = dict(eye=[12, 103, 13], target=[0.5, 102, 11], fov=49)
    effect = read(ROOT / "examples/vfx/helix.json")
    inputs = {"origin": "origin", "target": "endpoint"}
    # Both positions are supplied by rayTrack on every frame, never read from static anchors.
    doc["components"].append(dict(declaration(inputs), sockets=[]))
    doc["tracks"].append(
        dict(
            id="beam",
            lane="vfx",
            start="row0",
            end="fadeEnd",
            component=effect["component"],
            bindings=dict(focus="focus", fire="fire", end="end"),
            params=effect["params"],
            data=dict(
                id=effect["id"], curves=effect["curves"], inputs=inputs, rayTrack=doc["tracks"][0]["id"]
            ),
        )
    )
    return doc


def adapters():
    from battlestudio import barrage_adapter
    from VFXStudio import beam_combat

    return {**barrage_adapter.adapters(), **beam_combat.adapters()}


def launch():
    import sys

    configure()
    if sys.argv[1:2] == ["create"]:
        if len(sys.argv) != 3:
            raise SystemExit("Usage: python -m mcstudio.linked create OUTPUT.json")
        save(Path(sys.argv[2]), project())
    else:
        raise SystemExit(main(adapters=adapters()))


if __name__ == "__main__":
    launch()
