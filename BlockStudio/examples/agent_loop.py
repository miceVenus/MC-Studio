"""An end-to-end integration fixture for rendering, locating, patching and comparing two revisions.

From the checkout run python -m examples.agent_loop. Pass --profile for real textures.
The two gauges are independent controls. No game installation or save is required.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from blockstudio import PickMap, Project, Scene, StudioError, compare_views, render
from blockstudio.build import build
from blockstudio.common import dumps, load, require, save
from blockstudio.config import profile


def fixture():
    s = Scene("demo:calibration", (12, 9, 6), origin=(-35, 64, 20), seed=72, title="BlockStudio · 参数校验")
    s.group("base").box((0, 0, 0), (11, 0, 5), "minecraft:polished_deepslate", uid="board")
    for name, x, level, material in (
        ("sample", 2, 3, "minecraft:waxed_cut_copper"),
        ("control", 7, 4, "minecraft:oxidized_cut_copper"),
    ):
        group = s.group(name, (x, 1, 2), params={"level": level})
        group.box((0, 0, 0), (2, {"$expr": "level - 1"}, 1), material, uid="bar")
        group.line(
            (0, {"$param": "level"}, 0), (2, {"$param": "level"}, 0), "minecraft:sea_lantern", uid="tip"
        )
        group.marker("reading", "probe", (1, {"$expr": "level+1"}, 0), facing="south")
    s.camera("calibration", (14, 10, 21), (6, 3.6, 3), ortho_height=11.75)
    return s


def run(root, settings=None, review=False):
    cat, assets = profile(settings)
    strict = bool(settings and cat.blocks)
    root = Path(root)
    require(not root.exists(), "Choose an unused output directory", "output_conflict", path=str(root))
    path = fixture().save(root / "scene.json")
    p = Project(path, catalog=cat, strict=strict)
    old = p.scene
    render(old, root / "before", assets=assets, views=["calibration"], width=960, height=640)
    before = root / "before/calibration.png"
    # In production the agent supplies an observed image pixel. Use a visible
    # test voxel to choose one programmatically across browsers and profiles.
    with PickMap(before) as index:
        pixel = index.project((3, 2, 3))["pixel"]
        hit = index.pick(*pixel)
    node = p.node(hit["node"]["uid"])
    require(hit["node"]["uid"] == "sample/@bar", "Unexpected surface", "fixture")
    change = {"set": {"params.level": 6}}
    draft = p.patch_pixel(before, *pixel, change, dry_run=True)
    require(p.scene is old, "Dry-run made changes", "fixture")
    edit = p.patch_pixel(before, *pixel, change, expect=draft["before"], note="Raise the sample from 3 to 6")
    require(edit["after"] == draft["after"], "Dry run and edit disagree", "fixture")
    try:
        p.patch_pixel(before, *pixel, change, dry_run=True)
    except StudioError as exc:
        if exc.code != "stale_image":
            raise
    else:
        raise StudioError("fixture", "Stale image was accepted")

    def unchanged(scene):
        return {q: c for q, c in scene.grid.items() if c.group != "sample"}

    require(
        unchanged(old) == unchanged(p.scene)
        and old.markers["control/reading"] == p.scene.markers["control/reading"],
        "The control was modified",
        "fixture",
    )
    render(p.scene, root / "after", camera=load(before.with_suffix(".camera.json")), assets=assets)
    after = root / "after/hero.png"
    diff = compare_views(before, after, root / "comparison")
    require(diff["visible_changes"] > 0 and not diff["same_png"], "Change was not visible", "fixture")
    built = build(p.source, root / "build", catalog=cat, strict=strict, assets=assets, review=review)
    result = {
        "ok": True,
        "scene": str(path),
        "pixel": pixel,
        "before": str(before),
        "after": str(after),
        "uid": hit["node"]["uid"],
        "pos": hit["pos"],
        "world": hit["world"],
        "state": hit["state"],
        "changed": edit["delta"]["changed"],
        "marker_changes": edit["delta"]["marker_count"],
        "unchanged_control": True,
        "stale_image_rejected": True,
        "incremental": draft["incremental"],
        "comparison": diff["output"],
        "preview": built["preview"],
        "report": str(root / "report.json"),
    }
    if review:
        result["gallery"] = built["gallery"]
    save(
        result["report"],
        {**result, "hit": hit, "node": node, "patch": edit, "comparison_details": diff, "build": built},
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", "-o", type=Path)
    parser.add_argument("--profile")
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    path = args.out or Path("out/tool-check")
    n = 1
    while args.out is None and path.exists():
        n += 1
        path = Path(f"out/tool-check-{n}")
    print(dumps(run(path, args.profile, args.review), pretty=True))


if __name__ == "__main__":
    main()
