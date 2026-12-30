"""Scoped GameBridge operations for generated development jars."""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from gamebridge.client import Bridge

from .validation import VERSION, require


class Live:
    def __init__(self, pack, name, *, bridge=None):
        self.game = bridge or Bridge(name, 90)
        self.tag = secrets.token_hex(4)
        self.pack = pack
        self.call = self.game.call
        self.status = self.call("status")
        props = self.status.get("capabilities", {}).get(pack.ns, {})
        require(
            props.get("propstudio") == VERSION and props.get("revision") == pack.revision,
            "Start a new GameBridge session with the matching --lab jar",
        )
        require(
            self.game.meta.get("worldSettings", {}).get("preset") == "benchmark",
            "Use a dedicated benchmark preset session",
        )
        require(self.status.get("frozen"), "Freeze the simulation before starting a lab run")

    def ask(self, action, **kwargs):
        return self.call("plugin", plugin=self.pack.ns, action=action, **kwargs)

    def inspect(self, pos, **options):
        return self.ask("inspect", pos=list(pos), **options)

    def step(self, ticks=1):
        return self.call("step", ticks=ticks)

    def block(self, pos, key=None, **props):
        if key is None:
            return self.call("block", pos=list(pos))
        name = key if ":" in key else self.pack.ns + ":" + key
        return self.call("block", pos=list(pos), type=name, properties=props)

    def ready(self, fn, condition, message, timeout=12):
        end = time.monotonic() + timeout
        while True:
            info = fn()
            if condition(info):
                return info
            if time.monotonic() >= end:
                raise ValueError(f"{message}: {info}")
            time.sleep(0.1)

    def screenshot(self, tag, eye, target, fov=42):
        self.call("camera", mode="free", pos=list(eye), look=list(target), fov=fov, hud=False)
        result = self.call("photo", name=tag + "_" + self.tag, frames=16)
        return Path(result["file"])

    def metadata(self):
        return {
            "session": self.game.name,
            "revision": self.pack.revision,
            "namespace": self.pack.ns,
            "minecraft": self.status["minecraft"],
            "loader": self.status["loader"],
            "mods": self.game.meta["mods"],
            "seed": self.game.meta.get("seedText"),
        }
