"""Ownership, state domains and click routing for built-in interactions."""

from __future__ import annotations

from .custom import condition
from .templates import BOOL
from .validation import boolean, box, choice, identifier, mapping, number, require, resource, string, vector

ACTIONS = ("switch", "seat", "consume", "inventory", "motion", "cycle", "host")
SUPPORTED = (*ACTIONS, "projectile")


def _switch(block, raw, at):
    mapping(raw, at, ("property", "initial", "signal", "driven", "on_sound", "off_sound"))
    key = identifier(raw.get("property", "lit"), at + ".property")
    require(key not in ("facing", "waterlogged"), f"{at}: placement owns {key}")
    initial = boolean(raw.get("initial", False), at + ".initial")
    domain = block.domains.setdefault(key, ("true", "false") if initial else BOOL)
    require(set(domain) == set(BOOL), f"{at}: {key} must be boolean")
    require(
        "initial" not in raw or (domain[0] == "true") == initial,
        f"{at}: initial disagrees with the property default",
    )
    signal = boolean(raw.get("signal", False), at + ".signal")
    driven = boolean(raw.get("driven", False), at + ".driven")
    require(not (signal and driven), f"{at}: cannot both drive and read adjacent redstone")
    return {
        "property": key,
        "signal": signal,
        "driven": driven,
        "on_sound": resource(raw.get("on_sound", "minecraft:block.lever.click"), at + ".on_sound"),
        "off_sound": resource(raw.get("off_sound", "minecraft:block.lever.click"), at + ".off_sound"),
    }


def _consume(block, raw, at):
    mapping(raw, at, ("servings", "nutrition", "saturation", "always", "remove_empty"))
    count = number(raw.get("servings"), at + ".servings", 1, 32, integer=True)
    require("bites" not in block.domains, f"{at}: consume owns the bites property")
    block.domains["bites"] = tuple(map(str, range(count + 1)))
    return {
        "servings": count,
        "nutrition": number(raw.get("nutrition", 2), at + ".nutrition", 0, 20, integer=True),
        "saturation": number(raw.get("saturation", 0.2), at + ".saturation", 0, 5),
        "always": boolean(raw.get("always", False), at + ".always"),
        "remove_empty": boolean(raw.get("remove_empty", False), at + ".remove_empty"),
    }


def _inventory(raw, at):
    mapping(raw, at, ("rows", "mode", "requires", "loot", "title"))
    mode = choice(raw.get("mode", "menu"), at + ".mode", ("menu", "slots"))
    require("requires" not in raw or mode == "menu", f"{at}: slot access is controlled by its own part")
    data = {"rows": number(raw.get("rows", 1), at + ".rows", 1, 6, integer=True), "mode": mode}
    if "requires" in raw:
        data["requires"] = identifier(raw["requires"], at + ".requires")
    if "loot" in raw:
        data["loot"] = resource(raw["loot"], at + ".loot")
    if "title" in raw:
        data["title"] = string(raw["title"], at + ".title", 128)
    return data


def _sockets(spec, key):
    result = {}
    for name, raw in sorted(mapping(spec.get("sockets", {}), key + ".sockets").items()):
        at = f"{key}.sockets." + identifier(name, "socket")
        mapping(raw, at, ("pos", "bone", "rotate"))
        item = {
            "pos": vector(raw.get("pos"), at + ".pos", -16, 32),
            "rotate": vector(raw.get("rotate", [0, 0, 0]), at + ".rotate", -360, 360),
        }
        if "bone" in raw:
            item["bone"] = identifier(raw["bone"], at + ".bone")
            require(item["bone"] in spec.get("bones", {}), f"{at}: unknown bone")
        result[name] = item
    require(len(result) <= 64, f"{key}: at most 64 sockets")
    return result


def _regions(spec, block, enabled):
    result = []
    seen = set()
    moving = block.rig.get("parts", {})
    components = block.components
    # Region indices are part of the wire protocol. Object key order is not.
    for name, raw in sorted(mapping(spec.get("regions", {}), block.key + ".regions").items()):
        at = block.key + ".regions." + identifier(name, "region")
        mapping(raw, at, ("box", "when", "action", "bone", "part"))
        action = choice(raw.get("action"), at + ".action", (*ACTIONS, "take", "insert"))
        prop = {
            "name": name,
            "action": action,
            "box": box(raw.get("box"), at + ".box"),
            "when": condition(raw.get("when", {}), block.domains, at + ".when"),
        }
        require(action in enabled or action in ("take", "insert"), f"{at}: inactive action {action}")
        if action in ("motion", "take", "insert"):
            part = choice(raw.get("part", "main"), at + ".part", moving)
            prop["part"] = part
            if action != "motion":
                require("slot" in moving[part], f"{at}: define a slot on part {part}")
                require(
                    components.get("inventory", {}).get("mode") == "slots", f"{at}: requires slots inventory"
                )
        else:
            require("part" not in raw or action == "host", f"{at}: unexpected motion part")
            if "part" in raw:
                prop["part"] = identifier(raw["part"], at + ".part")
        if "bone" in raw:
            bone = choice(raw["bone"], at + ".bone", block.rig.get("bones", {}))
            prop["bone"] = bone
            if action in ("motion", "take", "insert"):
                require(bone in moving[prop["part"]]["bones"], f"{at}: bone and part do not match")
        if action not in ("motion", "take", "insert") and "bone" not in prop:
            require(all(0 <= v <= 16 for v in prop["box"]), f"{at}: fixed regions must be in the root cell")
        signature = (
            tuple(prop["box"]),
            tuple(sorted(prop["when"].items())),
            prop.get("bone"),
            action == "insert",
        )
        require(signature not in seen, f"{at}: duplicate interaction volume and condition")
        seen.add(signature)
        result.append(prop)
    require(len(result) <= 64, f"{block.key}: at most 64 interaction regions")
    return result


