"""Line-delimited local MCP server. One lab, checked source names, no shell or arbitrary file reads."""

from __future__ import annotations

import base64
import json
import sys
import uuid
from importlib.util import find_spec
from pathlib import Path

from . import __version__, entity_tools
from ._shared import tool_help
from .client import Bridge, check_name, read, root, write
from .operations import EXAMPLES, FIELDS, check_fields, describe
from .workspace import enable

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
TEXT = {"type": "string"}
OBJ = {"type": "object"}
STRINGS = {"type": "array", "items": TEXT}
ID = {"id": TEXT}
RUN = {"run": TEXT}
INT = {"type": "integer"}
POINT = {"type": "array", "items": INT, "minItems": 3, "maxItems": 3}
POLICY = {"type": "string", "enum": ["loaded", "generate"]}
EDIT = {
    **ID,
    "expect": {
        "type": "string",
        "description": "Current full SHA-256 revision from entity_read.",
    },
}
LAB = sorted(set(FIELDS) - {"stop", "paste", "photo", "region", "help", "take_probe"})


def tool(name, description, properties=None, required="", writes=False):
    return {
        "name": name,
        "description": description,
        "annotations": {
            "readOnlyHint": not writes,
            "destructiveHint": writes,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": required.split(),
            "additionalProperties": False,
        },
    }


