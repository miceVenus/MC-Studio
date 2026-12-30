"""Compile the project once for all outputs. Only validated, bounded values reach Java generation."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from studio_common.project import revision, sha

from . import family
from .catalog import catalog, physical
from .templates import DOMAINS, FORM_SLOTS, selector, shapes
from .textures import Textures
from .validation import (
    FORMAT,
    VERSION,
    array,
    boolean,
    choice,
    color,
    identifier,
    mapping,
    namespace,
    number,
    require,
    resource,
    string,
)

SOUNDS = (
    "empty wood gravel grass stone metal glass wool sand snow ladder anvil slime_block honey_block "
    "bamboo crop vine lantern soul_sand basalt bone_block nether_bricks netherite_block lodestone chain "
    "candle amethyst tuff tuff_bricks calcite copper azalea moss sculk deepslate polished_deepslate mud "
    "mud_bricks packed_mud bamboo_wood nether_wood cherry_wood decorated_pot sponge cobweb"
).split()
MAP_COLORS = (
    (
        "none grass sand wool fire ice metal plant snow clay dirt stone water wood quartz gold diamond lapis "
        "emerald podzol nether deepslate raw_iron glow_lichen"
    ).split()
    + [
        f"{prefix}_{dye}"
        for prefix in ("color", "terracotta")
        for dye in "orange magenta light_blue yellow light_green pink gray light_gray cyan purple blue brown green red black".split()
    ]
    + ["terracotta_white"]
)
TOP = {"format", "namespace", "name", "version", "families", "blocks", "textures"}


@dataclass
class StateView:
    collision: list
    outline: list
    light: int
    model: list
    textures: dict
    visible: tuple = ()


@dataclass
class Block:
    ns: str
    key: str
    origin: str
    form: str
    en: str
    zh: str
    color: str
    cfg: dict
    textures: dict
    domains: dict
    views: dict[str, StateView] = field(default_factory=dict)
    components: dict = field(default_factory=dict)
    rig: dict = field(default_factory=dict)
    alternates: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def id(self):
        return f"{self.ns}:{self.key}"

    @property
    def defaults(self):
        return {k: v[0] for k, v in sorted(self.domains.items())}

    @property
    def has_entity(self):
        return "inventory" in self.components or "motion" in self.components

    @property
    def states(self):
        return math.prod(map(len, self.domains.values()))

    def physical(self, props):
        if self.form == "custom":
            v = self.views[selector(props)]
            return physical(v.collision, v.outline, v.light)
        return physical(*shapes(self.form, props), self.cfg["light"])

    def report(self):
        level = "L2" if self.rig else "L1" if self.states > 1 or self.components else "L0"
        result = {
            "id": self.id,
            "source": self.origin,
            "template": self.form,
            "level": level,
            "states": self.states,
            "default": self.defaults,
            "blockEntity": self.has_entity,
            "ticker": False,
            "blockEntityRenderer": False,
            "components": sorted(self.components),
            "textures": self.textures,
            "notes": list(self.notes),
        }
        if self.views:
            result.update(
                maxCubes=max(len(v.model) for v in self.views.values()),
                maxFaces=max(sum(len(c["faces"]) for c in v.model) for v in self.views.values()),
                maxCollisionBoxes=max(len(v.collision) for v in self.views.values()),
                maxOutlineBoxes=max(len(v.outline) for v in self.views.values()),
            )
        if self.rig:
            result["motion"] = self.rig["summary"]
        return result


@dataclass
class Pack:
    ns: str
    name: str
    version: str
    revision: str
    blocks: dict[str, Block]
    textures: Textures
    warnings: list
    document: dict

    def catalog(self):
        return catalog(self)

    def report(self):
        details = [block.report() for block in self.blocks.values()]
        return {
            "ok": True,
            "propstudio": VERSION,
            "namespace": self.ns,
            "name": self.name,
            "version": self.version,
            "revision": self.revision,
            "sourceRevision": revision(self.document),
            "blocks": len(details),
            "states": sum(i["states"] for i in details),
            "textures": len(self.textures.files),
            "externalTextures": sorted(self.textures.external),
            "warnings": self.warnings,
            "runtime": {
                k: sum(i[k] for i in details) for k in ("blockEntity", "ticker", "blockEntityRenderer")
            },
            "definitions": details,
        }


def settings(spec, key, form):
    out = {}
    default_layer = "cutout" if form in ("door", "trapdoor", "plant") else "solid"
    out["layer"] = choice(
        spec.get("layer", default_layer), f"{key}.layer", ("solid", "cutout", "cutout_mipped", "translucent")
    )
    sound = string(spec.get("sound", "stone"), key + ".sound").removeprefix("minecraft:")
    out["sound"] = choice(sound, key + ".sound", SOUNDS)
    out["map_color"] = choice(spec.get("map_color", "stone"), key + ".map_color", MAP_COLORS)
    out["hardness"] = number(spec.get("hardness", 1.5), key + ".hardness", -1, 1e6)
    require(out["hardness"] == -1 or out["hardness"] >= 0, f"{key}.hardness: use -1 for unbreakable")
    for name, default, high in (
        ("resistance", max(out["hardness"], 0), 1e7),
        ("friction", 0.6, 1),
        ("speed", 1, 5),
        ("jump", 1, 5),
        ("bounce", 0, 2),
    ):
        out[name] = number(spec.get(name, default), f"{key}.{name}", 0, high)
    out["light"] = number(spec.get("light", 0), key + ".light", 0, 15, integer=True)
    out["tool"] = choice(spec.get("tool", "any"), key + ".tool", ("any", "axe", "pickaxe", "hoe", "shovel"))
    out["tier"] = choice(spec.get("tier", "any"), key + ".tier", ("any", "wood", "stone", "iron", "diamond"))
    require(out["tool"] != "any" or out["tier"] == "any", f"{key}: set a mining tool before setting a tier")
    for tag_set in ("tags", "item_tags"):
        out[tag_set] = [
            resource(v, f"{key}.{tag_set}") for v in array(spec.get(tag_set, []), f"{key}.{tag_set}", hi=64)
        ]
    for k, allowed, default in (
        ("manual", ("door", "trapdoor"), True),
        ("wooden", ("fence", "button", "pressure_plate"), False),
    ):
        require(k not in spec or form in allowed, f"{key}.{k} applies to {', '.join(allowed)}")
        out[k] = boolean(spec.get(k, default), f"{key}.{k}")
    require("press_ticks" not in spec or form == "button", f"{key}.press_ticks is for buttons")
    out["press_ticks"] = number(
        spec.get("press_ticks", 30 if out["wooden"] else 20), f"{key}.press_ticks", 1, 1200, integer=True
    )
    out["flammable"] = boolean(spec.get("flammable", False), key + ".flammable")
    out["drop"] = spec.get("drop", "self")
    if out["drop"] not in ("self", "none"):
        resource(out["drop"], f"{key}.drop")
    out["base"] = spec.get("base")
    out["recipe"] = spec.get("recipe", False)
    if isinstance(out["recipe"], bool):
        require(
            not out["recipe"] or out["base"] and form in family.DERIVED,
            f"{key}: automatic recipe needs a material base and supported template",
        )
    else:
        from .resources import recipe

        recipe(key, out["recipe"])
    return out


def compile_block(ns, key, spec, origin, textures):
    form = spec["template"]
    cfg = settings(spec, key, form)
    slots = mapping(
        spec.get("textures", {}), f"{key}.textures", None if form == "custom" else FORM_SLOTS.get(form, ())
    )
    require(
        "all" not in slots and "particle" not in slots, f"{key}: all and particle are reserved texture slots"
    )
    resolved = {"all": textures.resolve(spec["texture"], key + ".texture")}
    for name, source in sorted(slots.items()):
        resolved[identifier(name, key + ".textures")] = textures.resolve(source, key + ".textures." + name)
    tint = color(spec.get("color", textures.colors.get(resolved["all"], "#999999")), key + ".color")
    block = Block(
        ns,
        key,
        origin,
        form,
        *family.names(spec.get("names", {}), key),
        tint,
        cfg,
        resolved,
        dict(DOMAINS.get(form, {})),
    )
    if "alternates" in spec:
        require(form in ("block", "bricks", "custom"), f"{key}: alternates require a cube or custom block")
        for i, row in enumerate(array(spec["alternates"], key + ".alternates", 1, 16)):
            at = f"{key}.alternates[{i}]"
            mapping(row, at, ("texture", "weight"))
            block.alternates.append(
                (
                    textures.resolve(row.get("texture"), at),
                    number(row.get("weight", 1), at + ".weight", 1, 10000, integer=True),
                )
            )
    if form == "custom":
        from .custom import compile_custom

        compile_custom(block, spec, textures)
    return block


def compile_project(doc, base=".", *, strict=False):
    mapping(doc, "project", TOP)
    require(doc.get("format") == FORMAT, f"Expected format {FORMAT}")
    ns = namespace(doc.get("namespace"))
    name = string(doc.get("name", ns.replace("_", " ").title()), "name", 100)
    version = string(doc.get("version", "1.0.0"), "version", 64)
    require(
        re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}(?:-[a-zA-Z0-9.-]+)?", version), "Expected version like 1.0.0"
    )
    warnings = []
    rows = family.expand(doc, warnings)
    textures = Textures(ns, base, doc.get("textures", {}))
    blocks = {}
    total = 0
    for key, (spec, origin) in rows.items():
        block = compile_block(ns, key, spec, origin, textures)
        blocks[key] = block
        total += block.states
        require(total <= 131072, "Pack exceeds 131072 states")
        warnings.extend(f"{block.id}: {note}" for note in block.notes)
    for value in textures.external:
        require(
            not value.startswith(ns + ":") or value in textures.files,
            f"Missing local texture {value}. Declare it under textures.",
        )
    require(not strict or not warnings, "Strict validation failed\n" + "\n".join(warnings))
    digest = revision({"document": doc, "textures": {k: sha(v) for k, v in textures.files.items()}})
    return Pack(ns, name, version, digest, blocks, textures, warnings, doc)
