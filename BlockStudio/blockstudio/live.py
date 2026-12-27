"""Local NeoForge sandbox client, with real placement, bounded reads and delta updates."""

from __future__ import annotations

import base64
import itertools
import math
import os
import subprocess
import time
import uuid
from pathlib import Path

from . import nbt
from .common import FORMAT, VERSION, StudioError, integer, items, load, number, require, resource, save
from .compiler import Compiled
from .runtime import gradle
from .state import State, add, corners, pos, scale, within
from .templates import template

CLIENT_OPTIONS = """version:3955
onboardAccessibility:false
pauseOnLostFocus:false
tutorialStep:none
joinedFirstServer:true
skipMultiplayerWarning:true
showAutosaveIndicator:false
soundCategory_master:0.0
soundCategory_music:0.0
musicFrequency:0
renderDistance:12
simulationDistance:5
maxFps:45
enableVsync:false
fov:0.0
fullscreen:false
bobView:false
clouds:false
particles:2
entityShadows:true
"""


def start(folder, *, client_index=None, show=False, timeout=240, **options):
    """Start a new disposable server or integrated client, using only an existing local asset index."""
    root = Path(folder).resolve()
    require(
        not root.exists() or (root.is_dir() and not any(root.iterdir())),
        "Use a fresh session directory",
        "output_conflict",
        path=str(root),
    )
    root.mkdir(parents=True, exist_ok=True)
    cwd, env, args = gradle(**options)
    args.extend([f"-PliveDir={root}", f"-PcatalogFile={root / 'live.json'}"])
    if client_index:
        index = Path(client_index).resolve()
        require(
            index.is_file() and index.suffix == ".json", "Provide the local launcher asset index JSON", "java"
        )
        args.append(f"-PclientIndex={index}")
        if show:
            args.append("-PshowClient")
        save(root / "client/options.txt", CLIENT_OPTIONS)
        save(root / "client/config/fml.toml", "versionCheck = false\n")
        args.append("runClientSandbox")
    else:
        args.extend(["-Pprobe", "runGameTestServer"])
    log = root / "log.txt"
    with log.open("wb") as sink:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=sink,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (root / "ready.json").is_file():
            return {
                **load(root / "ready.json"),
                "session": str(root),
                "log": str(log),
                "catalog": str(root / "live.json"),
            }
        if proc.poll() is not None:
            raise StudioError(
                "java", "Sandbox exited during startup", log=str(log), exit_code=proc.returncode
            )
        time.sleep(0.25)
    # A late startup will consume the stop request. Never kill a user-selected game process.
    save(root / "request.json", {"id": uuid.uuid4().hex, "action": "stop"})
    raise StudioError("timeout", "Sandbox startup timed out", log=str(log))


