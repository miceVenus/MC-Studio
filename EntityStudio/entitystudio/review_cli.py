"""Agent-facing inspection commands. All capture inputs refer to checked local sources."""

from __future__ import annotations

from pathlib import Path

from . import feedback, geometry, workspace
from .schema import require
from .timeline import schedule

COMMANDS = {
    "bones",
    "timeline",
    "sample",
    "trail",
    "handoff",
    "render",
    "sheet",
    "compare",
    "loop",
    "pick",
    "verify",
}


def register(sub):
    for key, help in (
        ("bones", "Skeleton hierarchy, box indices, socket bindings and track names"),
        ("timeline", "Print ordered combat and presentation cues"),
        ("sample", "Sample positions, axes, velocity and active hit regions"),
        ("trail", "Export a socket trajectory"),
        ("handoff", "Export server timeline, socket frames and signal declarations"),
        ("render", "Render a frame and its pixel-to-cube ID map"),
        ("sheet", "Render key poses, arbitrary ticks, or multiple camera angles"),
        ("compare", "Compare the same scene before and after edits"),
        ("loop", "Record a silent animation as MP4 or looping GIF"),
        ("pick", "Look up a pixel in a rendered image, comparison or sheet"),
        ("verify", "Compare an existing frozen GameBridge actor to the local rig"),
    ):
        p = sub.add_parser(key, help=help)
        if key == "pick":
            p.add_argument("image", type=Path)
            p.add_argument("x", type=int)
            p.add_argument("y", type=int)
            continue
        p.add_argument("id")
        if key == "bones":
            p.add_argument("--bone")
        if key in ("bones", "handoff"):
            if key == "handoff":
                p.add_argument("--out", type=Path)
                p.add_argument("--no-bake", action="store_true")
            continue
        p.add_argument(
            "--clip",
            default="idle" if key in ("render", "sheet", "compare", "loop") else None,
        )
        if key == "verify":
            p.add_argument("--name", default="lab")
            p.add_argument("--actor", required=True)
            p.add_argument("--ticks", type=float, nargs="+")
            p.add_argument("--stage", type=int, choices=[1, 2])
            p.add_argument(
                "--all-clips",
                action="store_true",
                help="Probe all original and retimed poses",
            )
            p.add_argument(
                "--out", type=Path, help="Save the successful JSON result atomically"
            )
            continue
        p.add_argument("--stage", type=int, choices=[1, 2], default=1)
        if key == "timeline":
            continue
        if key in ("sample", "render", "compare"):
            p.add_argument("--tick", type=float, default=0)
        if key in ("sample", "trail"):
            p.add_argument("--origin", nargs=3, type=float, default=[0, 0, 0])
            p.add_argument("--yaw", type=float, default=0)
            p.add_argument("--aim", nargs=3, type=float)
            if key == "trail":
                p.add_argument("--socket", required=True)
                p.add_argument("--start", type=float, default=0)
                p.add_argument("--end", type=float)
                p.add_argument("--step", type=float, default=1)
            else:
                p.add_argument("--socket")
                p.add_argument(
                    "--point",
                    nargs=3,
                    type=float,
                    help="Test a world-space point against all active volumes",
                )
            continue
        p.add_argument("--out", type=Path)
        p.add_argument("--layers", nargs="+", choices=feedback.LAYERS, default=[])
        p.add_argument(
            "--size",
            default={
                "render": "1024x768",
                "sheet": "480x340",
                "compare": "640x480",
                "loop": "800x600",
            }[key],
        )
        p.add_argument("--zoom", type=float, default=1)
        p.add_argument("--socket")
        p.add_argument("--bone")
        p.add_argument("--volume")
        if key == "sheet":
            p.add_argument(
                "--views", choices=feedback.VIEWS, nargs="+", default=["angle"]
            )
            p.add_argument("--ticks", nargs="+", type=float)
            p.add_argument("--all-keys", action="store_true")
            p.add_argument("--cols", type=int, default=3)
        else:
            p.add_argument("--view", choices=feedback.VIEWS, default="angle")
        if key == "compare":
            p.add_argument("--before", help="Previous revision or entity ID")
            p.add_argument("--before-clip")
            p.add_argument("--before-tick", type=float)
        if key == "loop":
            p.add_argument("--fps", type=int, default=20)
            p.add_argument("--repeats", type=int, default=1)


def _client(name):
    from .toolchain import bridge

    return bridge().Bridge(name)


def execute(a):
    op = a.command
    if op == "pick":
        return feedback.pick(a.image, a.x, a.y)
    data = workspace.source(a.id)
    if op == "bones":
        return workspace.skeleton(data, a.bone)
    if op == "handoff":
        from .handoff import export

        return export(data, a.out, bake=not a.no_bake)
    clip = a.clip or data["attack"]["clip"]
    if op == "verify":
        import json

        from .compiler import save_atomic
        from .verify import verify, verify_all

        require(
            not (a.all_clips and (a.clip or a.stage or a.ticks)),
            "Use --all-clips alone or select --clip, --stage and --ticks",
        )
        if a.out:
            require(a.out.suffix.lower() == ".json", "--out must be a JSON file")
        client = _client(a.name)
        result = (
            verify_all(data, client, a.actor)
            if a.all_clips
            else verify(data, client, a.actor, clip, a.ticks, stage=a.stage or 1)
        )
        if a.out and result["ok"]:
            save_atomic(
                a.out,
                json.dumps(
                    result, indent=2, ensure_ascii=False, allow_nan=False
                ).encode(),
            )
        return result
    if op == "timeline":
        return schedule(data, clip, stage=a.stage)
    if op in ("sample", "trail"):
        opts = {"stage": a.stage, "origin": a.origin, "yaw": a.yaw, "aim": a.aim}
        if op == "trail":
            end = (
                schedule(data, clip, stage=a.stage)["length"]
                if a.end is None
                else a.end
            )
            return {
                "clip": clip,
                "socket": a.socket,
                "samples": geometry.trail(
                    data, clip, a.socket, a.start, end, a.step, **opts
                ),
            }
        result = geometry.sample(data, clip, a.tick, **opts)
        if a.socket:
            result["sockets"] = {a.socket: result["sockets"][a.socket]}
        if a.point:
            result["contains"] = {
                k: geometry.contains(s, a.point) for k, s in result["volumes"].items()
            }
        return result
    opts = {
        "out": a.out,
        "stage": a.stage,
        "layers": a.layers,
        "size": a.size,
        "socket": a.socket,
        "volume": a.volume,
        "zoom": a.zoom,
        "bone": a.bone,
    }
    if op == "render":
        return feedback.render(data, clip, a.tick, view=a.view, **opts)
    if op == "loop":
        return feedback.loop(
            data, clip, view=a.view, fps=a.fps, repeats=a.repeats, **opts
        )
    if op == "sheet":
        return feedback.contact(
            data,
            clip,
            views=a.views,
            ticks=a.ticks,
            cols=a.cols,
            all_keys=a.all_keys,
            **opts,
        )
    if op == "compare":
        require(
            a.before or a.before_clip or a.before_tick is not None,
            "Choose a revision, alternate clip or tick",
        )
        return feedback.contact(
            data,
            clip,
            views=[a.view],
            ticks=[a.tick],
            before=feedback.previous(data, a.before) if a.before else data,
            before_clip=a.before_clip,
            before_tick=a.before_tick,
            **opts,
        )
    raise ValueError(op)
