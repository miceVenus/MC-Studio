"""Exercise the importers on self-authored crystal crab data in an isolated workspace.

Run with the toolkit Python. It never reads a modpack or registers another entity in the main project.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "GameBridge"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio import gecko, imports, parts, workspace
from entitystudio.assets import scan
from entitystudio.compiler import compile_one, save_atomic
from entitystudio.pose import add, bounds
from entitystudio.schema import encode, revision

PROJECT = Path(__file__).resolve().parents[1]

MODEL = "assets/tide/geo/crab.geo.json"
ANIM = "assets/tide/animations/crab.animation.json"
SKIN = "assets/tide/textures/entity/crab.png"
GLOW = "assets/tide/textures/entity/crab_glow.png"


def fixture(source):
    """Generate Bedrock/GeckoLib input from this project's own cuboids and atlas."""
    _, rig, files = compile_one(source)
    bones = []
    pivots = {}
    for bone in rig["bones"]:
        pivot = add(pivots.get(bone["parent"], [0] * 3), bone["pivot"])
        pivots[bone["name"]] = pivot
        item = {
            "name": bone["name"],
            "pivot": gecko.point(pivot),
            "rotation": gecko.angle(bone["rotate"]),
            "cubes": [],
        }
        if bone["parent"]:
            item["parent"] = bone["parent"]
        for cube in bone["boxes"]:
            center = gecko.point(add(pivot, cube["center"]))
            origin = [round(x - size * 0.5, 7) for x, size in zip(center, cube["size"], strict=True)]
            item["cubes"].append({"origin": origin, "size": cube["size"], "uv": cube["uv"]})
        for key, s in source["sockets"].items():
            if s["bone"] == bone["name"]:
                item.setdefault("locators", {})[key] = {
                    "offset": gecko.point(add(pivot, s["offset"])),
                    "rotation": gecko.angle(s["rotate"]),
                }
        bones.append(item)
    geometry = {
        "format_version": "1.12.0",
        "minecraft:geometry": [
            {
                "description": {
                    "identifier": "geometry.crab",
                    "texture_width": rig["atlas"],
                    "texture_height": rig["atlas"],
                },
                "bones": bones,
            }
        ],
    }
    old = gecko.to_animation(source, "idle", {k: k for k in pivots})
    anim = {"format_version": "1.8.0", "animations": {"animation.crab.idle": old}}
    base = "assets/entitystudio/textures/entity/crystal_crab"
    return {
        MODEL: encode(geometry),
        ANIM: encode(anim),
        SKIN: files[base + ".png"],
        GLOW: files[base + "_glow.png"],
    }


def java_fixture(tex):
    code = """import net.minecraft.client.model.geom.PartPose;
import net.minecraft.client.model.geom.builders.*;
public class ClawModel {
    public static LayerDefinition createBodyLayer() {
        MeshDefinition mesh = new MeshDefinition();
        PartDefinition root = mesh.getRoot();
        PartDefinition claw = root.addOrReplaceChild("claw_right", CubeListBuilder.create()
          .texOffs(331,86).addBox(-8.0F,-8.0F,-7.0F,16.0F,16.0F,12.0F,new CubeDeformation(0.0F))
          .texOffs(259,151).mirror().addBox(-6F,-8F,-17F,12F,6F,10F,CubeDeformation.NONE).mirror(false),
          PartPose.offsetAndRotation(0.0F, 12.0F, 0.0F, 0.174533F, 0.139626F, 0.0F));
        claw.addOrReplaceChild("pincer_right",CubeListBuilder.create().texOffs(363,202)
          .addBox(-4.0F,-2.0F,-8.0F,8F,3F,3F,new CubeDeformation(0.125F)),
          PartPose.offset(0F,4F,-6F));
        return LayerDefinition.create(mesh, 512, 512);
    }
}
"""
    return {"ClawModel.java": code.encode(), "claw.png": tex}