TOOLS = [
    tool(
        "studio_guide",
        "Read coordinate conventions, commands, loaded entity sources and local scenario names.",
    ),
    tool(
        "lab_status",
        "Check that the named sandbox is running. Does not start Minecraft.",
    ),
    tool(
        "lab_step",
        "Advance a frozen server, stopping at a tick boundary. Use speed=max for sprint "
        "or a multiplier, or mode and tps. Timeout is in wall seconds. No client input.",
        {
            "ticks": {"type": "integer", "minimum": 1, "maximum": 2_400_000},
            "speed": {"oneOf": [{"type": "number"}, {"enum": ["max", "normal", "sprint", "slow"]}]},
            "mode": {"enum": ["normal", "rate", "slow", "sprint"]},
            "tps": {"type": "number", "minimum": 1, "maximum": 10000},
            "timeout": {"type": "number", "minimum": 0.001},
            "until": {
                "description": "Event name, {event,type,actor,uuid,dimension,data} filter, "
                "{field,compare,value} condition, or a list of alternatives.",
                "oneOf": [TEXT, OBJ, {"type": "array", "items": {"oneOf": [TEXT, OBJ]}}],
            },
            "background": {"type": "boolean"},
        },
        "ticks",
        True,
    ),
    tool(
        "lab_speed",
        "Query a step or cancel it at a server tick boundary. Pass jobId for a specific step.",
        {"action": {"enum": ["status", "cancel"]}, "jobId": TEXT},
        "action",
        True,
    ),
    tool(
        "lab_until",
        "Poll a snapshot while stepping the frozen local lab. Timeout is in simulation ticks.",
        {
            "field": TEXT,
            "value": {},
            "op": TEXT,
            "args": OBJ,
            "interval": INT,
            "timeout": INT,
            "compare": TEXT,
        },
        "field",
        True,
    ),
    tool(
        "lab_act_until",
        "Hold client keys or wait for a bounded world-space condition and return trajectory and release status.",
        {"action": OBJ},
        "action",
        True,
    ),
    tool(
        "lab_experiment",
        "Run a dimension experiment from an inline plan, with immutable evidence under GameBridge/out.",
        {"plan": OBJ},
        "plan",
        True,
    ),
    tool(
        "lab_take_check",
        "Validate an inline gamebridge.take/1 plan offline. Does not connect to a client.",
        {"plan": OBJ},
        "plan",
    ),
    tool(
        "lab_take",
        "Reset a disposable benchmark arena and record one material, combat or performance run.",
        {"plan": OBJ, "mode": {"type": "string", "enum": ["material", "combat", "performance"]},
         "variant": {"type": "string", "enum": ["A", "B"]}},
        "plan mode",
        True,
    ),
    tool(
        "lab_take_replay",
        "Recheck a take-* recording offline. Optionally inspect one scene and skill tick.",
        {**RUN, "scene": TEXT, "tick": INT, "expect": TEXT},
        "run",
    ),
    tool(
        "lab_take_pair",
        "Compare two local take-* material runs offline and write a new comparison.",
        {"a": TEXT, "b": TEXT},
        "a b",
        True,
    ),
    tool(
        "lab_prop_timeline",
        "Watch one PropStudio position in a --lab or --timeline sandbox. Start with pos or worldPos. Read or stop returns the latest 64 events. Set save to export the recording under GameBridge/out.",
        {
            "plugin": TEXT,
            "action": {"enum": ["start", "read", "stop"], "type": "string"},
            "pos": POINT,
            "worldPos": POINT,
            "save": {"type": "boolean"},
        },
        "plugin action",
        writes=True,
    ),
    tool(
        "lab_command",
        "Operate the pinned lab. reset clears only the test arena. Use studio_guide for fields.",
        {"op": {"type": "string", "enum": LAB}, "args": OBJ},
        "op",
        True,
    ),
    tool(
        "lab_photo",
        "Capture the actual client framebuffer and client entity observations.",
        {
            "frames": {"type": "integer", "minimum": 1, "maximum": 180},
            "frame": {"type": "integer", "minimum": 1},
            "observer": TEXT,
            "timeoutFrames": {"type": "integer", "minimum": 1, "maximum": 600},
            "sync": OBJ,
            "waitFor": OBJ,
            "terrain": OBJ,
        },
        writes=True,
    ),
    tool(
        "lab_sample_grid",
        "Read a bounded world grid. Default loaded policy never requests chunk generation.",
        {
            "dimension": TEXT,
            "x0": INT,
            "z0": INT,
            "size": INT,
            "seed": TEXT,
            "policy": POLICY,
            "step": INT,
            "noiseY": INT,
            "batch": INT,
        },
        "dimension x0 z0 size",
        True,
    ),
    tool(
        "lab_world_review",
        "Review a WorldStudio patch in GameBridge/inbox/<input> and restore it. Requires a confirmed fresh extended session.",
        {
            "input": TEXT,
            "session": TEXT,
            "seed": TEXT,
            "checks": STRINGS,
            "entry": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
            "watch": {"type": "array", "items": POINT},
            "versions": OBJ,
            "resume": TEXT,
        },
        "input session seed",
        True,
    ),
    tool(
        "lab_place_layout",
        "Place an exported folder from GameBridge/inbox in an opt-in disposable --extended lab.",
        {
            "input": TEXT,
            "origin": POINT,
            "dimension": TEXT,
            "seed": TEXT,
            "policy": POLICY,
            "batch": INT,
            "revision": TEXT,
            "changes": {"type": "array", "items": OBJ},
            "retry": TEXT,
        },
        "input",
        True,
    ),
    tool(
        "lab_reset_layout",
        "Restore written blocks from a prior lab_place_layout receipt in the active session.",
        {"receipt": TEXT},
        "receipt",
        True,
    ),
    tool(
        "entity_read",
        "Read properties, revision, and optionally a bone, clip, or the entire source.",
        {**ID, "bone": TEXT, "clip": TEXT, "full": {"type": "boolean"}},
        "id",
    ),
    tool(
        "entity_new",
        "Create a starter or variant with biome and altar spawns disabled.",
        {**ID, "base": TEXT, "zh": TEXT, "en": TEXT, "boss": {"type": "boolean"}},
        "id",
        True,
    ),
    tool(
        "entity_patch",
        "Edit existing properties by dotted path, including indexed bones, boxes or keyframes.",
        {**EDIT, "values": OBJ},
        "id expect values",
        True,
    ),
    tool(
        "entity_replace",
        "Submit a complete entitystudio/1 document. Validates before replacing the source.",
        {**EDIT, "source": OBJ},
        "id expect source",
        True,
    ),
    tool(
        "entity_retime",
        "Resample an attack around a new contact tick, preserving its pose.",
        {**EDIT, "hit": {"type": "integer"}, "duration": {"type": "integer"}},
        "id expect hit duration",
        True,
    ),
    tool(
        "entity_restore",
        "Restore a stored revision with concurrency protection.",
        {**EDIT, "old": TEXT},
        "id expect old",
        True,
    ),
    tool(
        "entity_check",
        "Check geometry, UV packing and rig. Optionally measure the bounds of a specific animation pose.",
        {**ID, "clip": TEXT, "tick": {"type": "number"}},
        "id",
    ),
    tool(
        "entity_preview",
        "Generate an offline HTML preview and both PNG atlases, optionally with a motion graph.",
        {
            **ID,
            "motion": OBJ,
            "camera": {"enum": ["entity", "range", "fixed"]},
            "fixed": OBJ,
        },
        "id",
        True,
    ),
    tool(
        "entity_combat_view",
        "Inspect a first-person combat sweep. Return issue counts and links to local frame evidence.",
        {**ID, "clip": TEXT, "config": OBJ},
        "id",
        True,
    ),
    tool(
        "entity_motion_check",
        "Measure sub-tick floor contact and configured pose diagnostics without modifying the source.",
        {**ID, "config": OBJ, "motion": OBJ},
        "id",
    ),
    tool(
        "entity_export_bundle",
        "Share one embedded renderer across local models. Options by ID accept groups, motion and performance.",
        {
            "ids": STRINGS,
            "namespace": TEXT,
            "package": TEXT,
            "options": OBJ,
            "replacements": {"type": "array", "items": OBJ},
        },
        "ids namespace package",
        True,
    ),
    tool(
        "entity_export_runtime",
        "Export a standalone NeoForge project or host renderer into a new local folder, without launching a build.",
        {
            **ID,
            "namespace": TEXT,
            "package": TEXT,
            "mode": {"enum": ["standalone", "embedded", "replace"]},
            "target": TEXT,
            "motion": OBJ,
            "groups": OBJ,
            "performance": OBJ,
        },
        "id namespace package mode",
        True,
    ),
    tool(
        "battle_check",
        "Validate a local suite without touching the game.",
        {"suite": TEXT},
        "suite",
    ),
    tool(
        "battle_run",
        "Run a local JSON suite or YAML experiment. JSON resets the arena. YAML uses explicit arena steps.",
        {"suite": TEXT, "only": STRINGS, "record": STRINGS},
        "suite",
        True,
    ),
    tool(
        "battle_damage",
        "Inspect recorded damage stages in a local run. Unknown values are null.",
        {**RUN, "attackId": INT, "segment": INT, "target": TEXT},
        "run",
    ),
    tool(
        "battle_audit",
        "Check the archived input and evidence files in BattleStudio/out, or compare two runs.",
        {**RUN, "compare": TEXT},
        "run",
    ),
    tool(
        "battle_evidence",
        "Inspect one cast or cue from a verified run. Set image to return one exact first-draw frame.",
        {
            **RUN,
            "case": TEXT,
            "actor": TEXT,
            "clip": TEXT,
            "cast": INT,
            "cueId": TEXT,
            "image": {"type": "boolean"},
        },
        "run case",
    ),
    tool(
        "battle_replay_check",
        "Compare archived inputs with the active lab, without resetting it.",
        {**RUN, "suite": TEXT},
        "run",
    ),
    tool(
        "battle_replay",
        "Verify the archive and installed runtime, then run the saved inputs in the active lab.",
        RUN,
        "run",
        True,
    ),
]
REVIEW = {item["name"]: item for item in entity_tools.tools(tool)}
TOOLS.extend(REVIEW.values())
SCHEMA = {item["name"]: item["inputSchema"] for item in TOOLS}


