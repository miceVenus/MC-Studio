"""No game required. Make sure a bad exchange cannot silently become a new baseline."""

import json
import runpy
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "examples/check_delivery.py")
)
verify = SCRIPT["verify"]


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        for name in SCRIPT["OWNERS"]:
            p = self.base / name
            p.mkdir()
            (p / "README.md").write_text("[open](index.json)", "utf8")
        self.folder = self.base / "EntityStudio"
        self.target = self.folder / "fixture.dat"
        self.target.write_bytes(b"source")
        digest = sha256(self.target.read_bytes()).hexdigest()
        self.ref = {
            "id": "demo:fixture",
            "revision": digest,
            "path": self.target.name,
            "sha256": digest,
        }
        self.dep = self.folder / "source.json"
        self.dep.write_text(json.dumps({"dependencies": [self.ref]}), "utf8")
        self.assertTrue(verify(self.base, write=True)["ok"])
        self.previous = (self.folder / "index.json").read_bytes()

    def test_repeatable_and_detect_extra_or_missing_files(self):
        self.assertTrue(verify(self.base)["ok"])
        self.assertTrue(verify(self.base, write=True)["ok"])
        self.assertEqual((self.folder / "index.json").read_bytes(), self.previous)
        (self.folder / "extra.txt").write_text("x", "utf8")
        self.assertFalse(verify(self.base)["ok"])
        self.target.unlink()
        errors = verify(self.base)["errors"]
        self.assertTrue(
            any("fixture.dat" in error and "None" in error for error in errors)
        )

    def test_invalid_dependency_preserves_all_owners(self):
        untouched = self.base / "GameBridge" / "index.json"
        before = untouched.read_bytes()
        (untouched.parent / "new.png").write_bytes(b"example")
        self.target.write_bytes(b"replacement")
        result = verify(self.base, write=True)
        self.assertFalse(result["ok"])
        self.assertIn("dependencies[0].sha256", result["errors"][0])
        self.assertEqual((self.folder / "index.json").read_bytes(), self.previous)
        self.assertEqual(untouched.read_bytes(), before)

    def test_unsafe_reference_and_broken_image(self):
        self.ref["path"] = "../BattleStudio/README.md"
        self.dep.write_text(json.dumps({"dependencies": [self.ref]}), "utf8")
        (self.folder / "sample.html").write_text(
            '<video poster="absent.png"></video>', "utf8"
        )
        errors = verify(self.base, write=True)["errors"]
        self.assertTrue(any("dependencies[0].path" in error for error in errors))
        self.assertTrue(any("absent.png" in error for error in errors))
        self.assertEqual((self.folder / "index.json").read_bytes(), self.previous)