def write_bundle(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as jar:
        for name, value in files.items():
            jar.writestr(name, value)
    return path


def build_class(root, files):
    from entitystudio.toolchain import jdk

    jar = next((PROJECT / "runtime/build/moddev/artifacts").glob("*-merged.jar"))
    src = root / "ClawModel.java"
    save_atomic(src, files["ClawModel.java"])
    javac = jdk() / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    subprocess.run(
        [str(javac), "-proc:none", "-nowarn", "-classpath", str(jar), "-d", str(root), str(src)],
        check=True,
        timeout=45,
    )
    return {"ClawModel.class": (root / "ClawModel.class").read_bytes(), "claw.png": files["claw.png"]}


def run(root, compiled=False, render=False):
    source = workspace.source("crystal_crab")
    raw = fixture(source)
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    original = os.environ.get("ENTITYSTUDIO_HOME")
    os.environ["ENTITYSTUDIO_HOME"] = str(root)
    try:
        jar = write_bundle(root / "crab-fixture.jar", raw)
        assert scan(jar)["models"][0]["animation"] == ANIM
        info = imports.create(jar, "specimen", strict=True)
        imported = workspace.source("specimen")
        assert bounds(source) == bounds(imported)
        assert imported["sockets"] == source["sockets"]
        for tick in range(source["clips"]["idle"]["length"] + 1):
            assert bounds(source, "idle", tick) == bounds(imported, "idle", tick)
        base = copy.deepcopy(imported)
        clip = source["clips"]["tidal_crush"]
        imports.append_clip("specimen", info["revision"], "tidal_crush", clip)
        imported = workspace.source("specimen")
        assert imported["bones"] == base["bones"] and imported["clips"]["idle"] == base["clips"]["idle"]
        added = "animation.crab.tidal_crush"
        result = imports.export_gecko(imported, {"tidal_crush": added})
        with zipfile.ZipFile(result["archive"]) as archive:
            for key in (MODEL, SKIN, GLOW):
                assert archive.read(key) == raw[key]
            anim = json.loads(archive.read(ANIM))["animations"]
            assert anim["animation.crab.idle"] == json.loads(raw[ANIM])["animations"]["animation.crab.idle"]
            assert added in anim
        second = imports.load(result["archive"], "roundtrip", strict=True)
        for tick in range(41):
            assert bounds(second, "tidal_crush", tick) == bounds(source, "tidal_crush", tick)
        part = parts.extract(imported, "claw_right")
        stage = workspace.starter("component_test")
        joined, attach = parts.attach(stage, part, "core", prefix="reef_", pivot=[-13, 4, 0], new_clips=True)
        compile_one(joined)
        assert len(joined["bones"]) == len(stage["bones"]) + 2
        assert joined["clips"]["idle"]["tracks"]["reef_pincer_right"][-1][0] == 36
        assert stage["attack"] == joined["attack"] and stage["behavior"] == joined["behavior"]
        java = java_fixture(raw[SKIN])
        model = imports.load(write_bundle(root / "claw-source.zip", java), "java_part")
        compile_one(model)
        assert len(model["bones"]) == 2 and model["bones"][1]["boxes"][0]["size"] == [8.25, 3.25, 3.25]
        if compiled:
            binary = build_class(root, java)
            other = imports.load(write_bundle(root / "claw-bytecode.jar", binary), "bytecode")
            compile_one(other)
            assert other["bones"] == model["bones"]
        audit = {
            "ok": True,
            "input": info,
            "archive": result,
            "geometrySHA256": hashlib.sha256(raw[MODEL]).hexdigest(),
            "originalGeometryAndTexturesByteIdentical": True,
            "originalAnimationUnchanged": True,
            "roundTripPoses": 41,
            "attachment": attach,
            "javaBones": len(model["bones"]),
            "classVerified": compiled,
        }
        if render:
            from PIL import Image, ImageChops

            from entitystudio.feedback import contact

            audit["comparison"] = contact(
                second,
                "tidal_crush",
                ticks=[24],
                views=["angle"],
                before=source,
                out=root / "roundtrip.png",
                size="640x480",
            )
            with Image.open(root / "roundtrip.png") as merged:
                diff = ImageChops.difference(merged.crop((8, 8, 648, 488)), merged.crop((656, 8, 1296, 488)))
                audit["comparison"]["differentPixels"] = sum(
                    n for n, rgb in diff.getcolors(640 * 480) if rgb != (0, 0, 0)
                )
                assert not diff.getbbox(), "Unexpected rendering difference after scene round trip"
        save_atomic(root / "checks.json", json.dumps(audit, indent=2, ensure_ascii=False).encode())
        return audit
    finally:
        if original is None:
            os.environ.pop("ENTITYSTUDIO_HOME", None)
        else:
            os.environ["ENTITYSTUDIO_HOME"] = original
        assert revision(workspace.source("crystal_crab")) == revision(source)


if __name__ == "__main__":
    opt = argparse.ArgumentParser()
    opt.add_argument(
        "--compiled", action="store_true", help="Compile only the bundled test sample using JDK 21"
    )
    opt.add_argument("--render", action="store_true")
    opt.add_argument("--out", type=Path)
    args = opt.parse_args()
    if args.out:
        print(json.dumps(run(args.out, args.compiled, args.render), ensure_ascii=False))
    else:
        with tempfile.TemporaryDirectory() as folder:
            result = run(folder, args.compiled, args.render)
            print({k: result[k] for k in ("ok", "roundTripPoses", "javaBones", "classVerified")})