class Session:
    def __init__(self, folder, timeout=120):
        self.root = Path(folder).resolve()
        self.ready = load(self.root / "ready.json")
        require(self.ready.get("format") == "blockstudio.live/1", "Not a BlockStudio test session", "session")
        self.timeout = timeout

    def _running(self):
        require(not (self.root / "stopped.json").exists(), "Sandbox is stopped", "session")
        # A crashed JVM cannot write stopped.json. Check the Gradle completion marker, too.
        log = self.root / "log.txt"
        if log.is_file():
            with log.open("rb") as file:
                file.seek(max(0, log.stat().st_size - 2000))
                tail = file.read()
            require(
                b"BUILD FAILED" not in tail and b"BUILD SUCCESSFUL" not in tail,
                "Game process has exited",
                "session",
                log=str(log),
            )

    def request(self, action, *, template_bytes=None, **payload):
        root = self.root
        self._running()
        key = uuid.uuid4().hex
        reply = root / (key + ".reply.json")
        request = root / "request.json"
        # The single mailbox serializes independent command-line clients.
        lock = root / "client.lock"
        try:
            fd = os.open(lock, os.O_CREAT | os.O_WRONLY | os.O_EXCL)
        except FileExistsError as exc:
            raise StudioError("busy", "Another sandbox request is pending", path=str(lock)) from exc
        try:
            require(not request.exists(), "Sandbox has a queued request", "busy")
            if template_bytes:
                save(root / (key + ".nbt"), template_bytes)
            save(request, {"id": key, "action": action, **payload})
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                if reply.is_file():
                    response = load(reply)
                    require(
                        response.get("id") == key and response.get("ok"),
                        response.get("error", "Bad reply"),
                        "session",
                        applied=response.get("applied", 0),
                    )
                    return {k: v for k, v in response.items() if k not in ("ok", "id")}
                self._running()
                time.sleep(0.04)
            raise StudioError(
                "timeout", "No sandbox reply", action=action, log=str(root / "log.txt"), request=key
            )
        finally:
            os.close(fd)
            lock.unlink(missing_ok=True)

    def push(self, scene, *, base=None, at=None, region=None):
        require(
            scene.source.get("data_version", VERSION) == VERSION, "Migrate scene before placement", "version"
        )
        origin = scene.origin if at is None else pos(at)
        if base is not None:
            require(
                scene.size == base.size and (at is not None or base.origin == scene.origin),
                "Delta updates require the same bounds and origin",
                "session",
            )
        low = (0, 0, 0)
        high = tuple(n - 1 for n in scene.size)
        if region is not None:
            require(len(region) == 6, "Region is x0 y0 z0 x1 y1 z1")
            low, high = corners(pos(region[:3]), pos(region[3:]))
            require(
                within(low, scene.size) and within(high, scene.size), "Region outside scene", "out_of_bounds"
            )

        def included(p):
            return all(a <= v <= b for v, a, b in zip(p, low, high))

        diff = Compiled(scene.source, scene.size, scene.catalog)
        for p, c in scene.grid.items():
            if not included(p):
                continue
            prev = base.grid.get(p) if base is not None else None
            if prev is None or (c.state, c.nbt) != (prev.state, prev.nbt):
                diff.grid[p] = c
        restore = (
            sorted(p for p in base.grid if p not in scene.grid and included(p)) if base is not None else []
        )
        require(len(diff.grid) + len(restore) <= 500000, "Push a smaller --region", "limit")
        doc = template(diff)
        doc["restore"] = restore
        result = self.request("place", template_bytes=nbt.encode(doc), origin=origin)
        return {
            **result,
            "origin": origin,
            "changed": len(diff.grid),
            "restore_requested": len(restore),
            "skipped_entities": len(scene.entities),
        }

    def audit(self, scene, *, at=None, region=None, limit=16):
        """Read back each placed cell. Ignore extra runtime-only NBT fields and omitted terrain."""
        from collections import Counter
        from functools import lru_cache

        integer(limit, 0, 256)
        origin = scene.origin if at is None else pos(at)
        if region is None:
            low, high = (0, 0, 0), tuple(n - 1 for n in scene.size)
        else:
            require(len(region) == 6, "Region is x0 y0 z0 x1 y1 z1")
            low, high = corners(pos(region[:3]), pos(region[3:]))
            require(
                within(low, scene.size) and within(high, scene.size), "Region outside scene", "out_of_bounds"
            )

        def contains(value, actual):
            if isinstance(value, dict) and "$type" not in value:
                return isinstance(actual, dict) and all(
                    k in actual and contains(v, actual[k]) for k, v in value.items()
                )
            if isinstance(value, (tuple, list)):
                if not value and isinstance(actual, dict) and actual.get("$type") == "list":
                    return not actual["value"]
                return (
                    isinstance(actual, (tuple, list))
                    and len(value) == len(actual)
                    and all(contains(a, b) for a, b in zip(value, actual))
                )
            return value == actual

        @lru_cache(8192)
        def expected(state):
            info = scene.catalog.physical(state)
            return str(State.make(state.id, info["state"])), info

        def shapes(boxes, factor):
            return sorted(tuple(round(v * factor, 5) for v in box) for box in boxes)

        diffs = Counter()
        ids = Counter()
        samples = []
        physical = []
        n = entities = batches = air = invalid = 0
        block_light = Counter()
        sky_light = Counter()
        coordinates = iter(sorted(p for p in scene.grid if all(a <= k <= b for a, k, b in zip(low, p, high))))
        while chunk := list(itertools.islice(coordinates, 4096)):
            world = [add(p, origin) for p in chunk]
            read = self.read(world)["cells"]
            require(len(read) == len(chunk), "Incomplete world read", "session")
            batches += 1
            for p, q, entry in zip(chunk, world, read):
                require(tuple(entry["world"]) == q, "World query order changed", "session", pos=p, world=q)
                c = scene.grid[p]
                n += 1
                air += int(c.state.air)
                block_light[entry["light"]] += 1
                sky_light[entry["sky"]] += 1
                text, info = expected(c.state)
                errors = []
                if text != entry["state"]:
                    errors.append("state")
                if c.nbt is not None:
                    entities += 1
                    data = {k: v for k, v in c.nbt.items() if k not in ("x", "y", "z")}
                    if not contains(data, entry.get("nbt")):
                        errors.append("nbt")
                if errors:
                    invalid += 1
                    diffs.update(errors)
                    ids[(text, entry["state"])] += 1
                    if len(samples) < limit:
                        samples.append(
                            {
                                "pos": p,
                                "world": q,
                                "group": c.group,
                                "node": c.node,
                                "reason": errors,
                                "expected": text,
                                "actual": entry["state"],
                            }
                        )
                    continue
                changes = []
                if "collision" in info and shapes(info["collision"], 1) != shapes(entry["collision"], 16):
                    changes.append("collision")
                if "light" in info and entry["emission"] != info["light"]:
                    changes.append("emission")
                if changes:
                    diffs.update(changes)
                    if len(physical) < limit:
                        physical.append(
                            {
                                "world": q,
                                "state": text,
                                "reason": changes,
                                "collision": entry["collision"],
                                "emission": entry["emission"],
                            }
                        )
        require(n > 0, "No explicit placement records in region", "empty_scene")
        return {
            "id": scene.id,
            "origin": origin,
            "region": [low, high],
            "project_revision": scene.project_revision,
            "batches": batches,
            "records": n,
            "air": air,
            "block_entities": entities,
            "matched": n - invalid,
            "placement_matches": invalid == 0,
            "differences": dict(diffs),
            "examples": samples,
            "transitions": [{"expected": a, "actual": b, "count": n} for (a, b), n in ids.most_common(limit)],
            "physical_examples": physical,
            "block_light": dict(sorted(block_light.items())),
            "sky_light": dict(sorted(sky_light.items())),
            "skipped_entities": len(scene.entities),
        }

    def read(self, points):
        coords = [pos(p) for p in items(points)]
        require(1 <= len(coords) <= 4096, "Use 1–4096 points", "limit")
        response = self.request("read", points=coords)
        for record in response["cells"]:
            record["state"] = str(State.make(record["id"], record["properties"]))
            if "nbt" in record:
                record["nbt"] = nbt.decode(base64.b64decode(record["nbt"], validate=True))
        return response

    def pull(self, region, id, *, air=False):
        require(len(region) == 6, "Use two world coordinates", "coordinate")
        a, b = corners(pos(region[:3]), pos(region[3:]))
        size = tuple(hi - lo + 1 for lo, hi in zip(a, b))
        require(math.prod(size) <= 262144 and max(size) <= 1024, "Pull a smaller region", "limit")
        coords = itertools.product(*(range(lo, end + 1) for lo, end in zip(a, b)))
        palette = {}
        rows = []
        while chunk := list(itertools.islice(coords, 4096)):
            for entry in self.read(chunk)["cells"]:
                state = State.make(entry["id"], entry["properties"])
                if state.air and not air:
                    continue
                index = palette.setdefault(str(state), len(palette))
                row = [*add(entry["world"], scale(a, -1)), index]
                if "nbt" in entry:
                    row.append({k: v for k, v in entry["nbt"].items() if k not in ("x", "y", "z")})
                rows.append(row)
        require(rows, "No blocks in region. Include air to import empty space.", "empty_scene")
        return {
            "format": FORMAT,
            "id": resource(id),
            "origin": a,
            "size": size,
            "data_version": VERSION,
            "nodes": [{"op": "stamp", "palette": list(palette), "blocks": rows, "uid": "capture"}],
        }

    def camera(self, eye, target, *, daytime=None, creative=False):
        require(len(eye) == len(target) == 3, "Camera points need three coordinates")
        delta = tuple(number(b) - number(a) for a, b in zip(eye, target))
        require(any(delta), "Camera eye equals target")
        dx, dy, dz = delta
        yaw = math.degrees(math.atan2(-dx, dz))
        pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
        extra = {} if daytime is None else {"time": integer(daytime, 0, 23999)}
        return self.request("camera", eye=eye, yaw=yaw, pitch=pitch, creative=creative, **extra)

    def screenshot(self, output, *, delay=40):
        result = self.request("screenshot", delay=integer(delay, 0, 1200))
        file = (self.root / result["image"]).resolve()
        require(file.parent == self.root and file.suffix == ".png", "Invalid capture path", "session")
        data = file.read_bytes()
        require(data.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid PNG", "session")
        return {"image": str(save(output, data)), "bytes": len(data)}

    def stop(self):
        return self.request("stop")
