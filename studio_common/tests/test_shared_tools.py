"""Cross-studio contracts for the helpers also shipped in standalone installations."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "EntityStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "GameBridge"))

from entitystudio import compiler, runtime_export, toolchain
from gamebridge import client, launcher
from studio_common import atomic, java_names, jdk
from VFXStudio import player


class AtomicPublication(unittest.TestCase):
    def test_retry_schedules(self):
        short = [0.025, 0.05, 0.1, 0.2, 0.4, 0.8]
        for module, delays in ((client, short), (compiler, short + [1] * 6)):
            self.assertIs(module.atomic, atomic)
            for code in (5, 32, 33):
                locked = PermissionError("locked")
                locked.winerror = code
                with (
                    self.subTest(module=module.__name__, code=code),
                    patch.object(atomic.os, "replace", side_effect=locked) as move,
                    patch.object(atomic.time, "sleep") as sleep,
                ):
                    with self.assertRaises(PermissionError) as raised:
                        module.publish_atomic("source", "target")
                    self.assertIs(raised.exception, locked)
                    self.assertEqual(move.call_count, len(delays) + 1)
                    self.assertEqual(sleep.call_args_list, [call(delay) for delay in delays])

    def test_transient_lock_then_success(self):
        locked = PermissionError("locked")
        locked.winerror = 32
        with (
            patch.object(atomic.os, "replace", side_effect=[locked, None]) as move,
            patch.object(atomic.time, "sleep") as sleep,
        ):
            client.publish_atomic("source", "target")
            sleep.assert_called_once_with(0.025)
            self.assertEqual(move.call_args_list, [call("source", "target")] * 2)

    def test_unrelated_failure_preserves_original_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "state.json"
            dest.write_bytes(b"original")
            with (
                patch.object(atomic.os, "replace", side_effect=PermissionError("denied")),
                patch.object(atomic.time, "sleep") as sleep,
            ):
                for write, data in ((compiler.save_atomic, b"new"), (client.write, {"new": True})):
                    with self.assertRaises(PermissionError):
                        write(dest, data)
                    self.assertEqual(list(dest.parent.iterdir()), [dest])
                    self.assertEqual(dest.read_bytes(), b"original")
                sleep.assert_not_called()

    def test_create_only_and_replace(self):
        with tempfile.TemporaryDirectory() as folder:
            src, dest = Path(folder) / "pending", Path(folder) / "published"
            src.write_bytes(b"original")
            compiler.publish_atomic(src, dest, replace=False)
            src.write_bytes(b"new")
            with self.assertRaises(FileExistsError):
                client.publish_atomic(src, dest, replace=False)
            self.assertEqual(dest.read_bytes(), b"original")
            client.publish_atomic(src, dest)
            self.assertEqual(dest.read_bytes(), b"new")
            self.assertFalse(src.exists())


class JavaDiscovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, JDK21_HOME="", JAVA_HOME="", GAMEBRIDGE_HOME=str(self.root)))
        self.which = self.enterContext(patch.object(jdk.shutil, "which", return_value=None))

    def home(self, name, version):
        folder = self.root / name
        folder.mkdir()
        (folder / "release").write_text(f'VENDOR="demo"\nJAVA_VERSION="{version}"\n', encoding="utf-8")
        return folder

    def test_priority_and_optional_bridge(self):
        first = self.home("explicit", "21.0.2")
        local = self.home("local", "21")
        default = self.home("default", "21-ea")
        path = self.home("from path", "21.0.13+4")
        self.which.return_value = str(path / "bin/javac")
        os.environ.update(JDK21_HOME=str(first), JAVA_HOME=str(default))
        (self.root / ".local").mkdir()
        client.write(self.root / ".local/toolchain.json", {"jdk": str(local)})
        with patch.object(toolchain, "_launcher", return_value=launcher) as fallback:
            self.assertEqual(launcher.jdk(), first)
            self.assertEqual(toolchain.jdk(), first)
            del os.environ["JDK21_HOME"]
            self.assertEqual(launcher.jdk(), local)
            self.assertEqual(toolchain.jdk(), default)
            del os.environ["JAVA_HOME"]
            self.assertEqual(toolchain.jdk(), path)
            fallback.assert_not_called()
            self.which.return_value = None
            self.assertEqual(toolchain.jdk(), local)
            fallback.assert_called_once_with()

    def test_release_and_failure_types(self):
        for version in ("17", "210.1", "21bad", "22"):
            self.assertIsNone(jdk.find_jdk21(configured=self.home(version, version)))
        invalid = self.home("malformed", "21")
        (invalid / "release").write_text('OTHER_JAVA_VERSION="21"', encoding="utf-8")
        self.assertIsNone(jdk.find_jdk21(configured=invalid))
        with self.assertRaises(client.BridgeError):
            launcher.jdk()
        with patch.object(toolchain, "_launcher", return_value=None), self.assertRaises(RuntimeError):
            toolchain.jdk()


class JavaPackages(unittest.TestCase):
    def test_shared_rejections(self):
        self.assertIs(runtime_export.java_names, java_names)
        for name in ("", ".a", "a.", "a..b", "a-b.c", "a.2b", "a.class", "dev.true", "a._", "x/dir.y"):
            with self.subTest(name=name):
                self.assertFalse(java_names.valid_package(name))
                with self.assertRaisesRegex(ValueError, "Java package"):
                    runtime_export.validate_ids("reef", name, "embedded", None)
                with self.assertRaisesRegex(ValueError, "Java package"):
                    list(player.sources(name, False))

    def test_exporter_policies(self):
        for name in ("Solo", "org._model", "dev.con", "dev.lpt2", "x." * 12 + "y", "a." + "b" * 99):
            with self.subTest(entity_only=name):
                runtime_export.validate_ids("reef", name, "embedded", None)
                with self.assertRaisesRegex(ValueError, "Java package"):
                    list(player.sources(name, False))
        for name in ("java.project", "dev.var", "a.record", "a.yield", "a.sealed", "a.permits"):
            with self.subTest(vfx_only=name):
                self.assertTrue(list(player.sources(name, False)))
                with self.assertRaisesRegex(ValueError, "Java package"):
                    runtime_export.validate_ids("reef", name, "embedded", None)
        for name in ("dev.example.fx_1", "x." * 11 + "y", "a." + "b" * 98):
            with self.subTest(both=name):
                runtime_export.validate_ids("reef", name, "embedded", None)
                self.assertTrue(list(player.sources(name, False)))
