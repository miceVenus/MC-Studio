"""Resolve code from the installation and input data from the selected workspace."""

import os
import sys
from pathlib import Path

from studio_common.tool_help import EXAMPLES

from .offline import inputs

MODULES = {
    "block": ("BlockStudio", "blockstudio.cli", "main", "Structures and voxel scenes"),
    "prop": ("PropStudio", "propstudio.cli", "main", "Custom blocks, furniture and event-driven animation"),
    "entity": ("EntityStudio", "entitystudio.cli", "main", "Rigs, animation and attachment points"),
    "battle": ("BattleStudio", "battlestudio.cli", "main", "Combat scenarios and regression tests"),
    "vfx": ("VFXStudio", "VFXStudio.__main__", "run", "Effects, timelines and telegraphs"),
    "world": ("WorldStudio", "WorldStudio.__main__", "run", "Terrain, dimensions and placement"),
    "bridge": ("GameBridge", "gamebridge.cli", "main", "Game sessions and world readback"),
    "music": ("MusicStudio", "MusicStudio.__main__", "run", "muser scores, mix reports and Minecraft audio"),
}
PACKAGE = Path(__file__).resolve().parent
CHECKOUT = (PACKAGE.parent / "GameBridge/gamebridge/cli.py").is_file()
ASSETS = PACKAGE.parent if CHECKOUT else PACKAGE / "_assets"
SEEDS = (
    "examples/combat/refraction.json",
    "examples/combat/crab.json",
    *dict.fromkeys(inputs()),
    EXAMPLES["world_arena"]["source"],
    EXAMPLES["vfx_beam_preview"]["source"],
    "GameBridge/examples/expedition.yaml",
    *(
        f"BattleStudio/scenarios/{name}"
        for name in (
            "altar.markers.json",
            "altar.nbt",
            "arrow_dodge.yaml",
            "crystal_crab.json",
            "damage_meter.json",
            "entity_timeline.json",
            "existing_cow.yaml",
            "handoff.json",
            "handoff_live.json",
        )
    ),
)


def configure(root=None):
    """Run once per process, before importing the native clients with module-level defaults."""
    if root is not None:
        root = Path(root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Expected a workspace directory")
    for folder, module, _, _ in MODULES.values():
        if module.endswith(".__main__"):
            continue
        if CHECKOUT:
            path = str(PACKAGE.parent / folder)
            if path not in sys.path:
                sys.path.insert(0, path)
        if folder == "BlockStudio":
            # Scenes are relative to the MCP root or CLI cwd. Keep the Gradle bridge with the code.
            continue
        key = folder.upper() + "_HOME"
        if root is not None:
            target = root / folder
            if target.resolve() != target:
                raise ValueError(f"Expected a local workspace directory for {folder}")
            os.environ[key] = str(target)
        elif not CHECKOUT:
            os.environ.setdefault(key, str(Path.cwd() / folder))
    return root


def create(folder):
    root = Path(folder).absolute()
    # Reserve the destination before writing any files. Never reuse a pre-existing project.
    files = {name: (ASSETS / name).read_bytes() for name in SEEDS}
    root.mkdir(parents=True, exist_ok=False)
    for name in (
        "EntityStudio/inbox",
        "GameBridge/inbox",
        "PropStudio/props",
        "scenes",
        "VFXStudio",
        "WorldStudio",
        "MusicStudio",
    ):
        (root / name).mkdir(parents=True)
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root.resolve()
