"""Build a redistributable RGB-only pair and timing fixture from the public crab."""

from __future__ import annotations

import argparse
import base64
import math
from copy import deepcopy
from pathlib import Path

from PIL import Image

from entitystudio import materials
from entitystudio.compiler import png
from entitystudio.distance_review import staging
from entitystudio.schema import encode, read, revision, validate
from entitystudio.skins import FACES

BASE = Path(__file__).resolve().parents[1]


def fixture():
    data = read(BASE / "entities/crystal_crab.json")
    for dest, src, length, markers in (
        ("prism", "tidal_crush", 138, {"scatter": 16, "focus": 74, "lance": 96}),
        ("stunned", "slam", 74, {"pearl_open": 12}),
    ):
        clip = deepcopy(data["clips"][src])
        for frames in clip["tracks"].values():
            for row in frames:
                row[0] = round(row[0] * length / clip["length"])
        clip["length"] = length
        data["clips"][dest] = clip
        data["timelines"][dest] = [dict(tick=t, id=k, action=k, track="marker") for k, t in markers.items()]
    sockets = data["sockets"]
    sockets["throat"] = deepcopy(sockets["mouth"])
    sockets["heart"] = deepcopy(sockets["crystal_core"])
    for i in range(8):
        angle = math.tau * i / 8
        sockets[f"clasp_{i}"] = dict(
            bone="mask", rotate=[0, 0, 0], offset=[10 * math.cos(angle), 4 * math.sin(angle), 4]
        )
    for bone in data["bones"]:
        for box in bone["boxes"]:
            mat = box["material"]
            if mat in ("reef", "jade"):
                u = 0 if mat == "reef" else 32
                box["mapping"] = {
                    "skin": "study",
                    "faces": {side: [u, 0, 32, 32, 0, False] for side in FACES},
                }
    return data


def pair():
    data = fixture()
    result = {}
    recipes = {}
    for version in ("A", "B"):
        image = Image.new("RGBA", (64, 32))
        recipes[version] = {}
        for i, mat in enumerate(("reef", "jade")):
            # Deliberately add noise on a different surface in B. Neither version has to win.
            scatter = (version == "A") == (mat == "reef")
            cfg = materials.parameters(
                "carapace",
                seed=27,
                clusters=38,
                size=1 if scatter else 9,
                perturb=0,
                noise=74 if scatter else 0,
            )
            recipes[version][mat] = cfg
            image.paste(materials.paint((32, 32), cfg), (i * 32, 0))
        image.putpixel((2, 3), (255, 255, 255, 255))
        model = deepcopy(data)
        model["skins"] = {
            "study": {"width": 64, "height": 32, "png": base64.b64encode(png(image)).decode("ascii")}
        }
        validate(model)
        result[version] = model
    return result, recipes


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    models, recipes = pair()
    with staging(args.out) as dest:
        for key, model in models.items():
            (dest / (key + ".json")).write_bytes(encode(model))
            (dest / (key + ".png")).write_bytes(base64.b64decode(model["skins"]["study"]["png"]))
            settings = {
                "sourceRevision": revision(model),
                "recipes": recipes[key],
                "protect": {"colors": ["#ffffff"], "materials": ["pupil"]},
                "window": 8,
            }
            (dest / ("audit-" + key + ".json")).write_bytes(encode(settings))
        (dest / "recipes.json").write_bytes(encode(recipes))
    print(args.out.resolve())


if __name__ == "__main__":
    main()
