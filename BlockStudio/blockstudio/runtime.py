"""Explicit local NeoForge runs, separate from reading untrusted archives as data."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import nbt
from .common import VERSION, StudioError, load, require, resource, save

ROOT = Path(__file__).resolve().parents[1]
ROTATIONS = ("NONE", "CLOCKWISE_90", "CLOCKWISE_180", "COUNTERCLOCKWISE_90")


def gradle(*, bridge=None, jdk=None, gradle_home=None, online=False, mods=None):
    folder = Path(bridge or ROOT / "bridge").resolve()
    wrapper = folder / "gradle/wrapper/gradle-wrapper.jar"
    require(
        wrapper.is_file(), "Provide the BlockStudio source checkout's bridge directory via --bridge", "java"
    )
    env = os.environ.copy()
    home = jdk or env.get("JDK21_HOME") or env.get("JAVA_HOME")
    if home:
        env["JAVA_HOME"] = str(Path(home).resolve())
        java = Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")
        require(java.is_file(), f"JDK not found at {home}", "java")
        java = str(java.resolve())
    else:
        java = shutil.which("java")
        require(java, "Install JDK 21 or provide --jdk", "java")
    cache = folder.parent / ".local/gradle"
    if gradle_home or cache.is_dir():
        env["GRADLE_USER_HOME"] = str(Path(gradle_home or cache).resolve())
    args = [java, "-classpath", str(wrapper), "org.gradle.wrapper.GradleWrapperMain", "--console=plain"]
    if not online:
        args.append("--offline")
    if mods:
        target = Path(mods).resolve()
        require(target.is_dir(), "No trusted mods directory", "java", path=str(target))
        args.append(f"-PprobeMods={target}")
    return folder, env, args


def run_probe(
    *,
    bridge=None,
    jdk=None,
    mods=None,
    gradle_home=None,
    online=False,
    resources=None,
    sample="blockstudio:probe",
    worldgen=False,
    upgrade=None,
    snapshot=None,
    timeout=900,
):
    """Run GameTestServer using a trusted dev workspace. No input JAR is executed implicitly."""
    folder, env, args = gradle(bridge=bridge, jdk=jdk, mods=mods, gradle_home=gradle_home, online=online)
    args.extend(("-Pprobe", "-PstructureId=" + resource(sample)))
    if worldgen:
        args.append("-PprobeWorldgen")
    for key, path in (("structureResources", resources), ("upgradeDir", upgrade), ("catalogFile", snapshot)):
        if path:
            target = Path(path).resolve()
            require(key == "catalogFile" or target.is_dir(), f"No {key} directory {target}", "java")
            args.append(f"-P{key}={target}")
    args.append("runGameTestServer")
    build = folder / "build"
    build.mkdir(parents=True, exist_ok=True)
    log = build / "probe.log"
    with (build / "probe.lock").open("a+b") as guard:
        try:
            if os.name == "nt":
                import msvcrt

                guard.seek(0)
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise StudioError("busy", "Only one GameTest probe may run per bridge workspace") from exc
        with log.open("wb") as sink:
            try:
                rc = subprocess.run(
                    args,
                    cwd=folder,
                    env=env,
                    stdout=sink,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    timeout=timeout,
                    check=False,
                ).returncode
            except subprocess.TimeoutExpired as exc:
                raise StudioError("timeout", "GameTest expired", log=str(log), timeout=timeout) from exc
        if rc:
            raise StudioError(
                "java",
                "GameTest failed",
                exit_code=rc,
                log=str(log),
                tail=log.read_bytes()[-1200:].decode("utf8", "replace"),
            )
        reports = {r: load(build / f"verification/{r}.json") for r in ROTATIONS}
        require(
            all(d["id"] == sample and d["rotation"] == r for r, d in reports.items()),
            "GameTest did not return all results",
            "java",
            log=str(log),
        )
        return {"log": str(log), "rotations": reports}


def verify(output, *, worldgen=None, **options):
    """Exercise an existing build, including placement and optional real generation."""
    root = Path(output)
    manifest = load(root / "manifest.json")
    require(manifest["data_version"] == VERSION, "Use migrate before GameTest", "version")
    result = run_probe(
        resources=root / "resources",
        sample=manifest["id"],
        worldgen=manifest["worldgen"] if worldgen is None else worldgen,
        **options,
    )
    for key, report in result["rotations"].items():
        save(root / "verification" / f"{key}.json", report)
    return result


def migrate(blobs, *, assume_version=None, **options):
    """Apply Mojang's DataFixer to an ordered batch of Java structure template bytes."""
    require(blobs, "Expected templates to migrate")
    with tempfile.TemporaryDirectory(prefix="blockstudio-dfu-") as scratch:
        root = Path(scratch)
        for i, blob in enumerate(blobs):
            doc = nbt.decode(blob)
            version = doc.setdefault("DataVersion", assume_version)
            require(
                type(version) is int and 0 < version <= VERSION,
                "Missing or unsupported DataVersion",
                "version",
                index=i,
                version=version,
            )
            save(root / f"{i}.nbt", nbt.encode(doc))
        result = run_probe(upgrade=root, **options)
        require(result["rotations"]["NONE"].get("upgraded") == len(blobs), "Incomplete migration", "version")
        fixed = []
        for i in range(len(blobs)):
            doc = nbt.decode((root / "fixed" / f"{i}.nbt").read_bytes())
            require(doc["DataVersion"] == VERSION, "Unexpected DataFixer target version", "version")
            fixed.append(nbt.encode(doc))
        return fixed
