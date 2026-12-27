"""Java build support from an EntityStudio-only checkout. GameBridge is optional."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ._shared import jdk as jdk_tools


def _launcher():
    neighbor = Path(__file__).resolve().parents[2] / "GameBridge"
    if (neighbor / "gamebridge/launcher.py").is_file() and str(
        neighbor
    ) not in sys.path:
        sys.path.insert(0, str(neighbor))
    try:
        from gamebridge import launcher
    except ModuleNotFoundError as exc:
        if exc.name != "gamebridge":
            raise
        return None
    return launcher


def bridge():
    launcher = _launcher()
    if launcher is None:
        raise RuntimeError(
            "In-game verification and benchmarks require GameBridge alongside EntityStudio."
        )
    return launcher


def jdk():
    home = jdk_tools.find_jdk21()
    if home is not None:
        return home
    launcher = _launcher()
    if launcher:
        return launcher.jdk()
    raise RuntimeError("Set JDK21_HOME to a Java 21 JDK")


def build(directory, offline=True):
    launcher = _launcher()
    if launcher:
        return launcher.build(directory, offline=offline)
    project = Path(directory).resolve()
    java = jdk()
    env = {
        **os.environ,
        "JAVA_HOME": str(java),
        "PATH": str(java / "bin") + os.pathsep + os.environ["PATH"],
        "ENTITYSTUDIO_PYTHON": sys.executable,
    }
    wrapper = project / ("gradlew.bat" if os.name == "nt" else "gradlew")
    cmd = [str(wrapper), "--console=plain", "build"]
    if offline:
        cmd.append("--offline")
    subprocess.run(cmd, env=env, cwd=project, stdout=sys.stderr, check=True)
    jars = list((project / "build/libs").glob("*.jar"))
    if len(jars) != 1:
        raise RuntimeError(f"Expected one JAR in {project / 'build/libs'}")
    return jars[0]
