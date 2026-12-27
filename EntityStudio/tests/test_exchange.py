"""I-01 checks run against the portable package, independent of any renderer."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from entitystudio.exchange import inspect_package
from entitystudio.geometry import sample
from entitystudio.handoff import export
from entitystudio.schema import read


class Exchange(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = read(
            Path(__file__).resolve().parents[1] / "entities/crystal_crab.json"
        )
        self.dest = Path(export(self.data, self.temp.name)["zip"])
        self.original = self.dest.read_bytes()

    def test_signal_order_and_future_contact(self):
        result = inspect_package(self.dest, require_baked=True, entity=self.data["id"])
        self.assertEqual(result["poses"], 191)
        with zipfile.ZipFile(self.dest) as z:
            t = json.loads(z.read("timeline.json"))
            poses = list(
                map(json.loads, z.read("poses/tidal_crush.1.jsonl").splitlines())
            )
            self.assertEqual(list(range(41)), [p["tick"] for p in poses])
            events = t["clips"]["tidal_crush"]["events"]
            self.assertEqual(
                [e["id"] for e in events if e["tick"] == 24],
                ["damage", "fx_impact", "sound_strike"],
            )
            self.assertEqual(
                [
                    e["tick"]
                    for e in events
                    if e["track"] == "fx" and e["socket"] in poses[e["tick"]]["sockets"]
                ],
                [0, 8, 16, 24, 28, 40],
            )
            for job, tick, end in [(t["clips"]["slam"], 16, 36), (t["stage2"], 12, 30)]:
                self.assertEqual(job["length"], end)
                self.assertEqual(
                    [
                        (e["tick"], e.get("sourceTick", e["tick"]))
                        for e in job["events"]
                        if e["id"] == "fx_impact"
                    ],
                    [(tick, 16)],
                )
            c = next(
                c
                for c in json.loads(z.read("contacts.json"))["contacts"]
                if c["volume"] == "dive"
            )
            self.assertEqual(
                (c["warningTick"], c["tick"], c["radius"], len(c["region"]["path"])),
                (16, 24, 0.9375, 21),
            )
            self.assertEqual(
                c["region"], sample(self.data, "tidal_crush", 24)["volumes"]["dive"]
            )
            s = sample(self.data, "tidal_crush", 24, origin=(10, 64, 20), yaw=90)[
                "sockets"
            ]["$root"]
            self.assertEqual(
                [a + 2 * b for a, b in zip(s["pos"], s["forward"])], [8, 64, 20]
            )
        export(self.data, self.temp.name)
        self.assertEqual(self.dest.read_bytes(), self.original)

    def test_invalid_reference_preserves_release(self):
        del self.data["sockets"]["right_claw_tip"]
        with self.assertRaisesRegex(
            ValueError, "crystal_crab.json.*volumes.claw_sweep.socket.*right_claw_tip"
        ):
            export(self.data, self.temp.name)
        self.assertEqual(self.dest.read_bytes(), self.original)

    def test_no_bake_and_mismatch(self):
        export(self.data, self.temp.name, bake=False)
        self.assertTrue(inspect_package(self.dest)["warnings"])
        with self.assertRaisesRegex(ValueError, "no-bake"):
            inspect_package(self.dest, require_baked=True)
        with self.assertRaisesRegex(ValueError, "revision"):
            inspect_package(self.dest, expected="different")

    def test_manifest_and_schema(self):
        with zipfile.ZipFile(self.dest) as z:
            files = {name: z.read(name) for name in z.namelist()}

        def check(message):
            blob = io.BytesIO()
            with zipfile.ZipFile(blob, "w") as w:
                for k, v in files.items():
                    w.writestr(k, v)
            with self.assertRaisesRegex(ValueError, message):
                inspect_package(blob)

        files["timeline.json"] = files["timeline.json"].replace(
            b"entitystudio.timeline/1", b"entitystudio.timeline/9"
        )
        check("hashes.json.*timeline.json")
        hashes = json.loads(files["hashes.json"])
        hashes["timeline.json"] = hashlib.sha256(files["timeline.json"]).hexdigest()
        files["hashes.json"] = json.dumps(hashes).encode()
        check("timeline.json.format")
        files["stale.json"] = b"{}"
        check("hashes.json")
