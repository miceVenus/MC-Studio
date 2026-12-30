"""Run a private, server-only GameTest. The exported release project never includes this fixture."""

import argparse
import json
import math
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from blockstudio.nbt import encode
from propstudio import VERSION
from propstudio.examples import cover
from propstudio.templates import FACES, turn
from studio_common.jdk import find_jdk21

TEST_BUILD = """
def devLaunchRepo = providers.environmentVariable('PROPSTUDIO_DEV_LAUNCH_REPO')
if (devLaunchRepo.isPresent()) {
    repositories {
        exclusiveContent {
            forRepository {
                maven {
                    url = uri(devLaunchRepo.get())
                    metadataSources { mavenPom(); ignoreGradleMetadataRedirection() }
                }
            }
            filter { includeModule("net.neoforged", "DevLaunch") }
        }
    }
}
neoForge.runs {
    gameTestServer {
        type = 'gameTestServer'
        gameDirectory = file('qa')
        systemProperty 'neoforge.enabledGameTestNamespaces', 'brassworks'
    }
}
tasks.named('jar') { enabled = false }
tasks.named('downloadAssets') { enabled = false }
tasks.named('prepareGameTestServerRun') { assetProperties.set(file('server.properties.stub')) }
if (System.getProperty('os.name').startsWith('Windows')) {
    configurations.configureEach { exclude group: 'io.netty', module: 'netty-transport-native-epoll' }
}
"""


def compare(project, data):
    """Cross-check both ends of the public interface, including world space and orientation."""
    errors = {"beacon": 0.0, "hit": 0.0}
    transitions = []
    for facing in FACES:
        rows = sorted((s for s in data if s["facing"] == facing), key=lambda s: s["tick"])
        if [s["tick"] for s in rows] != list(range(21)):
            raise RuntimeError(f"Incomplete readback for {facing}")
        start = rows[0]["worldTick"]
        ray = [turn([8, 8, z] * 2, FACES.index(facing) - 2)[:3] for z in (-8, 24)]
        frames = []
        for direction in ("open", "close"):
            frames.extend(
                project.probe(
                    "brass_shutter",
                    state={"facing": facing},
                    direction=direction,
                    ticks=list(range(int(direction == "close"), 11)),
                    ray=ray,
                    origin=rows[0]["origin"],
                )["frames"]
            )
        for i, (actual, expected) in enumerate(zip(rows, frames, strict=True)):
            hit = expected["collisionRay"]
            if (
                actual["worldTick"] != start + i
                or actual["motion"]["phase"] != expected["phase"]
                or actual["open"] != (expected["state"]["open"] == "true")
                or actual["blocked"] != hit["hit"]
                or expected["blockingMismatch"]
            ):
                raise RuntimeError(f"State or occlusion mismatch at {facing}, tick {i}")
            for key, point in (("hit", hit.get("world")), ("beacon", expected["sockets"]["beacon"]["world"])):
                if point is not None:
                    diff = math.dist(actual[key], point)
                    if diff > 1e-5:
                        raise RuntimeError(f"{key} differs by {diff} blocks at {facing}, tick {i}")
                    errors[key] = max(errors[key], diff)
            if i and actual["open"] != rows[i - 1]["open"]:
                transitions.append(
                    {
                        "facing": facing,
                        "worldTick": actual["worldTick"],
                        "tick": i,
                        "actionTick": expected["tick"],
                        "open": actual["open"],
                        "blocked": actual["blocked"],
                        "blockedBeforeTimers": actual["beforeTimers"]["blocked"],
                        "firstChangedBeforeTimers": frames[i + 1]["tick"],
                    }
                )
    return {"maximumErrorBlocks": errors, "transitions": transitions}


def run(folder, offline):
    jdk = find_jdk21()
    if not jdk:
        raise RuntimeError("Set JAVA_HOME to JDK 21")
    folder = folder.resolve()
    project = cover("brassworks")
    project.export(folder, strict=True, timeline=True)
    source = folder / "src/main/java/dev/propstudio/mod_brassworks"
    (folder / "qa").mkdir()
    (folder / "qa/server.properties").write_text("level-seed=771\n", "ascii")
    shutil.copyfile(Path(__file__).with_name("CoverCheck.java"), source / "CoverCheck.java")
    template = folder / "src/main/resources/data/brassworks/structure/empty.nbt"
    template.parent.mkdir(parents=True)
    template.write_bytes(
        encode(
            {
                "DataVersion": 3955,
                "size": [10, 6, 10],
                "palette": [{"Name": "minecraft:air"}],
                "blocks": [{"pos": [0, 0, 0], "state": 0}],
                "entities": [],
            }
        )
    )
    (folder / "server.properties.stub").write_text("assets_root=.\nasset_index=unused\n", "ascii")
    with (folder / "build.gradle").open("a", encoding="utf-8") as f:
        f.write(TEST_BUILD)
        # Some offline installations cache NeoForge's userdev JAR but not its
        # separate classifier. Both package the same ModDev configuration.
        home = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
        cache = home / "caches/modules-2/files-2.1/net.neoforged/neoforge/21.1.268"
        jars = list(cache.glob("*/neoforge-21.1.268-userdev.jar"))
        if offline and len(jars) == 1 and not list(cache.glob("*/*-moddev-config.json")):
            with zipfile.ZipFile(jars[0]) as jar:
                (folder / "moddev-config.json").write_bytes(jar.read("config.json"))
            f.write("""
def cachedConfig = project.dependencies.create(project.files('moddev-config.json'))
configurations.named('neoForgeConfigOnly') {
    withDependencies { deps -> deps.clear(); deps.add(cachedConfig) }
}
""")
    cmd = ["cmd.exe", "/d", "/c", "gradlew.bat"] if os.name == "nt" else ["./gradlew"]
    cmd.extend(["runGameTestServer", "--console=plain"])
    if offline:
        cmd.append("--offline")
    env = {**os.environ, "JAVA_HOME": str(jdk), "PATH": str(jdk / "bin") + os.pathsep + os.environ["PATH"]}
    subprocess.run(cmd, env=env, cwd=folder, check=True)
    # FML can exit successfully without starting the tests. Require a fresh, complete readback.
    data = json.loads((folder / "qa/readback.json").read_text("utf-8"))
    if len(data) != 84 or len({(s["tick"], s["facing"]) for s in data}) != 84:
        raise RuntimeError("Incomplete cover readback")
    report = {
        "ok": True,
        "sourceRevision": project.revision,
        "packRevision": project.compile().revision,
        "propstudio": VERSION,
        "minecraft": "1.21.1",
        "neoforge": "21.1.268",
        "java": 21,
        "samples": len(data),
        "scope": "Local COLLIDER ray before and after PropStudio timers in the same tick. No combat host.",
        "trace": "qa/readback.json",
        "interruptions": ["before_commit", "at_commit", "replaced", "restored", "overdue", "occupied"],
        **compare(project, data),
    }
    (folder / "result.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("-o", "--output", type=Path, required=True, help="New throwaway project directory")
    cli.add_argument("--offline", action="store_true")
    args = cli.parse_args()
    run(args.output, args.offline)
