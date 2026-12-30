"""Operate the actual integrated server. No duplicate model of combat in this package."""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
import uuid
from collections import Counter
from itertools import pairwise
from pathlib import Path

from . import evidence, replay, spec
from .observations import ClientLog


def toolkit():
    neighbor = Path(__file__).resolve().parents[2] / "GameBridge"
    if (neighbor / "gamebridge").is_dir() and str(neighbor) not in sys.path:
        sys.path.insert(0, str(neighbor))
    try:
        from gamebridge.client import Bridge
    except ModuleNotFoundError as exc:
        if exc.name != "gamebridge":
            raise
        raise RuntimeError(
            "Live runs need a GameBridge checkout alongside BattleStudio. Offline check, report, audit and damage commands work independently."
        ) from exc
    return Bridge


def save(path, doc):
    payload = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp = path.with_suffix(".pending")
    tmp.write_text(payload, encoding="utf8")
    os.replace(tmp, path)


def metrics(rows):
    damage = [r for r in rows if r["event"] == "damage"]
    hits = [r["data"]["hits"] for r in rows if r["event"] == "settled"]
    actor_damage = Counter()
    dealt = Counter()
    lost = Counter()
    guarded = Counter()
    absorbed = Counter()
    healing = Counter()
    tracks = {}
    died_at = {}
    skills = {}
    for r in rows:
        if r["event"] == "death":
            died_at.setdefault(r["actor"], r["tick"])
        if r["event"] == "heal_attempt":
            healing[r["actor"]] += r["data"]["amount"]
        if r["event"] == "skill.start":
            skill = r["data"].get("skill", "unknown")
            skills[skill] = skills.get(skill, 0) + 1
    for evt in damage:
        actor = evt["actor"]
        d = evt["data"]
        actor_damage[actor] += d["amount"]
        guarded[actor] += d.get("blocked", 0)
        absorbed[actor] += d.get("reductions", {}).get("absorption", 0)
        if d.get("lost") is not None:
            dealt[d.get("source") or "environment"] += d["lost"]
            lost[actor] += d["lost"]
    samples = [r["data"] for r in rows if r["event"] == "sample"]
    for s in samples:
        for name, actor in s["actors"].items():
            tracks.setdefault(name, []).append(actor["pos"])
    distances = {
        n: round(sum(math.dist(a, b) for a, b in pairwise(points)), 3)
        for n, points in tracks.items()
    }
    duration = max((r["tick"] for r in rows), default=0)

    def numbers(value):
        return {actor: round(n, 4) for actor, n in value.items()}

    def rates(value):
        return (
            {actor: round(n * 20 / duration, 4) for actor, n in value.items()}
            if duration
            else {}
        )

    count = sum(r["event"] == "hit.check" for r in rows)
    costs = sorted(s["mspt"] for s in samples)
    return {
        "events": len(rows),
        "impacts": len(hits),
        "hits": sum(hits),
        "damage": numbers(actor_damage),
        "hpLost": numbers(lost),
        "effective": numbers(dealt),
        "dps": rates(dealt),
        "dtps": rates(lost),
        "blocked": numbers(guarded),
        "absorbed": numbers(absorbed),
        "healAttempted": numbers(healing),
        "diedAt": died_at,
        "skillStarts": skills,
        "checks": count,
        "hitRatio": round(sum(hits) / count, 4) if count else None,
        "ttkSeconds": {k: t / 20 for k, t in died_at.items()},
        "movement": distances,
        "peakMeanMspt": round(max(costs, default=0), 3),
        "p95MeanMspt": round(costs[math.ceil(0.95 * len(costs)) - 1], 3)
        if costs
        else None,
        "peakEntities": max((s.get("nearby", 0) for s in samples), default=0),
        "lastEntities": samples[-1].get("nearby") if samples else None,
        "peakProjectiles": max(
            (len(s.get("projectiles", [])) for s in samples), default=0
        ),
        "minFps": min((s["fps"] for s in samples), default=0),
    }


