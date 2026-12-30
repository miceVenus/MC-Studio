"""Client blockstate, baked block and inventory models. References built-in model parents by name."""

from __future__ import annotations

from .templates import FACES, SIDES, combinations, selector
from .validation import require


def apply(model, *, x=0, y=0, lock=False):
    result = {"model": model}
    if x % 360:
        result["x"] = x % 360
    if y % 360:
        result["y"] = y % 360
    if lock and (x % 360 or y % 360):
        result["uvlock"] = True
    return result


def model_files(block):
    models = {}
    variant = {}
    textures = block.textures
    main = textures["all"]
    form = block.form
    root = block.ns + ":block/" + block.key

    def tex(key):
        return textures.get(key, main)

    def create(suffix, parent, slots):
        name = root + ("/" + suffix if suffix else "")
        doc = {"parent": "minecraft:block/" + parent, "textures": slots}
        if block.cfg["layer"] != "solid":
            doc["render_type"] = "minecraft:" + block.cfg["layer"]
        require(models.setdefault(name, doc) == doc, f"Conflicting model {name}")
        return name

    uniform = {"texture": main}
    stack = {k: tex(k) for k in ("side", "top", "bottom")}
    item = {"parent": root}
    if form == "custom":
        from .custom import baked_models

        return baked_models(block)
    if form in ("wall", "fence"):
        wall = form == "wall"
        slot = {"wall": main} if wall else uniform
        post = create("", "template_wall_post" if wall else "fence_post", slot)
        parts = [{"apply": apply(post)}]
        if wall:
            parts[0]["when"] = {"up": "true"}
        for i, face in enumerate(FACES):
            for match in ("low", "tall") if wall else ("true",):
                suffix = "side_tall" if match == "tall" else "side"
                side = create(suffix, ("template_wall_" if wall else "fence_") + suffix, slot)
                parts.append({"when": {face: match}, "apply": apply(side, y=i * 90, lock=True)})
        item["parent"] = create("inventory", form + "_inventory", slot)
        return {"multipart": parts}, models, item
    if form in ("block", "bricks"):
        options = []
        for i, (texture, weight) in enumerate([(main, 1), *block.alternates]):
            suffix = "alt_" + str(i) if i else ""
            if len(textures) == 1:
                name = create(suffix, "cube_all", {"all": texture})
            else:
                sides = {side: textures.get(side, texture) for side in SIDES}
                name = create(suffix, "cube", {**sides, "particle": texture})
            options.append({**apply(name), "weight": weight})
        variant[""] = options if block.alternates else apply(root)
    elif form == "plant":
        variant[""] = apply(create("", "cross", {"cross": main}))
        item = {"parent": "minecraft:item/generated", "textures": {"layer0": main}}
    elif form == "pillar":
        slots = {"side": tex("side"), "end": tex("end")}
        vertical = create("", "cube_column", slots)
        horizontal = create("horizontal", "cube_column_horizontal", slots)
        variant.update(
            {
                "axis=y": apply(vertical),
                "axis=x": apply(horizontal, x=90, y=90),
                "axis=z": apply(horizontal, x=90),
            }
        )
    elif form == "slab":
        variant["type=bottom"] = apply(create("", "slab", stack))
        variant["type=top"] = apply(create("top", "slab_top", stack))
        variant["type=double"] = apply(create("double", "cube_bottom_top", stack))
    elif form == "pressure_plate":
        variant["powered=false"] = apply(create("", "pressure_plate_up", uniform))
        variant["powered=true"] = apply(create("down", "pressure_plate_down", uniform))
    else:
        exclude = {"waterlogged"}
        if form != "button":
            exclude.add("powered")
        for state in combinations(block.domains, exclude):
            y = FACES.index(state["facing"]) * 90
            top = state.get("half") == "top"
            opened = state.get("open") == "true"
            if form == "stairs":
                shape = state["shape"]
                suffix = "" if shape == "straight" else shape.split("_")[0]
                model = create(suffix, (suffix + "_" if suffix else "") + "stairs", stack)
                y -= 90
                if shape.endswith("left"):
                    y -= 90
                if suffix and top:
                    y += 90
                value = apply(model, x=180 if top else 0, y=y, lock=True)
            elif form == "door":
                leaf = "top" if state["half"] == "upper" else "bottom"
                suffix = leaf + "_" + state["hinge"] + ("_open" if opened else "")
                model = create(suffix, "door_" + suffix, {"top": tex("upper"), "bottom": tex("lower")})
                y -= 90
                if opened:
                    y += -90 if state["hinge"] == "right" else 90
                value = apply(model, y=y)
            elif form == "trapdoor":
                leaf = "open" if opened else state["half"]
                model = create(
                    leaf if leaf != "bottom" else "", "template_orientable_trapdoor_" + leaf, uniform
                )
                flip = 180 if top and opened else 0
                value = apply(model, x=flip, y=y + flip)
            elif form == "fence_gate":
                suffix = ("_wall" if state["in_wall"] == "true" else "") + ("_open" if opened else "")
                model = create(suffix.lstrip("_"), "template_fence_gate" + suffix, uniform)
                value = apply(model, y=y + 180, lock=True)
            elif form == "button":
                pressed = state["powered"] == "true"
                model = create(
                    "pressed" if pressed else "", "button_pressed" if pressed else "button", uniform
                )
                x = {"floor": 0, "wall": 90, "ceiling": 180}[state["face"]]
                value = apply(model, x=x, y=y + (180 if x == 180 else 0), lock=x == 90)
            else:
                raise ValueError(f"Unsupported model {form}")
            variant[selector(state)] = value
        if form == "button":
            item["parent"] = create("inventory", "button_inventory", uniform)
        if form == "door":
            item = {"parent": "minecraft:item/generated", "textures": {"layer0": tex("item")}}
    return {"variants": variant}, models, item