def selected(args, key="id"):
    return args[key].removeprefix("entitystudio:")


def suite_path(name):
    folder = root().parent / "BattleStudio/scenarios"
    name = check_name(name)
    matches = [
        folder / (name + ext)
        for ext in (".json", ".yaml", ".yml")
        if (folder / (name + ext)).is_file()
    ]
    if len(matches) != 1 or matches[0].resolve().parent != folder.resolve():
        raise ValueError("Unknown or ambiguous local suite")
    return matches[0]


def run_dungeon(client, plan):
    from battlestudio import dungeon

    if any("reload" in step for step in plan["steps"]):
        raise ValueError("Use the CLI to restart the client")
    result = dungeon.run(client(), plan)
    return {**result, "run": Path(result["folder"]).name, "case": "experiment"}


def local_folder(parent, key):
    folder = (parent / check_name(key)).resolve(strict=True)
    if not folder.is_dir() or folder.parent != parent.resolve():
        raise ValueError("Missing or non-local directory")
    return folder


def review_battle(action, args, client):
    from battlestudio import audit, replay, runner

    parent = root().parent / "BattleStudio/out"
    folder = local_folder(parent, args["run"])
    if action == "battle_damage":
        from battlestudio.damage import load

        if not (folder / "plan.json").exists():
            proof = audit.review(folder)
            if not proof["ok"]:
                return proof
        hits = [
            h
            for h in load(folder)
            if all(h[k] == v for k, v in args.items() if k != "run")
        ]
        return {"total": len(hits), "attacks": hits[:30]}
    if (folder / "plan.json").exists() and (folder / "hashes.json").exists():
        from battlestudio import dungeon

        if action == "battle_audit":
            return dungeon.audit(
                folder,
                local_folder(parent, args["compare"]) if "compare" in args else None,
            )
        if action == "battle_evidence":
            if args["case"] != "experiment" or set(args) - {"case", "run"}:
                raise ValueError(
                    "For YAML evidence use case=experiment without cast filters"
                )
            _, doc, counts, _ = dungeon.evidence(folder)
            return {
                "ok": doc["ok"],
                "checks": doc["checks"],
                "counts": dict(counts),
                "images": doc["images"],
                "failure": doc.get("failure", {}).get("error"),
            }
        current = suite_path(args["suite"]) if "suite" in args else None
        status, plan = dungeon.replay_check(folder, current, client())
        if action == "battle_replay_check" or not status["ok"]:
            return status
        return run_dungeon(client, plan)
    if action == "battle_audit":
        compare = local_folder(parent, args["compare"]) if "compare" in args else None
        return audit.review(folder, compare)
    if action == "battle_evidence":
        proof = audit.review(folder)
        if not proof["ok"]:
            return proof
        key = check_name(args["case"])
        record = read(folder / "results.json")
        if key not in {c["folder"] for c in record["cases"]}:
            raise ValueError("Unknown case")
        case = local_folder(folder, key)
        if not (case / "evidence.json").is_file():
            return {"state": "not_applicable", "result": read(case / "result.json")}
        doc = read(case / "evidence.json")
        rows = [
            v
            for v in doc["entries"]
            if all(
                args[k] == v[k] for k in ("actor", "clip", "cast", "cueId") if k in args
            )
        ]
        answer = {
            **{
                k: doc[k]
                for k in (
                    "scope",
                    "observer",
                    "policy",
                    "summary",
                    "failures",
                    "unverified",
                )
            },
            "entries": rows,
        }
        if not args.get("image"):
            return answer
        if len(rows) != 1 or not rows[0].get("screenshot"):
            raise ValueError(
                "Select one cue with a verified framebuffer via actor, cast, clip and cueId"
            )
        path = (case / rows[0]["screenshot"]).resolve(strict=True)
        if (
            path.parent != case
            or path.suffix != ".png"
            or not path.name.startswith("draw-")
        ):
            raise ValueError("Non-local screenshot")
        return answer, base64.b64encode(path.read_bytes()).decode("ascii")
    bridge = client()
    result = replay.check(
        folder,
        client=bridge,
        current=suite_path(args["suite"]) if args.get("suite") else None,
    )
    if action == "battle_replay_check" or not result["ok"]:
        return result
    return runner.execute(
        result["suite"],
        client=bridge,
        only=result["selection"],
        repeat=result["repeat"],
        record=result["record"],
        output=parent,
    )