class Case:
    def __init__(self, client, suite, case, root, output, record, resources=None):
        self.client = client
        self.call = client.call
        self.suite = suite
        self.case = case
        self.root = root
        self.output = output
        self.output.mkdir(exist_ok=False, parents=True)
        self.record = record
        self.prefix = "r" + uuid.uuid4().hex[:12]
        self.results = {
            "id": case["id"],
            "title": case["title"],
            "ok": False,
            "checks": [],
            "frames": [],
            "actions": [],
        }
        self.context = {"result": {}, "frames": {}}
        self.rows = []
        self.tracing = False
        self.t = 0
        self.file = None
        self.resources = resources or {"entities": {}, "effects": {}, "timelines": {}}
        self.settings = case.get("presentation", {})
        self.log = None
        self.continuous = self.settings.get("timing") == "network"

    def action(self, action):
        params = spec.resolve(action, self.context)
        op = params.pop("op")
        alias = params.pop("as", None)
        params.pop("at", None)
        self.results["actions"].append(
            {"tick": self.t if self.tracing else None, "op": op, "args": dict(params)}
        )
        if op == "paste":
            params["template"] = spec.local(self.root, params["template"])
            if "markers" in params:
                params["markers"] = spec.local(self.root, params["markers"])
            out = self.client.paste(**params)
        elif op == "check":
            rows = []
            if "event" in params["expect"]:
                page = self.call("events", limit=2048)
                spec.require(
                    self.tracing and not page["droppedFromWindow"],
                    "Inline check requires a complete, live trace",
                )
                rows = page["rows"]
            check = spec.assess(params["expect"], self.context, rows)
            if not check["ok"]:
                check.setdefault("differenceTick", self.t)
            self.results["checks"].append(check)
            out = self.results["checks"][-1]
        else:
            out = self.call(op, **params)
        if alias:
            self.context["result"][alias] = out
        return out

    def snap(self, tag, key=True, view=None):
        server = self.call("inspect")
        wait = {}
        if self.log and self.log.auto and tag != "failure" and not view:
            for rule in self.case["expect"]:
                if "sync" in rule and self.t in rule["ticks"]:
                    actor = rule["sync"]
                    frame = server.get(actor, {}).get("state", {}).get("frame", -1)
                    if frame >= 0:
                        wait[actor] = frame
        raw = self.call(
            "photo",
            name=self.prefix + "_" + tag,
            frames=6 if key else 3,
            **({"sync": wait} if wait else {}),
        )
        file = Path(raw.pop("file"))
        dest = self.output / (tag + ".png")
        shutil.copyfile(file, dest)
        info = {
            "file": dest.name,
            "tick": self.t,
            "client": raw,
            "server": server,
            "key": key,
        }
        if view:
            self.context.setdefault("views", {}).setdefault(view, {})[str(self.t)] = (
                info
            )
        elif tag == "failure":
            self.context["failure"] = info
        else:
            self.context["frames"][str(self.t)] = info
        self.results["frames"].append(
            {
                "file": dest.name,
                "tick": self.t,
                "key": key,
                "view": view,
                "observer": raw.get("observer"),
                "renderFrame": raw.get("frame"),
            }
        )
        return info

    def start(self):
        case = self.case
        start = self.call("reset", style=case.get("style", "reef"))
        spec.require(
            start["frozen"] and start["tick"] == 0, "Reset did not freeze at t=0"
        )
        for step in case.get("setup", []):
            self.action(step)
        camera = case.get("camera", self.suite.get("camera"))
        if camera:
            camera = spec.resolve(camera, self.context)
            self.call("camera", **camera)
            self.context["camera"] = camera
        self.context["initial"] = self.call("inspect")
        self.log = ClientLog(self.client, self.settings, start)
        self.log.begin()
        trace = self.call(
            "trace",
            name=self.prefix,
            every=case.get("every", 1),
            **self.log.trace_options(),
        )
        self.file = Path(trace["file"])
        self.tracing = True
        self.context["zero"] = trace["zero"]
        actions = {}
        for item in case.get("timeline", []):
            actions.setdefault(item["at"], []).append(item)
        keys = set(case.get("frames", []))
        capture = case.get("capture", {})
        if "interval" in capture:
            keys.update(range(0, case["ticks"] + 1, capture["interval"]))
        events = capture.get("events", [])
        views = capture.get("views", {})
        limit = capture.get("limit", 120)
        matches = 0
        stamps = keys | set(actions) | {case["ticks"]}
        replay_at = self.settings.get("replay", {}).get("at")
        if replay_at is not None:
            stamps.add(replay_at)
        if self.record:
            spec.require(
                not self.continuous,
                "Use client.frame captures instead of tick-by-tick recording in continuous mode",
            )
            spec.require(
                case["ticks"] <= 600, "Recording limited to 600 ticks per case"
            )
            stamps.update(range(case["ticks"] + 1))
        for deadline in sorted(stamps):
            while True:
                triggered = False
                if deadline > self.t:
                    options = {"until": events} if events and matches < limit else {}
                    if self.continuous:
                        options["continuous"] = True
                    response = self.call("step", ticks=deadline - self.t, **options)
                    if self.continuous:
                        spec.require(
                            response.get("mode") == "continuous"
                            and response.get("frozen") is True,
                            "GameBridge did not confirm continuous stepping",
                        )
                        self.context["continuous"] = response
                    spec.require(
                        0 < response["ticks"] <= deadline - self.t, "Invalid step size"
                    )
                    self.t += response["ticks"]
                    spec.require(
                        response["tick"] == trace["zero"] + self.t,
                        "Game clock drift at " + str(self.t),
                    )
                    if "match" in response:
                        triggered = True
                        matches += 1
                        self.results.setdefault("triggers", []).append(
                            response["match"]
                        )
                for item in actions.get(self.t, []):
                    self.action(item)
                    if item["op"] == "camera":
                        camera = {
                            k: v for k, v in item.items() if k not in ("at", "op", "as")
                        }
                if self.t == replay_at:
                    self.log.replay(self.context)
                key = self.t in keys or triggered
                if self.record or key:
                    tag = f"t{self.t:04d}"
                    self.snap(tag, key)
                    if key and views:
                        for name, settings in views.items():
                            self.call("camera", **settings)
                            self.snap(tag + "_" + name, True, name)
                        self.call("camera", **camera)
                if self.t == deadline:
                    break
        self.context["final"] = self.call("inspect")
        self.log.finish()

    def close_trace(self):
        if self.tracing:
            self.tracing = False
            info = self.call("trace", stop=True)
            dest = self.output / "events.jsonl"
            shutil.copyfile(self.file, dest)
            self.rows = [json.loads(line) for line in dest.read_bytes().splitlines()]
            spec.require(
                info["total"] == len(self.rows) > 0
                and self.rows[0]["event"] == "begin",
                "Incomplete event log",
            )
            for i, r in enumerate(self.rows, 1):
                spec.require(r["seq"] == i, "Event sequence gap")
                spec.require(
                    r["tick"] == r["gameTime"] - self.rows[0]["gameTime"],
                    "Timebase mismatch",
                )

    def correlate(self):
        if not self.log or not self.rows:
            return
        client = self.log.archive(self.rows, self.output)
        if (
            not self.settings
            and not any(r["event"] == "timeline" for r in self.rows)
            and not client["events"]
        ):
            return
        detail = evidence.analyse(self.rows, client, self.resources, self.settings)
        detail["clientLog"] = {k: v for k, v in client.items() if k != "events"}
        for problem in detail["failures"] + detail["unverified"]:
            if (
                not problem.get("screenshot")
                and self.results["frames"]
                and problem.get("caseTick") is not None
            ):
                f = min(
                    self.results["frames"],
                    key=lambda v: abs(v["tick"] - problem["caseTick"]),
                )
                problem.update(nearestFrame=f["file"], nearestTick=f["tick"])
        self.results["presentation"] = detail["summary"]
        if self.settings and detail["failures"]:
            self.results["ok"] = False
        save(self.output / "evidence.json", detail)

    def differences(self):
        problems = []
        for check in self.results["checks"]:
            if check["ok"]:
                continue
            tick = check.get("differenceTick", self.t)
            rule = check["rule"]
            who = rule.get("actor", rule.get("sync"))
            events = [
                r for r in self.rows if r["event"] == "timeline" and r["tick"] <= tick
            ]
            if rule.get("event") == "damage":
                source = next(
                    (
                        r["data"].get("source")
                        for r in self.rows
                        if r["event"] == "damage"
                        and r["tick"] == tick
                        and (not who or who == r["actor"])
                    ),
                    None,
                )
                who = source or who
            if who:
                events = [r for r in events if r["actor"] == who]
            row = next((r for r in events if r["seq"] == check.get("eventSeq")), None)
            if not row and events and len({r["actor"] for r in events}) == 1:
                row = events[-1]
            problem = {
                "caseTick": tick,
                "field": "combat.assertion",
                "expected": rule,
                "actual": check.get("error", check.get("actual")),
                "actor": who,
                "timeBasis": "first_difference"
                if "differenceTick" in check
                else "assertion_end",
            }
            if row:
                d = row["data"]
                problem.update(
                    actor=row["actor"],
                    entityUUID=d.get("entityUUID"),
                    clip=d["clip"],
                    cast=d["cast"],
                )
            problems.append(problem)
        if self.results.get("error"):
            problems.append(
                {
                    "caseTick": self.t,
                    "field": "execution",
                    "expected": "complete case",
                    "actual": self.results["error"],
                }
            )
        for p in problems:
            if self.results["frames"]:
                f = min(
                    self.results["frames"], key=lambda v: abs(v["tick"] - p["caseTick"])
                )
                p.update(nearestFrame=f["file"], nearestTick=f["tick"])
        self.results["differences"] = sorted(problems, key=lambda p: p["caseTick"])
        first = self.results.get("presentation", {}).get("firstDifference")
        if first:
            problems.append(first)
        self.results["firstDifference"] = min(
            problems,
            key=lambda p: p["caseTick"] if p.get("caseTick") is not None else self.t,
            default=None,
        )

    def run(self):
        start = time.monotonic()
        save(self.output / "input.json", self.case)
        try:
            try:
                self.start()
            finally:
                self.close_trace()
            for rule in self.case["expect"]:
                self.results["checks"].append(
                    spec.assess(rule, self.context, self.rows)
                )
            self.results["ok"] = self.results["combatOK"] = bool(
                self.results["checks"]
            ) and all(c["ok"] for c in self.results["checks"])
            self.correlate()
            if self.record:
                from .report import encode_clip

                self.results["video"] = encode_clip(
                    self.output, [f for f in self.results["frames"] if not f["view"]]
                )
        except Exception as err:  # noqa: BLE001 - keep the failed case as a report and continue independent cases
            self.results.update(ok=False, error=f"{type(err).__name__}: {err}")
            self.results["interruptedAt"] = self.t
            if self.rows and self.log and "presentation" not in self.results:
                try:
                    self.correlate()
                except Exception as detail:  # noqa: BLE001 - do not replace the original failure with an evidence error
                    self.results["evidenceError"] = str(detail)
        if not self.results["ok"]:
            try:
                self.snap("failure")
            except Exception as err:  # noqa: BLE001 - a failed emergency capture must preserve the first error
                self.results["captureError"] = str(err)
            log = self.client.run / "stdout.log"
            if log.is_file():
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 96000))
                    (self.output / "server-tail.log").write_bytes(stream.read())
        self.results["metrics"] = metrics(self.rows)
        self.differences()
        self.results["seconds"] = round(time.monotonic() - start, 2)
        self.results["ticks"] = self.t
        self.results["verdict"] = verdict(self.results)
        save(self.output / "state.json", self.context)
        save(self.output / "result.json", self.results)
        return self.results


