"""The one-piece Jigsaw preset for Minecraft Java 1.21.1."""

from __future__ import annotations

import hashlib

from .common import integer, items, keys, require, resource


def files(scene):
    if "worldgen" not in scene.source:
        return {}
    spec = scene.source["worldgen"]
    keys(spec, "biomes spacing separation salt terrain_adaptation height heightmap step", "biomes")
    namespace, key = scene.id.split(":")
    biomes = spec["biomes"]
    if isinstance(biomes, str) and biomes.startswith("#"):
        resource(biomes[1:])
    else:
        require(items(biomes, "biomes"), "Provide biome IDs or one #namespace:tag")
        for biome in biomes:
            resource(biome)
    spacing = integer(spec.get("spacing", 32), 1, 4096)
    separation = integer(spec.get("separation", min(8, spacing - 1)), 0, 4095)
    require(spacing > separation, "spacing must exceed separation in chunks", "worldgen")
    default_salt = int(hashlib.sha256(scene.id.encode()).hexdigest()[:7], 16)
    salt = integer(spec.get("salt", default_salt), 0)
    terrain = spec.get("terrain_adaptation", "beard_thin")
    require(
        terrain in ("none", "bury", "beard_thin", "beard_box", "encapsulate"),
        "Invalid terrain_adaptation",
        "worldgen",
    )
    heightmap = spec.get("heightmap", "WORLD_SURFACE_WG")
    require(
        heightmap
        in (
            None,
            "WORLD_SURFACE_WG",
            "WORLD_SURFACE",
            "OCEAN_FLOOR_WG",
            "OCEAN_FLOOR",
            "MOTION_BLOCKING",
            "MOTION_BLOCKING_NO_LEAVES",
        ),
        "Invalid heightmap",
        "worldgen",
    )
    step = spec.get("step", "surface_structures")
    require(
        step
        in (
            "surface_structures",
            "underground_structures",
            "underground_decoration",
            "top_layer_modification",
            "strongholds",
            "raw_generation",
            "lakes",
            "local_modifications",
            "underground_ores",
            "fluid_springs",
            "vegetal_decoration",
        ),
        "Invalid generation step",
        "worldgen",
    )
    radius = max(16, (max(scene.size[0], scene.size[2]) + 1) // 2 + 1, scene.size[1])
    require(
        radius <= (128 if terrain == "none" else 116),
        "Structure too large for single-piece preset",
        "worldgen",
        hint="Split into modules or place it with mod code.",
    )
    structure = {
        "type": "minecraft:jigsaw",
        "biomes": biomes,
        "step": step,
        "terrain_adaptation": terrain,
        "spawn_overrides": {},
        "start_pool": scene.id,
        # 1.21.1 commits the root piece only when maxDepth > 0.
        "size": 1,
        "start_height": {"absolute": integer(spec.get("height", 0), -2032, 2031)},
        "max_distance_from_center": radius,
        "use_expansion_hack": False,
    }
    if heightmap is not None:
        structure["project_start_to_heightmap"] = heightmap
    spread = {
        "placement": {
            "type": "minecraft:random_spread",
            "spacing": spacing,
            "separation": separation,
            "salt": salt,
        },
        "structures": [{"structure": scene.id, "weight": 1}],
    }
    pool = {
        "name": scene.id,
        "fallback": "minecraft:empty",
        "elements": [
            {
                "element": {
                    "element_type": "minecraft:single_pool_element",
                    "location": scene.id,
                    "processors": "minecraft:empty",
                    "projection": "rigid",
                },
                "weight": 1,
            }
        ],
    }
    return {
        f"data/{namespace}/worldgen/{folder}/{key}.json": obj
        for folder, obj in (("structure", structure), ("structure_set", spread), ("template_pool", pool))
    }
