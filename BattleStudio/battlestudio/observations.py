"""Collect from an optional presentation plugin. Polling and callbacks are two views of one event."""

from __future__ import annotations

import json
import shutil

from PIL import Image

from . import spec

OBSERVATION_ERRORS = (
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
    RuntimeError,
    OSError,
)


class ClientLog:
    def __init__(self, client, settings, status):
        self.bridge = client
        self.settings = settings
        self.plugin = settings.get("plugin", "vfxstudio")
        caps = status.get("capabilities", {}).get(self.plugin, {})
        self.installed = caps.get("installed", self.plugin in status.get("plugins", []))
        self.client_only = not caps.get("server", True) and caps.get("client", False)
        self.enabled = self.installed
        self.observer = status.get("observer")
        self.auto = "captureEvents" in status.get("capabilities", {}).get(
            "photo", {}
        ).get("actions", [])
        self.errors = []
        self.start = {}
        self.end = {}
        self.rows = []
        self.replayed = None
        self.frames = []
        self.cursor = 0

    def call(self, action, **args):
        if self.client_only:
            args["client"] = True
        return self.bridge.call("plugin", plugin=self.plugin, action=action, **args)

    def problem(self, stage, err):
        text = str(err)
        self.errors.append(
            {
                "phase": stage,
                "reason": "timeout" if "time" in text.lower() else "unavailable",
                "message": text,
            }
        )

    def begin(self):
        if not self.installed:
            return
        try:
            self.start = self.call("status")
            self.cursor = self.start.get("lastSeq", 0)
            self.observer = self.start.get("observer") or self.observer
        except OBSERVATION_ERRORS as e:
            self.problem("status", e)
            self.enabled = False

    def trace_options(self):
        if self.installed and self.auto:
            return {
                "captureEvents": ["vfx.rendered"],
                "captureLimit": self.settings.get("captureLimit", 48),
            }
        return {}

    def replay(self, ctx):
        replay = self.settings["replay"]
        if not self.enabled:
            self.replayed = {
                "state": "unverified",
                "reason": "not_installed" if not self.installed else "unavailable",
            }
            return
        try:
            params = {k: v for k, v in replay.items() if k not in ("at", "actor")}
            params["entityUUID"] = ctx["initial"][replay["actor"]]["uuid"]
            result = self.call("replay", **params)
            self.replayed = {
                "state": "sent" if result.get("replayed") else "unverified",
                "request": params,
                "response": result,
            }
        except OBSERVATION_ERRORS as e:
            self.problem("replay", e)
            self.replayed = {"state": "unverified", "reason": str(e)}

    def finish(self):
        if not self.enabled:
            return
        try:
            self.end = self.call("status")
            target = self.end.get("lastSeq")
            # Fix the upper bound. Do not chase events from a subsequent simulation step.
            for _ in range(16):
                if target is not None and self.cursor >= target:
                    break
                data = self.call("events", after=self.cursor, limit=512)
                rows = data.get("rows", data.get("events", []))
                if data.get("truncated"):
                    self.problem("events", "plugin history truncated")
                if not rows:
                    break
                if target is None:
                    target = data.get("lastSeq", rows[-1].get("seq"))
                for row in rows:
                    seq = row.get("seq")
                    if seq is not None and target is not None and seq > target:
                        break
                    if seq is not None:
                        if seq <= self.cursor:
                            continue
                        if seq != self.cursor + 1:
                            self.problem(
                                "events", f"missing events after {self.cursor}"
                            )
                        self.cursor = seq
                    self.rows.append(row)
                if target is None:
                    break
            if target is not None and self.cursor < target:
                self.problem("events", "incomplete response before trace stop")
        except OBSERVATION_ERRORS as e:
            self.problem("events", e)

    def archive(self, rows, output):
        seen = {}
        callbacks = []
        for row in rows:
            name = row["event"]
            d = row["data"]
            if name == "client.frame":
                try:
                    file = d["file"]
                    source = (self.bridge.io / "shots" / file).resolve()
                    spec.require(
                        source.parent == (self.bridge.io / "shots").resolve()
                        and source.suffix == ".png",
                        "Invalid client screenshot path",
                    )
                    with Image.open(source) as im:
                        spec.require(
                            im.size == (d["width"], d["height"]) and im.format == "PNG",
                            "Unexpected screenshot format or size",
                        )
                        im.verify()
                    local = output / f"draw-{d['bridgeFrame']:08d}.png"
                    shutil.copyfile(source, local)
                    self.frames.append({**d, "file": local.name, "tick": row["tick"]})
                except (*OBSERVATION_ERRORS, SyntaxError) as exc:
                    self.problem("screenshot", exc)
            if name in ("client.capture_failed", "client.dropped"):
                self.problem("screenshot", d)
            if name.startswith("vfx.") and d.get("plugin", self.plugin) == self.plugin:
                callbacks.append(d)
                if "seq" in d:
                    seen[(d.get("session"), d["seq"])] = d
        merged = list(callbacks)
        for entry in self.rows:
            key = (entry.get("session"), entry.get("seq"))
            if key not in seen:
                merged.append(entry)
                seen[key] = entry
            else:
                for field in (
                    "clip",
                    "cueId",
                    "event",
                    "cast",
                    "entityUUID",
                    "renderFrame",
                ):
                    if entry.get(field) != seen[key].get(field):
                        self.problem(
                            "events", f"callback and polling disagree on {key} {field}"
                        )
                        break
        merged.sort(key=lambda e: e.get("seq", 0))
        with (output / "client.jsonl").open("w", encoding="utf8") as stream:
            for item in merged:
                stream.write(
                    json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n"
                )
        return {
            "plugin": self.plugin,
            "installed": self.installed,
            "observer": self.observer,
            "start": self.start,
            "end": self.end,
            "replay": self.replayed,
            "errors": self.errors,
            "frames": self.frames,
            "events": merged,
        }
