"""Shared GameBridge and BattleStudio dimension experiments. No script evaluation."""

from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import uuid
from pathlib import Path

from .client import Bridge, BridgeError, read, write
from .operations import check_fields
from .plans import (
    DIRECT,
    ID,
    LABEL,
    OPS,
    READS,
    SPECIAL,
    field,
    load_document,
    load_plan,
    need,
    step_options,
    valid_pos,
    validate,
    validate_wait,
)

# Preserve the original public validation API for experiment clients.
__all__ = [
    "DIRECT",
    "ID",
    "LABEL",
    "OPS",
    "READS",
    "SPECIAL",
    "Experiment",
    "execute",
    "field",
    "load_document",
    "load_plan",
    "need",
    "recording",
    "replay",
    "signature",
    "valid_pos",
    "validate",
    "validate_wait",
    "wait_until",
]


def wait_until(b, field_path, value, timeout, interval, op, args, compare):
    validate_wait(op, args, compare, timeout, interval)
    elapsed = 0
    while True:
        doc = b.call(op, **args)
        try:
            actual = field(doc, field_path)
            if OPS[compare](actual, value):
                return {
                    "matched": True,
                    "actual": actual,
                    "ticks": elapsed,
                    "field": field_path,
                }
        except (IndexError, KeyError):
            actual = "<missing>"
        if elapsed == timeout:
            raise BridgeError(
                f"Timeout at {elapsed} ticks. {op}.{field_path} expected {compare} {value!r}, got {actual!r}"
            )
        size = min(timeout - elapsed, interval)
        b.step(size)
        elapsed += size


def signature(b):
    status = b.call("status")
    return {
        "dimension": status["dimension"],
        "seed": status["seedText"],
        "mods": b.meta["mods"],
        "origin": status["origin"],
    }


