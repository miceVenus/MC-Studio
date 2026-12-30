"""Command adapters for local texture authoring and read-only scene inspection."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from . import distance_review, material_audit, workspace
from .joint import JointSampler
from .schema import encode, read, require, revision
from .trace_tracks import fields

COMMANDS = {
    "arena-handoff": "Align WorldStudio cameras, an MC Studio schedule and actual draw submissions",
    "distance-review": "Inspect locked 5/15/30/60 block shots and compare a base RGB variant",
    "joint-pose": "Sample bones, sockets, markers and optional cast observations on a shared clock",
    "material-audit": "Measure unique UV islands and rank high-frequency windows",
    "material-samples": "Write five versioned swatches and four synthetic controls",
}


def register(sub):
    for name, help_text in COMMANDS.items():
        parser = sub.add_parser(name, help=help_text)
        parser.add_argument(
            "--out", type=Path, required=True, help="New directory for the receipt and artifacts"
        )
        if name == "material-samples":
            continue
        parser.add_argument("id", nargs="?", help="Workspace entity, or supply --source")
        parser.add_argument("--source", type=Path, help="Portable entitystudio/1 JSON")
        if name == "arena-handoff":
            parser.add_argument(
                "--arena", type=Path, required=True, help="WorldStudio placement and report directory"
            )
            parser.add_argument(
                "--schedule", type=Path, required=True, help="Resolved mcstudio.schedule/1 JSON"
            )
            parser.add_argument(
                "--plan", type=Path, required=True, help="Pose bindings, mouth socket and shot selection"
            )
            parser.add_argument("--variant", type=Path, help="Optional B entity JSON or base color PNG")
            parser.add_argument("--recipes", type=Path, help="A and B authoring metadata")
            parser.add_argument("--poses-only", action="store_true", help="No rendering or material scores")
            parser.add_argument("--readback", type=Path, help="Cast-scoped client draw observations")
        elif name == "material-audit":
            parser.add_argument("--settings", type=Path, help="Optional window, protect and recipes JSON")
        elif name == "distance-review":
            g = parser.add_mutually_exclusive_group()
            g.add_argument("--plan", type=Path)
            g.add_argument("--baseline", type=Path, help="Replay an earlier plan and check A hashes")
            parser.add_argument(
                "--variant", type=Path, help="B source JSON or base PNG, only base RGB may change"
            )
            parser.add_argument("--recipes", type=Path, help="Authoring metadata by version and material")
        else:
            parser.add_argument("--plan", type=Path, required=True)
            parser.add_argument(
                "--ticks", nargs="+", type=float, help="Ordered list of independent skill ticks"
            )
            parser.add_argument("--range", dest="span", help="Inclusive start:stop:step")
            parser.add_argument("--around", action="store_true", help="Also sample all events with neighbors")
            parser.add_argument("--capture", type=Path, help="Clock envelope around a Combat Trace input")
            parser.add_argument("--images", action="store_true")
            parser.add_argument("--size", default="960x540")


def _ticks(a, sampler):
    ticks = list(a.ticks or [])
    if a.span:
        start, end, step = map(Decimal, a.span.split(":"))
        require(
            0 <= start <= end <= sampler.length and step > 0 and (end - start) / step <= 12000,
            "Invalid tick range",
        )
        ticks.extend(float(start + i * step) for i in range(int((end - start) / step) + 1))
    if a.around:
        ticks.extend(
            sorted(
                {
                    e["tick"] + i
                    for e in sampler.timeline
                    for i in (-1, 0, 1)
                    if 0 <= e["tick"] + i <= sampler.length
                }
            )
        )
    return list(dict.fromkeys(ticks)) or [0]


def execute(a, argv):
    command = ["entitystudio", *(argv if argv is not None else sys.argv[1:])]
    path = a.out.resolve()
    if a.command == "material-samples":
        with distance_review.staging(path) as work:
            report = material_audit.samples(work)
            report.update(command=command, environment=distance_review.environment())
            (work / "samples.json").write_bytes(encode(report))
        return {"samples": str(path / "samples.json"), "swatches": str(path / "swatches.png")}
    require(bool(a.id or a.source), "Supply an entity ID or --source")
    data = read(a.source) if a.source else workspace.source(a.id)
    if a.id:
        require(data["id"] == "entitystudio:" + a.id.removeprefix("entitystudio:"), "Source id mismatch")
    if a.command == "arena-handoff":
        from .arena_link import handoff

        return handoff(data, a, command)
    if a.command == "material-audit":
        opts = read(a.settings) if a.settings else {}
        fields(opts, "window protect recipes sourceRevision", "audit settings")
        if "sourceRevision" in opts:
            require(opts.pop("sourceRevision") == revision(data), "Audit recipe source revision mismatch")
        with distance_review.staging(path) as work:
            report = material_audit.audit(data, work, **opts)
            report.update(command=command, environment=distance_review.environment())
            (work / "audit.json").write_bytes(encode(report))
        return {
            "audit": str(path / "audit.json"),
            "revision": report["revision"],
            "priority": report["priority"][:4],
        }
    plan = read(a.plan) if a.plan else None
    if a.command == "joint-pose":
        ticks = _ticks(a, JointSampler(data, plan))
        report = distance_review.joint_review(
            data,
            plan,
            ticks,
            path,
            size=a.size,
            images=a.images,
            capture=read(a.capture) if a.capture else None,
            command=command,
        )
        result = {"evidence": report["evidence"], "revision": report["revision"]}
    else:
        variant = a.variant
        if variant and variant.suffix.lower() != ".png":
            variant = read(variant)
        report = distance_review.run(
            data,
            path,
            plan=plan,
            baseline=a.baseline,
            variant=variant,
            recipes=read(a.recipes) if a.recipes else None,
            command=command,
        )
        result = {
            "summary": str(path / "summary.json"),
            "viewer": str(path / "index.html"),
            "sources": report["sources"],
            "aaMaxChannel": report["summary"]["aaMaxChannel"],
            "priority": report["summary"]["priority"][:3],
            "counterexamples": report["summary"]["B_higher"][:2],
        }
    return {"index": str(path / "index.json"), "frames": len(report["frames"]), **result}
