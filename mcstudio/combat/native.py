"""Narrow, lazy adapters for the independently usable EntityStudio APIs."""

from zipfile import ZipFile

from studio_common.mcp import resolve
from studio_common.project import loads, read

from .clock import Clock, Problem, check, fields


def import_markers(root, relative, clip, source):
    from entitystudio.exchange import inspect_package

    path = resolve(root, relative)
    with path.open("rb") as stream:
        info = inspect_package(stream)
        with ZipFile(stream) as package:
            timeline = loads(package.read("timeline.json").decode("utf-8"))
    check(clip in timeline["clips"], "/clip", list(timeline["clips"]), clip)
    events = source["events"]
    current = Clock(events).events if events else {}
    origins = source.setdefault("imports", {})
    imported = []
    for i, row in enumerate(timeline["clips"][clip]["events"]):
        if row["track"] != "marker":
            continue
        key, t = row["id"], row["tick"]
        origin = f"{relative}!/timeline.json/clips/{clip}/events/{i}/tick"
        if key in current and current[key] != t:
            raise Problem(
                "event_conflict",
                f"/events/{key}",
                {"path": f"/events/{key}", "tick": current[key]},
                {"path": origin, "tick": t},
                "Reconcile both declarations before importing.",
            )
        if key not in current:
            events[key] = t
            origins[key] = dict(path=origin, entity=info["entity"], revision=info["revision"], tick=t)
            imported.append(key)
    check(
        any(e["track"] == "marker" for e in timeline["clips"][clip]["events"]),
        "/clip",
        "clip with marker events",
        clip,
    )
    return imported


class NativeTrace:
    """Use the native root, rig, socket, collision, and evidence evaluators without copying their math."""

    def __init__(self, root, spec, clock):
        from entitystudio.schema import revision
        from entitystudio.timeline import schedule

        fields(spec, "/trace", ("source", "plan"), ("hit", "duration"))
        self.model = read(resolve(root, spec["source"]))
        self.revision = revision(self.model)
        self.plan = dict(spec["plan"])
        for key in ("hit", "duration"):
            if key in spec:
                value = clock.resolve(spec[key], f"/trace/{key}")
                check(
                    key not in self.plan or self.plan[key] == value,
                    f"/trace/plan/{key}",
                    {"path": f"/events/{spec[key]}", "tick": value},
                    self.plan.get(key),
                    "Remove the duplicate numeric declaration from the trace plan.",
                    "event_conflict",
                )
                self.plan[key] = value
        clip = self.plan.get("animation", self.model["attack"]["clip"])
        opts = {k: self.plan[k] for k in ("hit", "duration", "stage") if k in self.plan}
        self.length = schedule(self.model, clip, **opts)["length"]
        self.attack = self.plan.get("attack", {})
        self.start, self.end = self.attack.get("window", [0, self.length])
        self.bones = [b["name"] for b in self.model["bones"]]

    def run(self, capture):
        from entitystudio.combat_trace import inspect

        self.captures = [capture] if capture else []
        self.inspect = inspect
        report = self._through(self.end)
        self.frames = {f["tick"]: f for f in report["frames"]}
        self.sockets = set(report["frames"][0]["sockets"])
        self.meta = {
            k: report[k] for k in ("entity", "revision", "animation", "window", "policy", "evidence")
        }
        self.meta["bones"] = self.bones
        self.extra = 0

    def _through(self, end):
        plan = dict(self.plan, attack=dict(self.attack, window=[self.start, end]))
        return self.inspect(self.model, plan, captures=self.captures)

    def at(self, t):
        if not self.start <= t <= self.end:
            return None
        key = round(t, 9)
        if key not in self.frames:
            # An off-grid endpoint is evaluated exactly, with the same history as an isolated seek.
            self.extra += 1
            check(
                self.extra <= 32,
                "/ticks",
                "up to 32 off-grid trace samples",
                self.extra,
                "Increase plan.sampling.substeps or split this request.",
            )
            self.frames[key] = self._through(key)["frames"][-1]
        return self.frames[key]
