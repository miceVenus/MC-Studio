"""Optional JDK 21 checks for the binary clip and the first-person metric."""

import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from studio_common.project import read, save, sha
from VFXStudio import Project, player
from VFXStudio.sight import evaluate

ROOT = Path(__file__).resolve().parents[2]
HOME = os.getenv("JDK21_HOME") or os.getenv("JAVA_HOME")


def binary(tool):
    return shutil.which(tool, path=str(Path(HOME) / "bin") if HOME else None)


def java_ready():
    if not binary("java") or not binary("javac"):
        return False
    p = subprocess.run([binary("javac"), "-version"], capture_output=True, text=True, timeout=15)
    match = re.search(r"javac (\d+)", p.stdout + p.stderr)
    return match and int(match[1]) >= 21


def pattern(mode):
    """Three pixels: strong signal, static background and unstable highlight."""

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = bytes([0, 0 if mode == "off" else 255, 20, 120 if mode == "repeat" else 40])
    header = struct.pack(">IIBBBBB", 3, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row))
        + chunk(b"IEND", b"")
    )


def evidence(folder):
    frames = {}
    (folder / "demo").mkdir()
    for tick in (1, 2, 4, 5, 6):
        row = frames[str(tick)] = {"hp": 18 if tick == 6 else 20}
        for key in ("on", "off", "repeat") if 2 <= tick < 6 else ("on",):
            camera = dict(
                first=True,
                hud=True,
                eye=[0, 1, 3],
                pitch=20,
                yaw=180,
                roll=0,
                dayTime=6000,
                particles="MINIMAL",
                liquid="NONE",
                fog=60,
                pose=tick,
                clip="pulse",
                hit=6,
                warning=2,
                muted=key == "off",
                skipped=int(key == "off"),
                context={"caseTick": tick, "gameTime": tick + 50, "dimension": "demo:test"},
            )
            name = f"{tick}-{key}.png"
            data = pattern(key)
            (folder / "demo" / name).write_bytes(data)
            row[key] = dict(
                camera=camera, file=name, sha256=sha(data), poses={"caster": {"renderedFrame": tick}}
            )
    scene = dict(scene="demo", clip="pulse", warning=2, hit=6, targets=["caster"], frames=frames, beforeHp=20)
    save(folder / "capture.json", {"format": "vfx-sight/1", "fov": 75, "scenes": [scene]})


@unittest.skipUnless(java_ready(), "optional JDK 21 is unavailable")
class JavaIntegration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_minecraft_yaw(self):
        subprocess.run(
            [
                binary("javac"),
                "--release",
                "21",
                "-encoding",
                "UTF-8",
                "-d",
                self.out,
                ROOT / "VFXStudio/embed/Telegraph.java",
                ROOT / "studio_common/tests/TelegraphCheck.java",
            ],
            timeout=60,
            check=True,
        )
        subprocess.run([binary("java"), "-cp", self.out, "TelegraphCheck"], timeout=30, check=True)

    def test_reader(self):
        clip = self.out / "bloom.vfxclip"
        Project.example(preset="garden").bake(clip, substeps=2)
        subprocess.run(
            [
                binary("javac"),
                "--release",
                "21",
                "-encoding",
                "UTF-8",
                "-d",
                self.out,
                ROOT / "VFXStudio/embed/VfxClip.java",
                ROOT / "studio_common/tests/ClipCheck.java",
            ],
            timeout=60,
            check=True,
        )
        subprocess.run(
            [binary("java"), "-cp", self.out, "ClipCheck", clip], capture_output=True, timeout=60, check=True
        )

    def test_generated_catalog(self):
        bloom = Project.example(preset="garden").doc | {"id": "test:boss/bloom"}
        gate = Project.example(preset="portal").doc | {"id": "test:gate"}
        rows = [
            dict(key="bloom", source=bloom, sync_track="shock", event_ticks=40),
            dict(key="gate", source=gate, substeps=2),
        ]
        pack = self.out / "pack"
        player.build(
            {"format": "vfx-player-pack/1", "clips": rows, "default": "gate"},
            pack,
            package="test.fx",
            substeps=1,
        )
        sources = pack / "src/main/java/test/fx"
        resources = pack / "src/main/resources"
        subprocess.run(
            [
                binary("javac"),
                "--release",
                "21",
                "-encoding",
                "UTF-8",
                "-d",
                self.out,
                sources / "VfxClip.java",
                sources / "EventClock.java",
                sources / "VfxCatalog.java",
                ROOT / "studio_common/tests/CatalogCheck.java",
            ],
            timeout=60,
            check=True,
        )
        cp = os.pathsep.join(map(str, [self.out, resources]))
        subprocess.run([binary("java"), "-ea", "-cp", cp, "CatalogCheck", resources], timeout=60, check=True)

    def test_visibility(self):
        evidence(self.out)
        out = self.out / "report"
        result = evaluate(self.out / "capture.json", out)
        self.assertEqual((result["samples"], result["frames"]), (3, 11))
        self.assertEqual(result["scenes"][0]["pixels"], [1, 1, 1])
        data = read(out / "report.json")
        metrics = data["capture"]["scenes"][0]["frames"]["4"]["metrics"]
        self.assertEqual((metrics["strong"], metrics["unstable"]), (1, 1))
