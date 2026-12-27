"""Isolated, explicitly launched Windows test worlds for the optional WEB examples only."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def private_lab(game, output, *, jdk=None, runtime=None, battle=False, extended=False):
    """Always create a fresh minimal profile, never reuse the operator's instance or save."""
    game = Path(game).resolve()
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    original_path = sys.path.copy()
    bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    previous = {}
    client = None
    try:
        sys.path[:0] = [str(game / "GameBridge"), str(game / "BattleStudio"), str(game)]
        from gamebridge import launcher
        from gamebridge.client import Bridge

        work = Path(tempfile.mkdtemp(prefix="web-lab-", dir=output))
        private = work / "GameBridge"
        (private / "build/libs").mkdir(parents=True)
        jar = launcher.jar(game / "GameBridge")
        shutil.copyfile(jar, private / "build/libs" / jar.name)
        mods = [launcher.jar(game / "EntityStudio/runtime")] if battle else []
        if not runtime:
            runtime = (game / "GameBridge/.local/runtime.txt").read_text(encoding="utf-8-sig").strip()
        config = {
            "GAMEBRIDGE_HOME": str(private),
            "JDK21_HOME": str(Path(jdk or game / "mod/.local/jdk-21").resolve()),
            "GAMEBRIDGE_RUNTIME": str(Path(runtime).resolve()),
        }
        previous = {k: os.environ.get(k) for k in config}
        os.environ.update(config)
        launcher.doctor()
        name = "bs-roundtrip" if extended else "bs-altar"
        launcher.create(
            name, mods=mods, seed=771, visible=False, wait=False, **({"extended": True} if extended else {})
        )
        client = Bridge(name)
        client.wait_ready(330)
        yield client
    finally:
        try:
            if client and launcher.alive(client.meta["pid"]):
                client.stop()
        finally:
            sys.path[:] = original_path
            sys.dont_write_bytecode = bytecode
            for k, v in previous.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
