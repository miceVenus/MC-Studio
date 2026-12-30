"""Immutable camera plans and paired material-only comparisons for offline inspection."""

from __future__ import annotations

import base64
import json
import math
import platform
import tempfile
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from PIL import ImageChops
from PIL import __version__ as pillow_version

from . import appearance, feedback, skins, surface
from .compiler import publish_atomic
from .geometry import add
from .joint import SPACE, STILL, JointSampler, reproject
from .review_frames import Renderer, gallery, rgb, sheet
from .schema import encode, number, read, require, revision, validate
from .trace_tracks import RootTrack, fields

DISTANCES = (5, 15, 30, 60)
FORMAT = "entitystudio.distance/1"


@contextmanager
def staging(target):
    dest = Path(target).resolve()
    require(not dest.exists(), f"Choose a new output directory: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".review-") as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        yield stage
        publish_atomic(stage, dest, replace=False)


def environment():
    base = Path(__file__).parent
    digest = sha256()
    for src in sorted(base.iterdir()):
        if src.suffix in (".py", ".js", ".html", ".css"):
            digest.update(src.name.encode() + b"\0" + src.read_bytes())
    return {
        "python": platform.python_version(),
        "pillow": pillow_version,
        "system": platform.system(),
        "componentRevision": digest.hexdigest(),
        "renderer": "offline WebGL2 / SwiftShader",
    }


def with_skin(data, path, skin=None):
    """Accept a content-team base PNG without editing the original source on disk."""
    choices = list(data.get("skins", {}))
    if skin is None and len(choices) == 1:
        skin = choices[0]
    require(skin in choices, "Name the target base skin with plan.skin")
    require(Path(path).stat().st_size <= 18 * 1024 * 1024, "Variant PNG is too large")
    variant = deepcopy(data)
    variant["skins"][skin]["png"] = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return variant


def freeze(a, b, skin=None):
    """Allow one base PNG's RGB to change. Source order also affects atlas packing."""
    validate(b)
    if a == b:
        return {"status": "identical", "skin": skin}
    require(a["id"] == b["id"], "Entity ID mismatch")
    choices = list(a.get("skins", {}))
    if skin is None and len(choices) == 1:
        skin = choices[0]
    require(skin in choices and skin in b.get("skins", {}), "Name a shared base skin with plan.skin")
    trial = deepcopy(b)
    before = a["skins"][skin]["png"]
    after = trial["skins"][skin]["png"]
    trial["skins"][skin]["png"] = before
    require(
        trial == a,
        "Frozen field changed outside skins." + skin + ".png (UV, glow, model, clips, palette or logic)",
    )
    left, right = skins.image(before), skins.image(after)
    require(left.size == right.size, "Skin dimensions changed")
    require(left.getchannel("A").tobytes() == right.getchannel("A").tobytes(), "Alpha changed")
    return {
        "status": "RGB_only",
        "skin": skin,
        "sourceSize": left.size,
        "changedBounds": ImageChops.difference(left.convert("RGB"), right.convert("RGB")).getbbox(),
    }


def plan_for(data, spec=None):
    opts = deepcopy({} if spec is None else spec)
    fields(
        opts,
        "format clips eyeHeight targetHeight azimuth fov size patch seed skin lighting lod protect watch movement identity bones sockets arena",
        "distance plan",
    )
    defaults = dict(
        format=FORMAT,
        eyeHeight=1.62,
        targetHeight=opts.get("eyeHeight", 1.62),
        azimuth=0,
        fov=70,
        size="960x540",
        patch=4,
        seed=0,
        lighting="day",
        lod="full",
        watch={},
        movement={},
        protect={},
    )
    cfg = {**defaults, **opts}
    require(cfg["format"] == FORMAT, "Unsupported distance plan")
    feedback.parse_size(cfg["size"])
    number(cfg["eyeHeight"], -128, 128, "eyeHeight")
    number(cfg["targetHeight"], -128, 128, "targetHeight")
    number(cfg["azimuth"], -360, 360, "azimuth")
    number(cfg["fov"], 1, 179, "fov")
    number(cfg["seed"], -(2**63) if "arena" in cfg else 0, 2**63 - 1, "seed", integer=True)
    number(cfg["patch"], 1, 64, "patch", integer=True)
    require(cfg["lighting"] in ("day", "night"), "Expected day or night")
    require(
        cfg["lod"] in ("full", "auto") or isinstance(cfg["lod"], dict),
        "Expected full, auto or compiler LOD configuration",
    )
    if "skin" in cfg:
        require(cfg["skin"] in data.get("skins", {}), "Unknown plan skin")
    bones = {b["name"] for b in data["bones"]}
    for label, names in cfg["watch"].items():
        require(isinstance(names, list) and names and set(names) <= bones, "Unknown watch bone in " + label)
    clips = cfg.setdefault("clips", {k: "keys" for k in data["clips"]})
    require(
        isinstance(clips, dict) and clips and clips.keys() <= data["clips"].keys(), "Missing or unknown clips"
    )
    require(cfg["movement"].keys() <= clips.keys(), "Unknown movement clip")
    for clip, seq in clips.items():
        length = data["clips"][clip]["length"]
        if seq == "all":
            seq = list(range(length + 1))
        elif seq == "keys":
            seq = sorted(
                {
                    min(length, max(0, t + d))
                    for t in feedback.keyframes(data, clip, all_keys=True)
                    for d in (-1, 0, 1)
                }
            )
        require(isinstance(seq, list) and seq, "Supply ascending ticks or all/keys for " + clip)
        for t in seq:
            number(t, 0, length, "tick in " + clip)
        require(seq == sorted(set(seq)), "Distance ticks must increase strictly")
        clips[clip] = seq
        RootTrack(cfg["movement"].get(clip, STILL), length)
    require(sum(map(len, clips.values())) <= 12001, "Split this batch into smaller plans")
    return cfg


def cameras(cfg, origin, yaw):
    if "arena" in cfg:
        return {
            row["distance"]: {"eye": row["eye"], "target": row["target"], "fov": row["camera"]["fov"]}
            for row in cfg["arena"]["placement"]["cameras"]
        }
    angle = math.radians(cfg["azimuth"] - yaw)
    return {
        n: {
            "eye": add(origin, [n * math.sin(angle), cfg["eyeHeight"], n * math.cos(angle)]),
            "target": add(origin, [0, cfg["targetHeight"], 0]),
            "fov": cfg["fov"],
        }
        for n in DISTANCES
    }


def _sample(renderers, clip, seq, sampler, cfg, mask, work, report, baseline):
    size = feedback.parse_size(cfg["size"])
    cameras_ = cameras(cfg, *sampler.track.at(0)[:2])
    starts = [start for start, name, _ in sampler.segments if name == clip]
    require(len(starts) == 1, "Distance review requires a unique segment for " + clip)
    previous = {}
    noise = {}
    for index, t in enumerate(seq):
        stem = f"{clip}-{index:05d}"
        key = stem + ".sheet.png"
        tiles = []
        shared = sampler.sample(starts[0] + t)
        require(shared["clip"] == clip, "Clip endpoint belongs to the next segment")
        (work / (stem + ".pose.json")).write_bytes(encode(shared))
        for distance, camera in cameras_.items():
            prefix = f"{stem}-{distance:02d}"
            pose = reproject(shared, camera, size)
            row = {
                "clip": clip,
                "tick": t,
                "skillTick": pose["skillTick"],
                "poseTick": pose["poseTick"],
                "partial": pose["partial"],
                "distance": distance,
                "pose": stem + ".pose.json",
                "view": pose["view"],
                "sheet": key,
                "versions": {},
            }
            images = {}
            anchor = renderers["A"]
            for version, r in renderers.items():
                name = prefix + "-" + version
                out, image, ids, uv = r.capture(pose, name, version)
                if version == "A":
                    id_a, uv_a = ids, uv
                    if baseline is not None:
                        require(baseline[clip, t, distance] == out["hash"], f"Baseline A changed at {name}")
                    if index < 2:
                        repeat = r.repeat(pose)
                        repeat_file = prefix + "-AA.png"
                        (work / repeat_file).write_bytes(repeat)
                        row["AA"] = appearance.difference(
                            image, rgb(repeat), work / (prefix + "-AA.diff.png")
                        )
                        row["AA"]["repeat"] = repeat_file
                        noise[distance] = max(noise.get(distance, 0), row["AA"]["maxChannel"] * 2)
                else:
                    require(
                        not ImageChops.difference(ids, id_a).getbbox()
                        and not ImageChops.difference(uv, uv_a).getbbox(),
                        "Unmatched face or UV buffers at " + name,
                    )
                    require(out["lod"] == row["versions"]["A"]["lod"], "LOD mismatch")
                cov, bins = appearance.coverage(
                    image, ids, uv, r.faces, anchor.pixels, mask, cfg["patch"], cfg["watch"]
                )
                cov["cropped"] = cov["edgeContact"]
                if distance == 5 and (cov["cropped"] or cov["offscreenOrHidden"]):
                    out["overview"] = r.overview(pose, name)
                info = appearance.temporal(previous.get((distance, version)), bins, r.faces, t)
                previous[distance, version] = (t, bins)
                tiles.append((version, distance, image, cov["cropped"]))
                row["versions"][version] = {**out, "coverage": cov, "temporal": info}
                images[version] = image
            if "B" in images:
                row["diff"] = appearance.difference(images["A"], images["B"], work / (prefix + ".diff.png"))
                row["comparison"] = appearance.compare(
                    row["versions"]["A"], row["versions"]["B"], noise.get(distance)
                )
            report["frames"].append(row)
        tiles.sort(key=lambda item: (item[0], item[1]))
        sheet(tiles, clip, t, work / key)


def run(data, dest, *, plan=None, variant=None, baseline=None, recipes=None, command=None):
    validate(data)
    prior = None
    if baseline is not None:
        require(plan is None, "Use a plan or a baseline, not both")
        plan = read(Path(baseline) / "plan.json")
        old = json.loads((Path(baseline) / "index.json").read_bytes())
        require(
            old["planRevision"] == revision(plan) and old["sources"]["A"] == revision(data),
            "Baseline plan or model revision changed",
        )
        prior = {(r["clip"], r["tick"], r["distance"]): r["versions"]["A"]["hash"] for r in old["frames"]}
    cfg = plan_for(data, plan)
    joint = None
    if "arena" in cfg:
        from .arena_link import material_sampler

        joint = material_sampler(data, cfg)
    sources = {"A": data}
    guard = {"status": "A_only"}
    if variant is not None:
        if isinstance(variant, Path):
            variant = with_skin(data, variant, cfg.get("skin"))
        guard = freeze(data, variant, cfg.get("skin"))
        sources["B"] = variant
    revisions = {k: revision(v) for k, v in sources.items()}
    perf = cfg["lod"]
    perf = None if perf == "full" else True if perf == "auto" else perf
    mask = surface.Protection(data, cfg["protect"])
    if recipes is not None:
        fields(recipes, "A B", "version recipes")
    report = {
        "format": FORMAT,
        "entity": data["id"],
        "plan": "plan.json",
        "planRevision": revision(cfg),
        "sources": revisions,
        "space": SPACE,
        "environment": environment(),
        "command": command,
        "distances": DISTANCES,
        "guard": guard,
        "frames": [],
        "baselineReplay": prior is not None,
        "evidence": {
            "offline": "passed",
            "game": "untested",
            "damage": "untested",
            "readability": "requires_review",
            "metric": "mean absolute luma change on common visible face UV patches, lighting included",
        },
    }
    with staging(dest) as work, feedback.scenes(*sources.values(), performance=perf) as pages:
        report["environment"]["browser"] = next(iter(pages.values())).context.browser.version
        renderers = {
            k: Renderer(
                pages[revisions[k]],
                work,
                v,
                performance=perf,
                lighting=cfg["lighting"],
                recipes=(recipes or {}).get(k),
            )
            for k, v in sources.items()
        }
        for clip, seq in cfg["clips"].items():
            inputs = {k: cfg[k] for k in ("identity", "bones", "sockets") if k in cfg}
            sampler = joint or JointSampler(
                data, {"segments": [{"clip": clip}], "movement": cfg["movement"].get(clip, STILL), **inputs}
            )
            _sample(renderers, clip, seq, sampler, cfg, mask, work, report, prior)
        report["summary"] = appearance.summarize(report["frames"])
        report["summary"]["aaMaxChannel"] = max(r["AA"]["maxChannel"] for r in report["frames"] if "AA" in r)
        gallery(work, report)
        (work / "plan.json").write_bytes(encode(cfg))
        (work / "index.json").write_bytes(encode(report))
        (work / "summary.json").write_bytes(encode(report["summary"]))
    return report


def joint_review(data, plan, ticks, dest, *, capture=None, size="960x540", images=False, command=None):
    sampler = JointSampler(data, plan, capture=capture)
    result = sampler.batch(ticks, size=feedback.parse_size(size))
    result.update(command=command, environment=environment())
    with staging(dest) as work:
        if images:
            require("camera" in plan, "Set a world camera to render a joint preview")
            with feedback.scenes(data) as pages:
                renderer = Renderer(pages[sampler.source], work, data)
                for i, frame in enumerate(result["frames"]):
                    frame["files"] = renderer.capture(frame, f"joint-{i:05d}", "A", labels=True)[0]
        (work / "plan.json").write_bytes(encode(plan))
        (work / "index.json").write_bytes(encode(result))
    return result
