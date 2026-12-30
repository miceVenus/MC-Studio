"""Finite-state, oriented custom blocks. Author variants in local space and turn all outputs together."""

from __future__ import annotations

import math
import re

from studio_common.project import revision

from .catalog import volume
from .compiler import StateView
from .geometry import coplanar, element, model
from .models import apply
from .templates import BOOL, FACES, FULL, combinations, selector, turn
from .validation import array, boolean, boxes, choice, color, identifier, mapping, number, require

PATCH = ("when", "collision", "outline", "model", "textures", "light")
RESERVED = frozenset({"facing", "waterlogged"})


def scalar(value, at):
    if type(value) is bool:
        return str(value).lower()
    if type(value) is int:
        return str(number(value, at, 0, 65535, integer=True))
    require(
        isinstance(value, str) and re.fullmatch("[a-z0-9_]{1,48}", value),
        f"{at}: property values use lowercase a-z, 0-9 and _",
    )
    return value


def condition(raw, domains, at):
    values = mapping(raw, at, domains)
    result = {}
    for key, value in values.items():
        result[key] = choice(scalar(value, at), f"{at}.{key}", domains[key])
    return result


def properties(block, spec):
    path = block.key + ".properties"
    mount = choice(spec.get("mount", "none"), block.key + ".mount", ("none", "floor", "wall", "ceiling"))
    facing = boolean(spec.get("facing", mount == "wall"), block.key + ".facing")
    water = boolean(spec.get("waterlogged", False), block.key + ".waterlogged")
    require(facing or mount != "wall", f"{block.key}: wall-mounted models require facing")
    if facing:
        block.domains["facing"] = ("south", "west", "north", "east")
    if water:
        block.domains["waterlogged"] = BOOL
    block.cfg.update(facing=facing, waterlogged=water, mount=mount)
    for key, values in sorted(mapping(spec.get("properties", {}), path).items()):
        identifier(key, path)
        require(key not in RESERVED, f"{path}: use the top-level {key} option")
        domain = tuple(scalar(v, path + "." + key) for v in array(values, path + "." + key, 2, 64))
        require(len(set(domain)) == len(domain), f"{path}: repeated value for {key}")
        block.domains[key] = domain


def patches(block, spec, textures, tint):
    result = []
    for i, patch in enumerate(array(spec.get("variants", []), block.key + ".variants", hi=256)):
        at = f"{block.key}.variants[{i}]"
        mapping(patch, at, PATCH)
        when = condition(patch.get("when"), block.domains, at + ".when")
        require(when and len(patch) > 1, f"{at}: expected selector and an override")
        fields = {}
        for key in ("collision", "outline"):
            if key in patch:
                fields[key] = boxes(patch[key], at + "." + key)
        if "model" in patch:
            fields["model"] = model(patch["model"], block.textures, at + ".model", tint)
        if "light" in patch:
            fields["light"] = number(patch["light"], at + ".light", 0, 15, integer=True)
        if "textures" in patch:
            for slot, source in mapping(patch["textures"], at + ".textures", block.textures).items():
                fields["tex/" + slot] = textures.resolve(source, at + ".textures." + slot)
        require(fields, f"{at}: empty override")
        result.append((when, fields, at))
    return sorted(result, key=lambda r: len(r[0]))


def _merge(base, rules, props):
    current, owner = dict(base), {}
    for when, values, at in rules:
        if when.items() <= props.items():
            for field, value in values.items():
                if field in owner and owner[field][0] == len(when):
                    raise ValueError(
                        f"{at}: {field} also assigned by {owner[field][1]} for {selector(props)}"
                    )
                owner[field] = len(when), at
                current[field] = value
    return current


