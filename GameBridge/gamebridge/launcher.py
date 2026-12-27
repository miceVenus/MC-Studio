"""Build and run an isolated client using an installed 1.21.1 NeoForge runtime."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from .client import Bridge, BridgeError, alive, instance, read, root, write

GAME = "1.21.1"
NEO = "neoforge-21.1.268"


def local_tool(key):
    path = root() / ".local/toolchain.json"
    if not path.is_file():
        return None
    value = read(path).get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise BridgeError(f"Set an absolute {key} path in {path}")
    return Path(value)


def jdk():
    javac = shutil.which("javac")
    for path in (
        os.getenv("JDK21_HOME"),
        local_tool("jdk"),
        os.getenv("JAVA_HOME"),
        Path(javac).resolve().parents[1] if javac else None,
    ):
        if (
            path
            and (Path(path) / "release").is_file()
            and 'JAVA_VERSION="21' in (Path(path) / "release").read_text("utf8")
        ):
            return Path(path).resolve()
    raise BridgeError("Set JDK21_HOME to a Java 21 JDK")


def build(directory=None, offline=True):
    directory = Path(directory or root()).resolve()
    java = jdk()
    env = {
        **os.environ,
        "JAVA_HOME": str(java),
        "PATH": str(java / "bin") + os.pathsep + os.environ["PATH"],
    }
    cache = local_tool("gradleHome")
    if cache and cache.is_dir():
        env.setdefault("GRADLE_USER_HOME", str(cache))
    cmd = [
        str(directory / ("gradlew.bat" if os.name == "nt" else "gradlew")),
        "--console=plain",
        "build",
    ]
    if offline:
        cmd.append("--offline")
    subprocess.run(cmd, env=env, cwd=directory, stdout=sys.stderr, check=True)
    return jar(directory)


def jar(directory):
    path = Path(directory) / "build/libs"
    jars = list(path.glob("*.jar"))
    if len(jars) != 1:
        raise BridgeError(
            f"Expected exactly one built JAR in {path}, found {len(jars)}"
        )
    return jars[0]


def assets():
    cfg = root() / ".local/runtime.txt"
    value = os.getenv("GAMEBRIDGE_RUNTIME")
    if not value and cfg.is_file():
        value = cfg.read_text("utf-8-sig").strip()
    if not value:
        value = Path(os.getenv("APPDATA", Path.home())) / ".minecraft"
    return Path(value).expanduser().resolve()


def doctor(runtime=None):
    """Validate the installed version and libraries before persisting a path."""
    base = Path(runtime).expanduser().resolve() if runtime else assets()
    version = {"session": "0" * 32, "width": 1280, "height": 720, "profile": "minimal"}
    client_args(root(), version, base)
    java = jdk()
    if runtime:
        path = root() / ".local/runtime.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(base) + "\n", "utf8")
    return {
        "ok": True,
        "minecraft": GAME,
        "loader": NEO,
        "jdk": str(java),
        "runtime": str(base),
        "python": sys.executable,
        "workspace": str(root().parent),
    }


def client_args(run, meta, home=None):
    home = home or assets()

    def version(v):
        path = home / "versions" / v / (v + ".json")
        if not path.is_file():
            raise BridgeError(
                f"Missing {path}. Set GAMEBRIDGE_RUNTIME to a local NeoForge installation."
            )
        return read(path)

    vanilla, neo = version(GAME), version(NEO)
    if neo.get("inheritsFrom") != GAME or neo["id"] != NEO:
        raise BridgeError("Incorrect NeoForge runtime version")
    lib = home / "libraries"
    entries = {}
    for record in neo["libraries"] + vanilla["libraries"]:
        enabled = not record.get("rules")
        for rule in record.get("rules", []):
            if rule.get("os", {}).get("name") in (None, "windows"):
                enabled = rule["action"] == "allow"
        g, a, _, *attrs = record["name"].split(":")
        if enabled and not any(
            k in ("natives-windows-arm64", "natives-windows-x86") for k in attrs
        ):
            entries.setdefault(
                (g, a, *attrs), lib / record["downloads"]["artifact"]["path"]
            )
    cp = [*entries.values(), home / "versions" / GAME / (GAME + ".jar")]
    for path in cp:
        if not path.is_file():
            raise BridgeError(f"Missing installed library {path}")
    aid = vanilla["assetIndex"]["id"]
    if not (home / "assets/indexes" / (aid + ".json")).exists():
        raise BridgeError("Minecraft asset index missing")
    jvm = [
        "-Xms512m",
        "-Xmx4G",
        "-XX:+UseG1GC",
        "-XX:ActiveProcessorCount=8",
        "-Dfile.encoding=UTF-8",
        "-Dstdout.encoding=UTF-8",
        "-Dstderr.encoding=UTF-8",
        "-Duser.language=en",
        "-Duser.country=US",
        "-Djava.awt.headless=true",
        "-Djava.net.useSystemProxies=true",
        "-Dgamebridge.session=" + meta["session"],
    ]
    for arg in neo["arguments"]["jvm"]:
        jvm.append(
            arg.replace("$" + "{version_name}", GAME)
            .replace("$" + "{library_directory}", str(lib))
            .replace("$" + "{classpath_separator}", os.pathsep)
        )
    return [
        *jvm,
        "-cp",
        os.pathsep.join(str(p) for p in cp),
        neo["mainClass"],
        "--username",
        "BridgeLab",
        "--version",
        GAME,
        "--gameDir",
        str(run),
        "--assetsDir",
        str(home / "assets"),
        "--assetIndex",
        aid,
        "--accessToken",
        "0",
        "--versionType",
        "local-test",
        "--uuid",
        "2ec79b92ddbd4e358054b8ca442817ee",
        "--userType",
        "legacy",
        "--width",
        str(meta["width"]),
        "--height",
        str(meta["height"]),
        *neo["arguments"]["game"],
    ]


def options(run, audio="muted"):
    path = run / "options.txt"
    keys = (
        [s for s in path.read_text("utf8").splitlines() if s.startswith("key_")]
        if path.is_file()
        else []
    )
    fields = [
        "version:3955",
        "onboardAccessibility:false",
        "pauseOnLostFocus:false",
        "enableVsync:false",
        "renderDistance:5",
        "simulationDistance:5",
        "maxFps:55",
        "tutorialStep:none",
        "lang:zh_cn",
        "soundCategory_master:0.2"
        if audio == "virtual"
        else "soundCategory_master:0.0",
        "soundCategory_music:0.5" if audio == "virtual" else "soundCategory_music:0.0",
        "showAutosaveIndicator:false",
        "guiScale:2",
        "bobView:false",
        "entityDistanceScaling:1.0",
        "fov:0.0",
        "chatVisibility:2",
    ]
    path.write_text("\n".join(fields + keys) + "\n", "utf8")


def create(
    name="lab",
    *,
    profile="minimal",
    mods=(),
    seed=771,
    size=(1280, 720),
    reopen=False,
    wait=True,
    timeout=320,
    visible=False,
    extended=False,
    audio=None,
    auto_screens=True,
    preset=None,
    world_settings=None,
):
    from .presets import resolve

    if reopen and (preset is not None or world_settings is not None):
        raise ValueError("Reopen always uses the saved world settings")
    if os.name != "nt":
        raise BridgeError(
            "This launcher targets installed Windows x64 NeoForge clients"
        )
    from .desktop import launch

    if audio not in (None, "muted", "virtual"):
        raise ValueError("audio must be muted or virtual")
    from .snapshots import locked

    with locked(name) as ref:
        if ref.exists() and alive(read(ref)["pid"]):
            raise BridgeError(f"Instance {name!r} is still running")
        if reopen:
            run, meta = instance(name)
            if extended or meta.get("extended"):
                raise BridgeError(
                    "The extended area requires a fresh, disposable instance"
                )
            if not (
                run / "saves" / ("GB_" + meta.get("worldId", meta["id"])) / "level.dat"
            ).is_file():
                raise BridgeError("No saved lab to reopen")
            if read(run / "instance.json") != meta:
                raise BridgeError("Lab identity mismatch")
            if (run / "stdout.log").exists():
                os.replace(
                    run / "stdout.log", run / ("stdout-" + meta["session"] + ".log")
                )
        else:
            if profile != "minimal":
                raise ValueError("Unknown profile")
            if not (
                640 <= size[0] <= 3840
                and 360 <= size[1] <= 2160
                and -(1 << 63) <= seed < 1 << 63
            ):
                raise ValueError("Invalid resolution or seed")
            meta = {
                "id": uuid.uuid4().hex[:16],
                "profile": profile,
                "worldSettings": resolve(preset, world_settings),
                "seed": seed,
                "width": size[0],
                "height": size[1],
                "minecraft": GAME,
                "loader": NEO,
                "seedText": str(seed),
                "extended": bool(extended),
            }
            run = root() / ".local/runs" / meta["id"]
            (run / "mods").mkdir(parents=True)
            mods = [jar(root()), *mods]
            for path in mods:
                path = Path(path).resolve()
                if not path.is_file() or path.suffix != ".jar":
                    raise BridgeError(f"Missing jar {path}")
                if (run / "mods" / path.name).exists():
                    raise BridgeError(f"Duplicate mod {path.name}")
                shutil.copyfile(path, run / "mods" / path.name)
            options(run, audio or "muted")
            meta["mods"] = {}
            for p in sorted((run / "mods").glob("*.jar")):
                with p.open("rb") as fd:
                    meta["mods"][p.name] = hashlib.file_digest(fd, "sha256").hexdigest()
        if reopen and audio and audio != meta.get("audio", "muted"):
            options(run, audio)
        meta.update(
            session=uuid.uuid4().hex,
            reopen=reopen,
            audio=audio or meta.get("audio", "muted"),
            autoScreens=auto_screens,
        )
        env = os.environ.copy()
        if meta["audio"] == "virtual":
            env["ALSOFT_DRIVERS"] = "null"
        directory = run / ".bridge" / meta["session"]
        directory.mkdir(parents=True)
        (directory / "shots").mkdir()
        args = client_args(run, meta)
        argfile = run / "jvm.args"
        argfile.write_text(
            "\n".join(
                '"' + a.replace("\\", "/").replace('"', '\\"') + '"' for a in args
            ),
            "utf8",
        )
        java = jdk() / "bin/java.exe"
        write(run / "instance.json", meta)
        if visible:
            with (run / "stdout.log").open("wb") as log:
                pid = subprocess.Popen(
                    [str(java), "@" + str(argfile)],
                    cwd=run,
                    stdout=log,
                    stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    env=env,
                ).pid
        else:
            pid = launch(java, run, argfile, env=env)
        meta["pid"] = pid
        write(run / "instance.json", meta)
        write(ref, meta)
    if wait:
        status = Bridge(name).wait_ready(timeout)
    return {
        "name": name,
        "pid": pid,
        "session": meta["session"],
        "run": str(run),
        "seed": meta["seed"],
        "profile": meta["profile"],
        "jars": len(meta["mods"]),
        "ready": wait,
        "worldSettings": status.get("worldSettings")
        if wait
        else {"requested": meta.get("worldSettings")},
        "preset": meta.get("worldSettings", {}).get("preset", "laboratory"),
    }
