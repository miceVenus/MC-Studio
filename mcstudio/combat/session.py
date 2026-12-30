"""Join independently authored tracks and observations on the cast-local clock."""

from copy import deepcopy

from studio_common import evidence
from studio_common.mcp import resolve
from studio_common.project import read, revision

from .clock import Clock, check, fields, name, tick
from .components import Registry
from .native import NativeTrace
from .preview import projection, validate_guides

IDENTITY = ("actor", "cast", "dimension", "startGameTime")


def _identity(instance):
    fields(instance, "/instance", IDENTITY)
    for key in ("actor", "dimension", "cast"):
        value = instance[key]
        check(
            (isinstance(value, str) and value) or (key == "cast" and type(value) is int),
            f"/instance/{key}",
            "nonempty identifier",
            value,
        )
    t = instance["startGameTime"]
    check(type(t) is int and 0 <= t <= 2**53 - 1, "/instance/startGameTime", "world tick", t)


def _pair(workspace, base, view, path):
    fields(view, path, ("camera", "player", "overlay"), ("sha256",))
    try:
        paths, _ = evidence.read_pair(base, view, resolve)
    except (OSError, ValueError) as exc:
        check(
            False,
            path,
            "a verified pair under the declared path base",
            str(exc),
            f"Check the original recording. {exc}",
            "invalid_capture",
        )
    # Output frames use the project root so indexes never lose the scene directory.
    return {**view, **{k: p.relative_to(workspace).as_posix() for k, (p, _) in paths.items()}}