class Server:
    def __init__(self, name):
        enable()
        self.name = check_name(name)
        self.available = {
            "entity": find_spec("entitystudio") is not None,
            "battle": find_spec("battlestudio") is not None,
        }
        self.tools = [
            t for t in TOOLS if self.available.get(t["name"].split("_")[0], True)
        ]
        self.bridge = None

    def client(self):
        if self.bridge is None:
            self.bridge = Bridge(self.name)
        return self.bridge

    def invoke(self, name, a):
        if not self.available.get(name.split("_")[0], True):
            raise ValueError(
                "Install the corresponding sibling Studio checkout before using " + name
            )
        spec = SCHEMA[name]
        if error := tool_help.argument_error(name, spec, a):
            raise tool_help.InvalidArguments(error)
        if name in REVIEW:
            return entity_tools.invoke(name, a, self.client)
        if name == "lab_status":
            return self.client().call("status")
        if name == "lab_sample_grid":
            return self.client().sample_grid(**a)
        if name == "lab_world_review":
            args = dict(a)
            source = local_folder(root() / "inbox", args.pop("input"))
            resume = args.pop("resume", None)
            parent = root() / "out"
            if resume is not None:
                if not resume.startswith("review-"):
                    raise ValueError("Invalid review run")
                out = local_folder(parent, resume)
            else:
                out = parent / ("review-" + uuid.uuid4().hex)
            result = self.client().review_world(source, out, resume=resume is not None, **args)
            return {**result, "run": out.name}
        if name in ("lab_place_layout", "lab_reset_layout"):
            b = self.client()

            def receipt(token):
                f = (b.io / ("receipt_" + check_name(token) + ".json")).resolve(
                    strict=True
                )
                if f.parent != b.io.resolve():
                    raise ValueError("Non-local receipt")
                return read(f)

            if name == "lab_reset_layout":
                return b.reset_layout(receipt(a["receipt"]))
            args = dict(a)
            path = local_folder(root() / "inbox", args.pop("input"))
            if "retry" in args:
                args["retry"] = receipt(args["retry"])
            result = b.place_layout(path, **args)
            token = uuid.uuid4().hex
            write(b.io / ("receipt_" + token + ".json"), result)
            return {**result, "receipt": token}
        if name == "lab_step":
            if not {"speed", "mode", "tps"} & a.keys():
                a = {**a, "mode": "normal"}
            return self.client().call("step", **a)
        if name == "lab_speed":
            return self.client().call("speed", **a)
        if name == "lab_until":
            return self.client().wait_until(**a)
        if name == "lab_act_until":
            from .conditions import perform

            return perform(self.client(), a["action"])
        if name == "lab_experiment":
            if any("reload" in step for step in a["plan"].get("steps", [])):
                raise ValueError("Use the experiment CLI for process restarts")
            return self.client().experiment(
                a["plan"], root() / "out" / ("experiment-" + uuid.uuid4().hex[:14])
            )
        if name in ("lab_take", "lab_take_check", "lab_take_replay", "lab_take_pair"):
            from .takes import dispatch, output

            def take_folder(key):
                if not isinstance(key, str) or not key.startswith("take-"):
                    raise ValueError("Expected a local take-* recording name")
                return local_folder(root() / "out", key)

            fields = dict(a)
            if name == "lab_take_replay":
                fields["folder"] = take_folder(fields.pop("run"))
            if name == "lab_take_pair":
                fields = dict(a=take_folder(a["a"]), b=take_folder(a["b"]), out=output())
            if "plan" in fields and not isinstance(fields["plan"], dict):
                raise ValueError("Expected an inline take plan")
            return dispatch(name.removeprefix("lab_take_") if name != "lab_take" else "run", fields, self.client)
        if name == "lab_prop_timeline":
            from .prop_timeline import capture

            fields = dict(a)
            save = fields.pop("save", False)
            check_fields("prop_timeline", fields)
            output = root() / "out" / ("prop-" + uuid.uuid4().hex + ".json") if save else None
            return capture(self.client(), fields, output)
        if name == "lab_command":
            op = a["op"]
            if op not in LAB:
                raise ValueError("Unsupported lab command")
            fields = a.get("args", {})
            try:
                check_fields(op, fields)
            except ValueError as exc:
                detail = {"code": "invalid_arguments", "tool": name, "message": str(exc), "issues": [str(exc)]}
                if op in EXAMPLES:
                    detail["example"] = {"op": op, "args": EXAMPLES[op]}
                raise tool_help.InvalidArguments(detail) from exc
            return self.client().call(op, **fields)
        if name == "lab_photo":
            b = self.client()
            data = b.call("photo", name="m" + uuid.uuid4().hex, **a)
            path = Path(data["file"]).resolve()
            if path.parent != (b.io / "shots").resolve() or path.suffix != ".png":
                raise ValueError("Invalid frame path")
            return data, base64.b64encode(path.read_bytes()).decode("ascii")
        if name.startswith("battle_"):
            from battlestudio import runner
            from battlestudio import spec as battle

            if name not in ("battle_check", "battle_run"):
                return review_battle(name, a, self.client)
            path = suite_path(a["suite"])
            if path.suffix in (".yaml", ".yml"):
                from battlestudio import dungeon

                plan = dungeon.load(path)
                if name == "battle_check":
                    return dungeon.check(plan)
                if "only" in a or "record" in a:
                    raise ValueError(
                        "YAML uses one experiment with explicit screenshots"
                    )
                return run_dungeon(self.client, plan)
            suite = battle.expand(path)
            if name == "battle_check":
                return {"id": suite["id"], "cases": [c["id"] for c in suite["cases"]]}
            if "only" in a and not a["only"]:
                raise ValueError("Empty selection")
            out = runner.execute(
                path,
                self.name,
                only=a.get("only"),
                record=a.get("record"),
                client=self.client(),
            )
            rows = battle.load(Path(out["report"]).parent / "results.json")["cases"]
            return {
                **out,
                "run": Path(out["report"]).parent.name,
                "cases": [
                    {
                        "id": row["id"],
                        "ok": row["ok"],
                        "metrics": row["metrics"],
                        "verdict": row.get("verdict"),
                        "presentation": row.get("presentation"),
                        "firstDifference": row.get("firstDifference"),
                        "error": row.get("error"),
                        "failed": [item for item in row["checks"] if not item["ok"]],
                    }
                    for row in rows
                ],
            }
        if self.available["entity"]:
            from entitystudio import workspace as ws

        if name == "studio_guide":
            return {
                "lab": self.name,
                "axes": "Entity pixels: +Y up, +Z forward. 16 px/block. Pivots parent-relative. "
                "Tracks = [tick, dx, dy, dz, pitch, yaw, roll] in degrees. Travel positions are absolute, actor and arena positions are relative blocks.",
                "schema": describe(),
                "available": self.available,
                "entities": ws.catalog() if self.available["entity"] else [],
                "suites": sorted(
                    p.stem
                    for ext in ("*.json", "*.yaml", "*.yml")
                    for p in (root().parent / "BattleStudio/scenarios").glob(ext)
                    if not p.name.endswith(".markers.json")
                ) if self.available["battle"] else [],
                "intake": "Place local assets in EntityStudio/inbox before entity_scan and entity_import.",
                "workflow": [
                    step
                    for step in [
                        "entity_new or entity_import or entity_read",
                        "entity_bones",
                        "entity_patch or entity_add_clip",
                        "entity_check",
                        "entity_timeline",
                        "entity_sample",
                        "entity_sheet",
                        "entity_pick",
                        "entity_handoff",
                        "entity_handoff_check",
                        "entity_export_runtime",
                        "entity_export_bundle",
                        "entity_motion_check",
                        "lab_experiment",
                        "Build and restart the lab from CLI for changed assets or Java.",
                        "battle_run",
                        "battle_evidence",
                        "battle_audit",
                        "battle_replay_check",
                    ]
                    if self.available.get(step.split("_")[0], True)
                ],
            }
        if name == "entity_export_bundle":
            from entitystudio.bundle import export_bundle

            entries = []
            options = a.get("options", {})
            if not isinstance(a["ids"], list) or set(options) - set(a["ids"]):
                raise ValueError("Expected local model IDs and matching options")
            for model in a["ids"]:
                row = options.get(model, {})
                if (
                    not isinstance(row, dict)
                    or set(row) - {"groups", "motion", "performance"}
                    or any(not isinstance(v, dict) for v in row.values())
                ):
                    raise ValueError("Use inline model options")
                entries.append({"id": model, "source": ws.source(model), **row})
            return export_bundle(
                {"entities": entries, "replacements": a.get("replacements", [])},
                a["namespace"],
                a["package"],
                ws.home() / "out/runtime" / ("mcp-" + uuid.uuid4().hex[:14]),
            )
        key = selected(a)
        if name == "entity_new":
            return ws.create(
                key, a.get("base"), a.get("zh"), a.get("en"), a.get("boss", False)
            )
        if name == "entity_patch":
            if not a["values"]:
                raise ValueError("Empty edit")
            changes = [
                k + "=" + json.dumps(v, ensure_ascii=False, allow_nan=False)
                for k, v in a["values"].items()
            ]
            return ws.patch(key, a["expect"], changes)
        if name == "entity_replace":
            return ws.update(key, a["expect"], lambda *_: a["source"])
        if name == "entity_retime":
            return ws.retime(key, a["expect"], a["hit"], a["duration"])
        if name == "entity_restore":
            return ws.restore(key, a["expect"], a["old"])
        data = ws.source(key)
        if name == "entity_combat_view":
            from entitystudio import combat_view
            from entitystudio.compiler import home

            result = combat_view.inspect(
                data, a.get("clip", data["attack"]["clip"]), **a.get("config", {})
            )
            dest = home() / "out" / ("combat-" + uuid.uuid4().hex[:12])
            combat_view.export(data, result, dest, 0)
            return {
                "samples": result["samples"],
                "issues": result["issues"],
                "report": str(dest / "index.html"),
                "data": str(dest / "results.json"),
            }
        if name == "entity_motion_check":
            from entitystudio.motion_check import check_motion

            return check_motion(data, a.get("config"), motion=a.get("motion"))
        if name == "entity_check":
            info = ws.lint(data)
            if "clip" in a:
                info["pose"] = ws.inspect_pose(data, a["clip"], a.get("tick", 0))
            return info
        if name == "entity_preview":
            from entitystudio.preview import export

            return export(
                data,
                motion=a.get("motion"),
                camera=a.get("camera", "entity"),
                fixed=a.get("fixed"),
            )
        if name == "entity_export_runtime":
            from entitystudio.runtime_export import export_runtime

            return export_runtime(
                data,
                a["namespace"],
                a["package"],
                a["mode"],
                ws.home() / "out/runtime" / ("mcp-" + uuid.uuid4().hex[:14]),
                target=a.get("target"),
                motion=a.get("motion"),
                groups=a.get("groups"),
                performance=a.get("performance", False),
            )
        if name == "entity_read":
            info = ws.validate(data)
            if a.get("full"):
                return {**info, "source": data}
            info["source"] = {
                k: v
                for k, v in data.items()
                if k not in {"bones", "clips", "skins", "imported"}
            }
            info["importWarnings"] = data.get("imported", {}).get("warnings", [])
            bones = {b["name"]: b for b in data["bones"]}
            info["boneNames"] = list(bones)
            if "bone" in a:
                info["bone"] = bones[a["bone"]]
            if "clip" in a:
                clip = data["clips"][a["clip"]]
                info["clip"] = (
                    {**clip, "tracks": {a["bone"]: clip["tracks"].get(a["bone"], [])}}
                    if "bone" in a
                    else clip
                )
            return info
        raise ValueError("Unknown tool")

    def receive(self, req):
        def fail(code, text):
            return {
                "jsonrpc": "2.0",
                "id": req.get("id") if isinstance(req, dict) else None,
                "error": {"code": code, "message": text},
            }

        if (
            not isinstance(req, dict)
            or req.get("jsonrpc") != "2.0"
            or not isinstance(req.get("method"), str)
        ):
            return fail(-32600, "Invalid request")
        if "id" not in req:
            return None
        op = req["method"]
        params = req.get("params", {})
        if not isinstance(params, dict):
            return fail(-32602, "Expected an object")
        if op == "initialize":
            version = params.get("protocolVersion")
            result = {
                "protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gamebridge", "version": __version__},
            }
        elif op == "ping":
            result = {}
        elif op == "tools/list":
            result = {"tools": self.tools}
        elif op == "tools/call":
            tool = params.get("name")
            if not isinstance(tool, str) or tool not in SCHEMA:
                return fail(-32602, "Unknown tool")
            try:
                output = self.invoke(tool, params.get("arguments", {}))
                image = None
                if isinstance(output, tuple):
                    output, image = output
                blocks = [
                    {
                        "type": "text",
                        "text": json.dumps(output, ensure_ascii=False, allow_nan=False),
                    }
                ]
                if image:
                    blocks.append(
                        {"type": "image", "mimeType": "image/png", "data": image}
                    )
                failed_step = (
                    tool in ("lab_step", "lab_experiment") or tool.startswith("lab_take")
                    or (tool == "lab_command" and params["arguments"].get("op") == "step")
                ) and output.get("ok") is False
                result = {"content": blocks, "isError": failed_step}
            except tool_help.InvalidArguments as err:
                result = tool_help.error_result(err.error)
            except Exception as err:  # noqa: BLE001 - a single tool failure must not end the MCP transport
                result = {
                    "content": [
                        {"type": "text", "text": f"{type(err).__name__}: {err}"}
                    ],
                    "isError": True,
                }
        else:
            return fail(-32601, "Unknown method")
        return {"jsonrpc": "2.0", "id": req["id"], "result": result}


def serve(name):
    server = Server(name)
    for line in sys.stdin.buffer:
        try:
            response = server.receive(json.loads(line))
        except (ValueError, UnicodeError, RecursionError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid JSON"},
            }
        if response is not None:
            print(
                json.dumps(
                    response, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ),
                flush=True,
            )