def verdict(case):
    if not case.get("ok"):
        return "failed"
    state = case.get("presentation", {}).get("state")
    if state in ("unverified", "failed"):
        return "partial"
    if state == "observed":
        return "observed"
    return "passed"


def execute(
    path,
    name="lab",
    *,
    only=None,
    record=None,
    output=None,
    repeat=1,
    keep=False,
    client=None,
):
    from .report import report

    if Path(path).name == "manifest.json" and Path(path).parent.name == "replay":
        from .barrage_run import is_run, replay_run

        root = Path(path).resolve().parents[1]
        if is_run(root):
            return replay_run(root, output or root.parent)
    suite = spec.expand(path)
    if "barrage" in suite:
        from .barrage_run import inputs, regress

        spec.require(
            not record and not keep and repeat == 1,
            "Offline barrage runs do not accept record, keep or repeat",
        )
        return regress(inputs(suite, only=only), output or Path(path).resolve().parents[1] / "out")
    cases = [c for c in suite["cases"] if not only or c["id"] in only]
    known = {c["id"] for c in cases}
    spec.require(
        known and (not only or not set(only) - known), "Unknown case selection"
    )
    spec.require(not record or not set(record) - known, "Unknown recording selection")
    spec.integer(repeat, 1, 100)
    client = client or toolkit()(name)
    status = client.call("status")
    spec.require(status["protocol"] == 1, "GameBridge protocol mismatch")
    for c in cases:
        if c.get("presentation", {}).get("timing") == "network":
            spec.require(
                "continuous"
                in status.get("capabilities", {}).get("step", {}).get("actions", []),
                "This suite needs continuous stepping. Rebuild GameBridge.",
            )
            spec.require(
                not record or c["id"] not in record,
                "Remove --record for continuous mode",
            )
    input_dir = Path(path).resolve().parent
    if Path(path).name == "suite.json" and (input_dir / "manifest.json").is_file():
        preflight = replay.check(input_dir, client=client, status=status)
        spec.require(
            preflight["ok"],
            "Replay dependencies changed before reset: "
            + str(preflight["changes"][:3]),
        )
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    folder = Path(output or Path(path).resolve().parents[1] / "out").resolve() / run_id
    folder.mkdir(parents=True, exist_ok=False)
    data = {
        "id": suite["id"],
        "title": suite["title"],
        "run": run_id,
        "profile": status["profile"],
        "seed": status["seed"],
        "jars": len(client.meta["mods"]),
        "session": client.meta["session"],
        "cases": [],
        "expected": len(cases) * repeat,
    }
    save(folder / "environment.json", {**client.meta, "status": status})
    source = folder / "replay"
    manifest, resources = replay.archive(
        path,
        suite,
        folder,
        client,
        status,
        [case["id"] for case in cases],
        repeat,
        record,
    )
    data["replayRevision"] = manifest["revision"]
    data["seedText"] = manifest["environment"]["seed"]
    data["versions"] = manifest["catalog"]["mods"]
    print(f"Report {folder}", file=sys.stderr, flush=True)
    for turn in range(repeat):
        for case in cases:
            key = case["id"] + (f"-{turn + 1:03d}" if repeat > 1 else "")
            runner = Case(
                client,
                suite,
                case,
                source,
                folder / key,
                record and case["id"] in record,
                resources,
            )
            item = runner.run()
            item["folder"] = key
            data["cases"].append(item)
            outcome = item["verdict"].upper()
            print(
                outcome,
                key,
                item["title"],
                item.get("error", ""),
                file=sys.stderr,
                flush=True,
            )
            save(folder / "progress.json", data)
    summarize(data)
    save(folder / "results.json", data)
    from .audit import seal

    seal(folder)
    report(folder, data)
    if not keep and data["ok"]:
        client.call("reset")
    return {
        "ok": data["ok"],
        "verdict": data["verdict"],
        "passed": data["passed"],
        "total": data["expected"],
        "combatPassed": data["combatPassed"],
        "verified": data["verified"],
        "allVerified": data["allVerified"],
        "unverified": data["unverified"],
        "presentation": data["presentation"],
        "report": str(folder / "index.html"),
    }


def summarize(data):
    cases = data["cases"]
    # 'ok' preserves the legacy process contract. Partial results never increment the total of verified cases.
    data["ok"] = len(cases) == data["expected"] and all(c["ok"] for c in cases)
    data["combatPassed"] = sum(bool(c.get("combatOK")) for c in cases)
    data["presentation"] = dict(
        Counter(c.get("presentation", {}).get("state", "not_applicable") for c in cases)
    )
    data["passed"] = data["verified"] = sum(
        c["verdict"] in ("observed", "passed") for c in cases
    )
    data["unverified"] = sum(c["verdict"] == "partial" for c in cases)
    data["allVerified"] = data["verified"] == data["expected"]
    data["verdict"] = next(
        (
            v
            for v in ("failed", "partial", "observed")
            if any(c["verdict"] == v for c in cases)
        ),
        "passed",
    )