class Session:
    def __init__(self, root, source, adapters=None):
        fields(
            source,
            "",
            ("format", "id", "owner", "instance", "seed", "events", "tracks"),
            ("components", "anchors", "trace", "camera", "imports"),
        )
        check(source["format"] == "mcstudio.combat/1", "/format", "mcstudio.combat/1", source["format"])
        name(source["id"], "/id", qualified=True)
        name(source["owner"], "/owner")
        _identity(source["instance"])
        check(type(source["seed"]) is int, "/seed", "integer", source["seed"])
        self.root = root
        self.source = source
        self.clock = Clock(source["events"])
        self.tracks = list(self.clock.tracks(source["tracks"]))
        self.registry = Registry(source.get("components", []), adapters)
        self.anchors = source.get("anchors", {})
        check(isinstance(self.anchors, dict), "/anchors", "map of world positions", self.anchors)
        for key, point in self.anchors.items():
            check(
                isinstance(point, list) and len(point) == 3 and all(type(x) in (int, float) for x in point),
                f"/anchors/{key}",
                "[x,y,z] in blocks",
                point,
            )
        self.native = NativeTrace(root, source["trace"], self.clock) if "trace" in source else None
        self.revision = revision({"source": source, "model": self.native.revision if self.native else None})
        self.meta = dict(
            skill=source["id"],
            revision=self.revision,
            owner=source["owner"],
            instance=source["instance"],
            seed=source["seed"],
            events=self.clock.events,
        )
        self.observed = {}
        self.evidence = {"status": "unobserved"}

    def _attach(self, path):
        filename = resolve(self.root, path)
        doc = read(filename)
        base = evidence.capture_root(doc, filename, self.root)
        fields(
            doc,
            "/capture",
            ("format", "skill", "revision", "instance", "synthetic"),
            ("frames", "trace", "pathBase"),
        )
        check(doc["format"] == "mcstudio.capture/1", "/capture/format", "mcstudio.capture/1", doc["format"])
        _identity(doc["instance"])
        for key in ("skill", "instance"):
            check(
                doc[key] == self.meta[key],
                f"/capture/{key}",
                self.meta[key],
                doc[key],
                "Select a capture of this exact skill and cast.",
                "cast_mismatch",
            )
        check(type(doc["synthetic"]) is bool, "/capture/synthetic", "boolean", doc["synthetic"])
        self.evidence = dict(
            source=path,
            revision=doc["revision"],
            status=evidence.status(doc, self.revision),
            synthetic=doc["synthetic"],
            pathBase="workspace",
        )
        if doc["revision"] != self.revision:
            return None
        for index, row in enumerate(doc.get("frames", [])):
            where = f"/capture/frames/{index}"
            fields(row, where, ("observations",), ("tick", "gameTime", "view"))
            check(("tick" in row) != ("gameTime" in row), where, "tick or gameTime", list(row))
            t = row["tick"] if "tick" in row else row["gameTime"] - doc["instance"]["startGameTime"]
            tick(t, where)
            check(t not in self.observed, where, "one observation set per tick", t)
            check(
                isinstance(row["observations"], list), where + "/observations", "array", row["observations"]
            )
            if "view" in row:
                row["view"] = _pair(self.root, base, row["view"], where + "/view")
            self.observed[t] = row
        if "trace" in doc:
            capture = doc["trace"]
            check(self.native is not None, "/capture/trace", "a declared native trace", None)
            for key, value in {**doc["instance"], "revision": self.native.revision}.items():
                check(capture.get(key) == value, f"/capture/trace/{key}", value, capture.get(key))
            check(
                capture.get("synthetic", False) == doc["synthetic"],
                "/capture/trace/synthetic",
                doc["synthetic"],
                capture.get("synthetic", False),
            )
            return capture

    def prepare(self, mode=None, target=None, capture=None):
        native_capture = self._attach(capture) if capture else None
        sockets = set(self.anchors)
        if self.native:
            self.native.run(native_capture)
            check(
                not sockets.intersection(self.native.sockets),
                "/anchors",
                "no duplicate native sockets",
                sorted(sockets.intersection(self.native.sockets)),
            )
            sockets |= self.native.sockets
            self.meta["trace"] = self.native.meta
        self.registry.prepare(self.tracks, sockets, mode, target, cast=self.meta)
        if "camera" in self.source:
            projection(self.source["camera"])
        for track in self.tracks:
            for field in ("recipe", "data"):
                validate_guides(track.get(field), sockets, track["path"] + "/" + field)

    def _inputs(self, t):
        native = self.native.at(t) if self.native else None
        sockets = dict(self.anchors)
        if native:
            sockets.update({key: value["pos"] for key, value in native["sockets"].items()})
        return native, sockets

    def _context(self, track, t):
        native, sockets = self._inputs(t)
        return deepcopy(
            dict(
                track=track,
                tick=t,
                localTick=t - track["startTick"],
                **self.meta,
                sockets=sockets,
                trace=native,
            )
        )

    def sample(self, ticks):
        samplers = {r["id"]: self.registry.sampler(r, self._context) for r in self.tracks}
        frames = {}
        for t in sorted(set(ticks)):
            native, sockets = self._inputs(t)
            active = []
            upstream = {}
            for row in self.tracks:
                start, end = row["startTick"], row["endTick"]
                if not (t == start if end is None else start <= t < end):
                    continue
                sample = samplers[row["id"]]
                item = dict(row, localTick=t - start)
                if "component" in row:
                    for socket in self.registry.specs[row["component"]]["sockets"]:
                        check(
                            socket in sockets,
                            row["path"],
                            socket,
                            t,
                            "Include this tick in the native trace window.",
                        )
                if sample:
                    item["sample"] = sample(t, upstream)
                upstream[row["id"]] = item.get("sample", item.get("recipe", item.get("data", {})))
                validate_guides(upstream[row["id"]], sockets, row["path"])
                active.append(item)
            observed = self.observed.get(t)
            events = [key for key, when in self.clock.events.items() if when == t]
            frames[t] = dict(
                tick=t,
                gameTime=self.source["instance"]["startGameTime"] + t,
                events=events,
                tracks=active,
                sockets=sockets,
                trace=native,
                observation=observed,
                evidence=self.evidence["status"]
                if observed or (native and native["observations"])
                else "unobserved",
            )
        return [frames[t] for t in ticks]