def compile_components(block, spec, cubes):
    path = block.key + ".components"
    raw = mapping(spec.get("components", {}), path, SUPPORTED)
    for k in ("bones", "clips"):
        if k in spec:
            mapping(spec[k], block.key + "." + k)
    sockets = _sockets(spec, block.key)
    block.cfg["sockets"] = sockets
    components = block.components
    enabled = set()
    if "switch" in raw:
        components["switch"] = _switch(block, raw["switch"], path + ".switch")
        if not components["switch"]["driven"]:
            enabled.add("switch")
    if "cycle" in raw:
        cfg = mapping(raw["cycle"], path + ".cycle", ("property",))
        prop = choice(cfg.get("property"), path + ".cycle.property", block.domains)
        require(
            prop not in ("facing", "waterlogged", components.get("switch", {}).get("property")),
            f"{path}: conflicting ownership of {prop}",
        )
        components["cycle"] = {"property": prop}
        enabled.add("cycle")
    if "consume" in raw:
        components["consume"] = _consume(block, raw["consume"], path + ".consume")
        enabled.add("consume")
    if "seat" in raw:
        seat = mapping(raw["seat"], path + ".seat", ("socket", "exit_motion"))
        socket = choice(seat.get("socket", "seat"), path + ".seat.socket", sockets)
        point = sockets[socket]
        x, y, z = point["pos"]
        require(
            0 <= x < 16 and 0 <= z < 16 and 0 <= y <= 24 and not point.get("bone"),
            f"{path}: seat needs a fixed socket inside the block footprint",
        )
        components["seat"] = {"socket": socket}
        if "exit_motion" in seat:
            components["seat"]["exit_motion"] = identifier(seat["exit_motion"], path + ".seat.exit_motion")
        enabled.add("seat")
    if "inventory" in raw:
        inv = components["inventory"] = _inventory(raw["inventory"], path + ".inventory")
        if inv["mode"] == "menu":
            enabled.add("inventory")
    if "host" in raw:
        mapping(raw["host"], path + ".host", ())
        components["host"] = {}
        enabled.add("host")
    if "motion" in raw:
        from .motion import compile_motion

        block.rig = compile_motion(block, spec, cubes)
        components["motion"] = {"parts": list(block.rig["parts"])}
        if any(part["trigger"] == "use" for part in block.rig["parts"].values()):
            enabled.add("motion")
    else:
        require(
            not spec.get("bones") and not spec.get("clips") and not any(c["bone"] for c in cubes),
            f"{path}: animated bones require motion",
        )
    parts = block.rig.get("parts", {})
    for link in (
        components.get("inventory", {}).get("requires"),
        components.get("seat", {}).get("exit_motion"),
    ):
        require(link is None or link in parts, f"{path}: missing motion part {link}")
    if components.get("inventory", {}).get("mode") == "slots":
        require(
            any("slot" in part for part in parts.values()), f"{path}: slots require a motion part with a slot"
        )
    if "projectile" in raw:
        rule = mapping(raw["projectile"], path + ".projectile", ("action", "part", "drop"))
        action = choice(
            rule.get("action", "break"),
            path + ".projectile.action",
            ("break", "switch", "cycle", "motion", "host"),
        )
        require(action == "break" or action in components, f"{path}: missing projectile target {action}")
        require(action != "switch" or "switch" in enabled, f"{path}: redstone input owns the switch")
        part = (
            choice(rule.get("part", "main"), path + ".projectile.part", parts) if action == "motion" else ""
        )
        components["projectile"] = {
            "action": action,
            "part": part,
            "drop": boolean(rule.get("drop", False), path + ".projectile.drop"),
        }
    regions = _regions(spec, block, enabled)
    actions = {r["action"] for r in regions}
    if regions:
        require(enabled <= actions, f"{path}: missing interaction regions for {sorted(enabled - actions)}")
    else:
        require(len(enabled) <= 1, f"{path}: assign distinct regions for {sorted(enabled)}")
    uses = [k for k, v in parts.items() if v["trigger"] == "use"]
    if "motion" in enabled and regions:
        require(
            set(uses) <= {r.get("part") for r in regions if r["action"] == "motion"},
            f"{path}: assign regions to each interactive part",
        )
    elif len(uses) > 1:
        raise ValueError(f"{path}: assign a click region to each part")
    block.cfg.update(
        regions=regions,
        default_action=next(iter(enabled)) if not regions and enabled else "",
        default_part=uses[0] if uses else "",
    )
    if block.rig:
        from .motion import check_links

        check_links(block)
