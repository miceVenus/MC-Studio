"""BattleStudio barrage commands. No bridge is opened outside the explicit vanilla probe."""

from pathlib import Path

from . import spec
from .ballistics import BEHAVIORS, LIMITS
from .barrage import Plan, bind_times
from .barrage_adapter import schedule, source
from .barrage_evidence import synthetic_capture
from .barrage_run import _camera, inputs, load_capture, read_events, regress
from .barrage_view import boundary, camera_layers
from .replay import canonical


def register(commands):
    p = commands.add_parser(
        "barrage", help="Compile, inspect and regress a cast with no per-projectile entities"
    )
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("schema", help="List units, limits and observation channels")
    take = sub.add_parser("take", help="Read one published GameBridge combat scene without starting a world")
    take.add_argument("suite", type=Path)
    take.add_argument("recording", type=Path)
    take.add_argument("--scene", choices=("T1", "T2", "T3", "T4", "T5-before", "T5-after"), default="T1")
    take.add_argument("--out", type=Path)
    for op in ("compile", "sample", "joint", "template", "regress", "vanilla"):
        cmd = sub.add_parser(op)
        cmd.add_argument("suite", type=Path)
        if op != "vanilla":
            clock = cmd.add_mutually_exclusive_group()
            clock.add_argument("--fire", type=int)
            clock.add_argument("--clock", type=Path, help="Shared event map or mcstudio.schedule/1")
            cmd.add_argument(
                "--event-map", type=Path, help="Import named times only, preserving the local cast identity"
            )
        if op == "regress":
            cmd.add_argument("--only", action="append")
            cmd.add_argument("--out", type=Path)
            cmd.add_argument("--capture", action="append", type=Path, default=[])
            cmd.add_argument("--events", type=Path, help="Explicitly correlated GameBridge events.jsonl")
            cmd.add_argument("--counterexamples", action="store_true")
            cmd.add_argument("--geometry", type=Path, help="Vanilla calibration JSON for this exact revision")
        else:
            cmd.add_argument(
                "--output", type=Path, help="Create a new JSON artifact instead of printing all data"
            )
            if op == "vanilla":
                cmd.add_argument("--no-build", action="store_true")
                cmd.add_argument(
                    "--strafe",
                    action="store_true",
                    help="Measure real survival-player movement against the vanilla probe",
                )
            else:
                cmd.add_argument("--case")
                cmd.add_argument("--variant", default="base")
        if op == "sample":
            cmd.add_argument("--ticks", nargs="+", help="Cast ticks, separated by spaces or commas")
            cmd.add_argument(
                "--camera",
                type=Path,
                help="Optional fixed worldEye / yaw / pitch / fov / width / height camera",
            )


def run(args):
    if args.action == "take":
        from . import barrage_take

        return barrage_take.run(args)
    if args.action == "schema":
        return dict(
            ok=True,
            format="battlestudio/1",
            entry="barrage",
            units=dict(
                time="tick", distance="block", speed="block/tick", angle="degrees", interval="[start,end)"
            ),
            kinds=["fan", "ring", "spiral"],
            motion=BEHAVIORS,
            limits=LIMITS,
            capture="mcstudio.capture/1",
            observation="battle",
            channels=["case", "variant", "targetUUID", "feet", "visual", "laser", "frameMs", "networkBytes"],
            examples=[
                "BattleStudio/scenarios/refraction.json"
                if Path("BattleStudio/scenarios/refraction.json").is_file()
                else "scenarios/refraction.json"
            ],
        )
    raw = spec.load(args.suite)
    fire = getattr(args, "fire", None)
    clock = spec.load(args.clock) if getattr(args, "clock", None) else None
    if getattr(args, "event_map", None):
        clock = bind_times(clock, spec.load(args.event_map))
    if args.action == "regress":
        assets = {}
        payload = inputs(
            raw,
            only=args.only,
            fire=fire,
            clock=clock,
            captures=[load_capture(p, assets) for p in args.capture],
            events=read_events(args.events),
            geometry=spec.load(args.geometry) if args.geometry else None,
            faults=args.counterexamples,
        )
        return regress(payload, args.out or args.suite.resolve().parents[1] / "out", assets)
    if args.output:
        spec.require(not args.output.exists(), "Choose a new output file")
    plan = Plan(raw, fire=fire, clock=clock)
    if args.action == "vanilla":
        from .barrage_probe import calibrate

        result = calibrate(plan, no_build=args.no_build, strafe=args.strafe)
    else:
        key = args.case or next(iter(plan.runs))[0]
        tr = plan.trial(key, args.variant)
        if args.action == "compile":
            result = schedule(tr)
        elif args.action == "joint":
            result = source(tr)
        elif args.action == "template":
            result = synthetic_capture(tr)
        else:
            camera = _camera({"camera": spec.load(args.camera)}) if args.camera else None
            if args.ticks:
                ticks = [float(t) for group in args.ticks for t in group.split(",")]
            else:
                ticks = plan.recipe.get("sampleTicks", [plan.times["fire"]])
            spec.require(1 <= len(ticks) <= 2048, "Supply 1..2048 sample ticks")
            frames = []
            for t in ticks:
                frame = tr.at(t)
                frame["layers"] = camera_layers(tr, frame, camera)
                frames.append(frame)
            result = dict(
                format="battlestudio.samples/1",
                revision=plan.revision,
                case=key,
                variant=args.variant,
                instance=plan.recipe["instance"],
                skill=plan.recipe["skill"],
                boundary=boundary(tr),
                frames=frames,
            )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as stream:
            stream.write(canonical(result))
        return dict(
            ok=result.get("ok", True),
            output=str(args.output.resolve()),
            revision=plan.revision,
            format=result["format"],
            checks=result.get("checks"),
        )
    return dict(ok=True, **result) if "ok" not in result else result