def compile_custom(block, spec, textures):
    key = block.key
    properties(block, spec)
    tint = color(spec["tint"], key + ".tint") if "tint" in spec else None
    cubes = model(spec.get("model", [{"box": FULL}]), block.textures, key + ".model", tint)
    if any(k in spec for k in ("components", "sockets", "regions", "bones", "clips")) or any(
        c["bone"] for c in cubes
    ):
        from .components import compile_components

        compile_components(block, spec, cubes)
    require(
        len(block.domains) <= 12 and math.prod(map(len, block.domains.values())) <= 1024,
        f"{key}: more than 1024 states. Move nonvisual data to components",
    )
    base = {"model": cubes, "light": block.cfg["light"]}
    for field in ("collision", "outline"):
        if field in spec:
            base[field] = boxes(spec[field], key + "." + field)
    rules = patches(block, spec, textures, tint)
    if block.rig:
        require(
            not block.alternates
            and not any(k == "model" or k.startswith("tex/") for _, values, _ in rules for k in values),
            f"{key}: motion uses one stable visual model and material set",
        )
    lights = set()
    checked = set()
    for state in combinations(block.domains):
        view = _merge(base, rules, state)
        if id(view["model"]) not in checked:
            checked.add(id(view["model"]))
            for a, b, face in coplanar(view["model"]):
                note = f"Coplanar {face} faces on {a} and {b} may flicker"
                if note not in block.notes:
                    block.notes.append(note)
        texture_map = {**block.textures, **{k[4:]: v for k, v in view.items() if k.startswith("tex/")}}
        turns = FACES.index(state.get("facing", "south")) - 2
        fixed = [cube for cube in view["model"] if not cube["bone"]]
        require(block.rig or len(fixed) == len(view["model"]), f"{key}: unknown moving part in variant")
        if "collision" not in view or "outline" not in view:
            require(
                fixed and len(fixed) <= 64 and not any(cube["rotation"] for cube in fixed),
                f"{key}: provide explicit collision and outline for rotated, fully moving or large models",
            )
        derived = [cube["box"] for cube in fixed]
        collision = [turn(b, turns) for b in view.get("collision", derived)]
        outline = [turn(b, turns) for b in view.get("outline", derived)]
        require(outline, f"{key}: empty outline for {selector(state)} makes the block unreachable")
        lights.add(view["light"])
        block.views[selector(state)] = StateView(
            collision, outline, view["light"], view["model"], texture_map
        )
    for name, part in block.rig.get("parts", {}).items():
        if binding := part.get("collision"):
            prop = binding["property"]
            require(
                any(
                    volume(block.views[selector(s)].collision)
                    != volume(block.views[selector({**s, prop: "true"})].collision)
                    for s in combinations(block.domains)
                    if s[prop] == "false"
                ),
                f"{key}.components.motion ({name}).collision: {prop} does not change collision. "
                f"Add a variants entry with when.{prop}=true and a different collision shape",
            )
    block.cfg["variableLight"] = len(lights) > 1
    if len(lights) == 1:
        block.cfg["light"] = next(iter(lights))
    if block.states > 256:
        block.notes.append(f"{block.states} block states. Consider splitting independent features")
    if any(
        any(v < 0 for v in b[:3]) or any(v > 16 for v in b[3:])
        for view in block.views.values()
        for b in view.collision
    ):
        block.notes.append("Collision extends outside the block. Check adjacent paths in game")


def _baked(block, cubes, textures):
    result = {
        "parent": "minecraft:block/block",
        "textures": {**textures, "particle": textures["all"]},
        "elements": [element(cube) for cube in cubes],
    }
    if block.cfg["layer"] != "solid":
        result["render_type"] = "minecraft:" + block.cfg["layer"]
    return result


def baked_models(block):
    root = block.ns + ":block/" + block.key
    models, aliases, variants = {}, {}, {}

    def bake(view, i=0, texture=None):
        key = (id(view.model), tuple(sorted(view.textures.items())), i)
        if key not in aliases:
            textures = view.textures if not texture else {**view.textures, "all": texture}
            doc = _baked(block, [c for c in view.model if not c["bone"]], textures)
            name = root if not models else root + "/v_" + revision(doc)[:16]
            if doc == models.get(root):
                name = root
            require(models.setdefault(name, doc) == doc, f"Model collision at {name}")
            aliases[key] = name
        return aliases[key]

    default = block.views[selector(block.defaults)]
    bake(default)
    for state in combinations(block.domains):
        view = block.views[selector(state)]
        rot = ((FACES.index(state.get("facing", "south")) - 2) % 4) * 90
        primary = apply(bake(view), y=rot)
        if block.alternates:
            primary = [
                primary,
                *[
                    {**apply(bake(view, i, tex), y=rot), "weight": weight}
                    for i, (tex, weight) in enumerate(block.alternates, 1)
                ],
            ]
        variants[selector(state)] = primary
    item = {"parent": root}
    if block.rig:
        item = _baked(block, default.model, default.textures)
        for part in block.rig["parts"].values():
            for bone, location in part["models"].items():
                models[location] = _baked(
                    block, [c for c in default.model if c["bone"] == bone], default.textures
                )
    return {"variants": variants}, models, item