@contextlib.contextmanager
def recording(b, path):
    path = Path(path)
    need(not path.exists() and b._recording is None, "Use an unused recording path")
    env = signature(b)
    b._recording = []
    try:
        yield
        doc = {
            "format": "gamebridge.inputs/1",
            "environment": env,
            "commands": b._recording,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        write(path, doc)
    finally:
        b._recording = None


def replay(b, path):
    data = read(Path(path))
    need(
        data.get("format") == "gamebridge.inputs/1"
        and data.get("environment") == signature(b),
        "Input environment changed. Restore dimension, seed, origin and runtime JARs.",
    )
    cmds = data["commands"]
    need(isinstance(cmds, list) and len(cmds) <= 4096, "Invalid input count")
    for item in cmds:
        need(
            item.get("op") in ("input", "step"),
            "Only input and step events can be replayed",
        )
        need(not item.get("background"), "Replay requires synchronous steps")
        check_fields(item["op"], {k: v for k, v in item.items() if k != "op"})
    try:
        outputs = []
        for row in cmds:
            result = b.call(row["op"], **{k: v for k, v in row.items() if k != "op"})
            outputs.append(result)
            if result.get("ok") is False:
                return {"ok": False, "outputs": outputs, "failedIndex": len(outputs) - 1}
        return {"ok": True, "outputs": outputs}
    finally:
        b.call("input", action="clear")


class Experiment:
    def __init__(self, bridge, plan, out):
        self.b = bridge
        self.plan = plan
        self.out = out
        self.tracing = None
        self.report = {
            "format": "gamebridge.result/1",
            "ok": False,
            "name": plan.get("name", "Experiment"),
            "steps": [],
            "checks": [],
            "images": [],
            "sessions": [],
            "traces": [],
        }
        self.cursors = {}
        self.bindings = {}
        self.marks = {}
        self.index = -1

    def session(self):
        status = self.b.call("status")
        need(
            status["profile"] == "minimal" and status["level"].startswith("GB_"),
            "Requires an isolated GameBridge session",
        )
        need(not status.get("activeStep"), "Finish the active step before starting an experiment")
        need(
            not (self.b.last_receipt or {}).get("traceId"),
            "Stop the current trace before starting an experiment",
        )
        if "seed" in self.plan:
            need(str(self.plan["seed"]) == status["seedText"], "Unexpected lab seed")
        if "audio" in self.plan:
            need(
                self.plan["audio"] == status["audio"],
                "Start the lab with the requested --audio mode",
            )
        self.b.call("freeze")
        self.report["sessions"].append(
            {
                **signature(self.b),
                "session": status["session"],
                "audio": status["audio"],
                "minecraft": status["minecraft"],
                "loader": status["loader"],
            }
        )
        self.tracing = self.b.call("trace", name="run" + uuid.uuid4().hex[:14], every=0)
        self.b.call("observe", action="reset")
        self.cursors.clear()

    def end(self):
        if not self.tracing:
            return
        trace = self.tracing
        self.tracing = None
        try:
            self.b.call("input", action="clear")
            self.b.call("observe", action="stop")
        finally:
            response = self.b.call("trace", stop=True)
            dest = f"events-{len(self.report['traces']) + 1}.jsonl"
            shutil.copyfile(trace["file"], self.out / dest)
            self.report["traces"].append(dest)
            with (self.out / dest).open(encoding="utf8") as stream:
                total = 0
                failures = []
                for line in stream:
                    total += 1
                    if '"input.failed"' in line or '"client.input_failed"' in line:
                        row = json.loads(line)
                        if row["event"] in ("input.failed", "client.input_failed"):
                            failures.append(
                                row["data"].get("reason", "scheduled input failed")
                            )
                need(total == response["total"], "Incomplete trace")
                need(not failures, "Scheduled input failed: " + str(failures[:4]))

    def target(self, name):
        if name == "observer":
            return name
        query = self.plan.get("targets", {}).get(name)
        if query is None:
            self.b.call("inspect", id=name)
            return name
        query = {"type": query} if isinstance(query, str) else dict(query)
        if name in self.bindings:
            query = {"uuid": self.bindings[name]["uuid"]}
        result = self.b.call("entity", **query)
        need(
            result["count"] == 1,
            f"{name}: expected one loaded match for {query}, got {result['count']}. Assign an exact UUID or tag.",
        )
        found = result["entities"][0]
        if found["id"] == found["uuid"]:
            self.b.call("attach", id=name, uuid=found["uuid"], transient=True)
            return name
        return found["id"]

    def capture(self, name, frames=6, **options):
        result = self.b.call(
            "photo",
            name="s" + uuid.uuid4().hex[:15],
            frames=frames,
            timeoutFrames=600,
            **options,
        )
        dest = name + ".png"
        shutil.copyfile(result.pop("file"), self.out / dest)
        result["file"] = dest
        if "terrain" in result:
            from PIL import Image, ImageStat

            with Image.open(self.out / dest) as image:
                result["lumaStdDev"] = round(
                    ImageStat.Stat(image.convert("L")).stddev[0], 3
                )
        self.report["images"].append(
            {
                "name": name,
                "step": self.index,
                "file": dest,
                "dimension": result["context"]["dimension"],
                "frame": result["renderFrame"],
            }
        )
        return result

    def check(self, expected):
        observation = self.b.call("observe", limit=16)
        player = self.b.call("control", action="state")
        snap = {
            "client": observation,
            "server": player,
            "last": self.last,
            "marks": self.marks,
            "actors": self.b.call("inspect"),
            "dimension": observation["dimension"],
            "boss_bar": "visible"
            if any(bar["visible"] for bar in observation["bossBars"])
            else "hidden",
            "music": observation["music"]["playing"],
            "hp": player["hp"],
        }
        for alias, binding in self.bindings.items():
            actor = snap["actors"].get(binding["id"])
            if actor and actor["uuid"] == binding["uuid"]:
                snap["actors"][alias] = actor
        failures = []
        for name, want in expected.items():
            comparison = "eq"
            if isinstance(want, dict) and len(want) == 1 and next(iter(want)) in OPS:
                comparison, want = next(iter(want.items()))
            if isinstance(want, str) and want.startswith("$marks."):
                want = field(snap, want[1:])
            try:
                got = field(snap, name)
                ok = OPS[comparison](got, want)
            except (KeyError, IndexError, TypeError, ValueError):
                ok = False
                got = "<missing or incompatible>"
            if (
                name == "music"
                and observation["music"]["managerTrack"] != "none"
                and not observation["music"]["sourceVerified"]
            ):
                ok = False
                got = "<unverified audio source>"
            self.report["checks"].append(
                {
                    "step": self.index,
                    "field": name,
                    "op": comparison,
                    "expected": want,
                    "actual": got,
                    "ok": ok,
                }
            )
            if not ok:
                failures.append(f"{name} expected {comparison} {want!r}, got {got!r}")
        if failures:
            raise BridgeError(" | ".join(failures))
        return {"checked": len(expected), "client": observation, "server": player}

    def camera(self):
        self.b.call("camera", mode="first", hud=self.plan.get("hud", True))
        if "particles" in self.plan:
            self.b.call("settings", particles=self.plan["particles"])

    def events(self, query):
        since = query.get("since")
        need(
            since is None or since in self.cursors,
            "Missing cursor for this trace. Reset and reload start new traces.",
        )
        after = self.cursors.get(since, 0)
        end = self.b.call("events", limit=1)["total"]
        rows = []
        count = 0
        with Path(self.tracing["file"]).open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["seq"] > end:
                    break
                if row["seq"] <= after or any(
                    row[key] != query[key] for key in ("event", "actor") if key in query
                ):
                    continue
                try:
                    if any(
                        field(row, name) != value
                        for name, value in query.get("where", {}).items()
                    ):
                        continue
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                count += 1
                if len(rows) < query.get("limit", 16):
                    rows.append(row)
                if row["seq"] == end:
                    break
        return {"count": count, "rows": rows, "after": after, "through": end}

    def references(self, k, row):
        args = dict(row)
        if k in (
            "act",
            "modify",
            "remove",
            "move",
            "hurt",
            "entity",
            "inspect",
            "input",
            "control",
            "plugin",
            "camera",
        ):
            for key in ("target", "follow", "source", "id"):
                if isinstance(args.get(key), str) and args[key] in self.plan.get("targets", {}):
                    args[key] = self.target(args[key])
        if k == "step" and "inputs" in args:
            args["inputs"] = [self.references("input", item) for item in args["inputs"]]
        if k == "step" and "until" in args:
            raw = args["until"]
            rows = raw if isinstance(raw, list) else [raw]
            resolved = []
            for item in rows:
                if isinstance(item, dict) and item.get("actor") in self.plan.get("targets", {}):
                    item = {**item, "actor": self.target(item["actor"])}
                resolved.append(item)
            args["until"] = resolved
        return args

    def action(self, k, v):
        b = self.b
        if k == "act_until":
            from .conditions import perform

            params = dict(v)
            if "target" in params:
                params["target"] = self.target(params["target"])
            result = perform(b, params)
            if not result["ok"]:
                self.report["steps"][-1]["result"] = result
                raise ValueError("act_until: " + result["reason"])
            return result
        if k == "cursor":
            self.cursors[v] = b.call("events", limit=1)["total"]
            return {"seq": self.cursors[v]}
        if k == "events":
            return self.events(v)
        if k in ("step", "accelerate"):
            params = self.references("step", step_options(k, v))
            result = b.call("step", **params)
            if result.get("ok") is False:
                self.report["steps"][-1]["result"] = result
                raise ValueError(f"{k}: {result.get('error') or result['stopReason']}")
            return result
        if k in DIRECT:
            return b.call(k, **self.references(k, v))
        if k == "teleport":
            return b.call(k, **(v if isinstance(v, dict) else {"pos": v}))
        if k == "dimension":
            return b.call(
                "dimension",
                action="enter",
                **(v if isinstance(v, dict) else {"dimension": v}),
            )
        if k == "equip":
            return b.call(
                "control", action="give", **(v if isinstance(v, dict) else {"type": v})
            )
        if k in ("interact", "attack", "aim"):
            params = dict(v) if isinstance(v, dict) else {"target": v}
            if "target" in params:
                params["target"] = self.target(params["target"])
            if k == "aim":
                return b.call("input", action="aim", **params)
            return b.call(
                "input",
                action="click",
                button="right" if k == "interact" else "left",
                **params,
            )
        if k == "jump":
            return b.call(
                "input", action="hold", key="jump", ticks=8 if v is True else v
            )
        if k == "release":
            return b.call("input", action="release", key=v)
        if k == "key":
            return b.call(
                "input", **(v if isinstance(v, dict) else {"action": "press", "key": v})
            )
        if k == "bind":
            self.bindings.pop(v, None)
            alias = self.target(v)
            row = b.call("entity", id=alias, persistent=True)["entities"][0]
            self.bindings[v] = {"id": alias, "uuid": row["uuid"]}
            return row
        if k == "wait":
            return b.step(v)
        if k == "mark":
            self.marks[v] = self.last
            return self.last
        if k == "until":
            params = dict(v)
            params["args"] = self.references(v.get("op", "observe"), v.get("args", {}))
            return b.wait_until(**params)
        if k == "assert":
            return self.check(v)
        if k == "screenshot":
            return self.capture(v)
        if k == "parallel":
            start = b.call("status")
            need(start["frozen"], "Use a frozen lab for same-tick actors")
            commands = [self.references("act", row) for row in v]
            inputs = [b.call("act", **row) for row in commands]
            need(
                b.call("status")["gameTime"] == start["gameTime"],
                "Clock advanced between actor inputs",
            )
            return {"inputs": inputs, "gameTime": start["gameTime"]}
        if k == "survey":
            results = []
            mode = b.call("control", action="state")["mode"]
            b.call("control", action="mode", mode="spectator")
            try:
                for row in v:
                    dest = b.call(
                        "teleport",
                        **{
                            key: row[key]
                            for key in ("pos", "yaw", "pitch")
                            if key in row
                        },
                    )
                    b.call(
                        "camera",
                        mode="first",
                        hud=row.get("hud", False),
                        fov=row.get("fov", 70),
                    )
                    if row.get("wait", 0):
                        b.step(row["wait"])
                    results.append(
                        {
                            "teleport": dest,
                            "frame": self.capture(
                                row["name"],
                                row.get("frames", 18),
                                terrain=row.get("terrain", {}),
                            ),
                        }
                    )
            finally:
                b.call("control", action="mode", mode=mode)
                self.camera()
            return results
        if k == "arena":
            self.end()
            self.bindings.clear()
            start = b.call("reset", style=v)
            self.session()
            return start
        if k == "save":
            return b.call("save")
        if k == "snapshot":
            return {
                "observer": b.call("control", action="state"),
                "actors": b.call("inspect"),
                "client": b.call("observe"),
            }
        if k == "reload":
            from .launcher import create

            need(not b.meta.get("extended"), "Reload needs a regular isolated lab")
            self.end()
            state = b.call("status")
            b.call("save")
            b.stop()
            create(b.name, reopen=True, wait=False)
            self.b = Bridge(b.name, timeout=b.timeout)
            new = self.b.wait_ready(300)
            need(
                new["session"] != state["session"]
                and new["dimension"] == state["dimension"],
                "Wrong session or dimension after reopen",
            )
            self.session()
            self.camera()
            return {
                "from": state["session"],
                "to": new["session"],
                "before": state["gameTime"],
                "after": new["gameTime"],
                "dimension": new["dimension"],
            }
        raise ValueError("Unknown action " + k)

    def run(self):
        self.last = {}
        self.out.mkdir(exist_ok=False, parents=True)
        write(self.out / "plan.json", self.plan)
        report = self.report
        try:
            self.session()
            plan = self.plan
            first = plan["steps"][0]
            at = first.get("teleport")
            travel = dict(at) if isinstance(at, dict) else ({"pos": at} if at else {})
            status = self.b.call("status")
            if status["dimension"] != plan["dimension"]:
                report["arrival"] = self.b.call(
                    "dimension", action="enter", dimension=plan["dimension"], **travel
                )
            if at and "arrival" not in report:
                report["arrival"] = self.b.call("teleport", **travel)
            self.b.call("control", action="mode", mode=plan.get("mode", "survival"))
            self.camera()
            for i, row in enumerate(plan["steps"]):
                self.index = i
                k, v = next(iter(row.items()))
                step = {"index": i, "action": k, "ok": False}
                report["steps"].append(step)
                self.last = report["arrival"] if i == 0 and at else self.action(k, v)
                context = self.b.last_receipt or {}
                step.update(
                    ok=True,
                    result=self.last,
                    gameTime=context.get("gameTime"),
                    dimension=context.get("dimension"),
                    trace=len(report["traces"]) + 1,
                )
                write(self.out / "progress.json", {"step": i, "action": k})
            report["ok"] = True
        except (
            ValueError,
            OSError,
            RuntimeError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
        ) as err:
            report["failure"] = {"step": self.index, "error": str(err)}
            try:
                if self.tracing:
                    report["failure"]["snapshot"] = self.b.call("observe")
                    self.capture("failed-" + uuid.uuid4().hex[:6])
            except (OSError, ValueError, RuntimeError, KeyError) as backup:
                report["failure"]["captureError"] = str(backup)
        finally:
            try:
                self.end()
            except (OSError, ValueError, RuntimeError, KeyError) as err:
                report["cleanupError"] = str(err)
                report["ok"] = False
            write(self.out / "results.json", report)
            hashes = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.out.iterdir()
                if p.is_file()
            }
            write(self.out / "hashes.json", hashes)
        return {
            "ok": report["ok"],
            "folder": str(self.out),
            "steps": len(report["steps"]),
            "checks": len(report["checks"]),
            "images": len(report["images"]),
            "failure": report.get("failure", {}).get("error")
            or report.get("cleanupError"),
        }


def execute(bridge, plan, out):
    if isinstance(plan, (str, Path)):
        plan = load_plan(plan)
    return Experiment(bridge, validate(plan), Path(out).resolve()).run()
