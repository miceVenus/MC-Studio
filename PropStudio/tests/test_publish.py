"""Output ownership, revision checks and repeatability on incremental publication."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from propstudio import Project
from propstudio.examples import drawers, example, workshop
from propstudio.export import MANIFEST, plan
from propstudio.validation import dump, read_json
from studio_common.atomic import publish_atomic
from studio_common.project import sha


def files_under(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "生成 01"
        self.project = example("block")

    def test_dry_then_update(self):
        first = self.project.export(self.folder, dry_run=True)
        self.assertFalse(self.folder.exists())
        self.assertEqual(first["delta"]["addedIds"], ["tile"])
        self.assertTrue(self.project.export(self.folder)["ok"])
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.project.export(self.folder)
        keep = self.folder / "README-for-artists.md"
        keep.write_text("custom", "utf-8")
        before = files_under(self.folder)
        tile = self.project.document["blocks"]["tile"]
        tile["hardness"] = 2.5
        delta = self.project.export(self.folder, dry_run=True)["delta"]
        self.assertFalse(delta["conflicts"])
        self.assertTrue(any(k.endswith("Definitions0.java") for k in delta["changed"]))
        self.assertEqual(before, files_under(self.folder))
        self.project.export(self.folder, update=True)
        self.assertEqual(keep.read_text("utf-8"), "custom")
        after = files_under(self.folder)
        self.assertNotEqual(before, after)
        self.assertEqual(self.project.export(self.folder, update=True)["delta"]["changed"], 0)
        self.assertEqual(after, files_under(self.folder))
        self.assertEqual(
            json.loads(after[MANIFEST])["files"],
            {k: sha(v) for k, v in after.items() if k not in (MANIFEST, keep.name)},
        )

    def test_manual_edits_and_unmanaged(self):
        self.folder.mkdir()
        with self.assertRaisesRegex(ValueError, "unmanaged"):
            self.project.export(self.folder, update=True)
        out = self.folder / "child"
        self.project.export(out)
        custom = out / "build.gradle"
        custom.write_text("local edits", "utf-8")
        self.assertFalse(self.project.export(out, dry_run=True)["ok"])
        with self.assertRaisesRegex(ValueError, "build.gradle"):
            self.project.export(out, update=True, allow_breaking=True)
        self.assertEqual(custom.read_text("utf-8"), "local edits")
        source = self.base / "src.json"
        self.project.save(source)
        old = Project.read(source)
        self.project.document["name"] = "Changed"
        self.project.save(source, expected=old.revision)
        with self.assertRaisesRegex(ValueError, "Revision conflict"):
            old.save(source, expected=old.revision)
        self.assertEqual(Project.read(source).revision, self.project.revision)

    def test_migration(self):
        p = drawers()
        p.export(self.folder, mode="embedded")
        blocks = p.document["blocks"]
        blocks.pop("twin_drawers")
        blocks["walnut_drawer"]["components"]["motion"]["parts"]["main"]["slot"] = 2
        blocks["keepsake_cabinet"]["components"]["inventory"]["rows"] = 1
        blocks["static_drawer"]["facing"] = False
        opts = dict(mode="embedded", update=True)
        info = p.export(self.folder, **opts, dry_run=True)["delta"]
        self.assertEqual(info["removedIds"], ["twin_drawers"])
        self.assertEqual(info["changedProperties"], ["static_drawer"])
        self.assertEqual(info["changedSavedData"], ["keepsake_cabinet", "walnut_drawer"])
        with self.assertRaisesRegex(ValueError, "--allow-breaking"):
            p.export(self.folder, **opts)
        p.export(self.folder, **opts, allow_breaking=True)
        self.assertEqual(files_under(self.folder), plan(p.compile(), mode="embedded")[0])
        for changed in ({"package": "my.mod.foo"}, {"mode": "standalone"}):
            with self.assertRaisesRegex(ValueError, "Cannot change"):
                p.export(self.folder, **{**opts, **changed, "allow_breaking": True})

    def test_manifest_owns_no_foreign_paths(self):
        self.project.export(self.folder)
        original = read_json(self.folder / MANIFEST)
        ours = self.folder / "src/main/java/dev/propstudio/mod_workshop/CustomAsset.java"
        ours.write_text("original", encoding="utf-8")
        outside = self.base / "texture.png"
        outside.write_bytes(b"unmanaged")
        for key in (
            "../texture.png",
            "C:/temp/bad",
            "/etc",
            ours.relative_to(self.folder).as_posix(),
            "subfolder\\abc",
            "build.gradle:resource",
        ):
            with self.subTest(key=key):
                data = {**original, "files": {**original["files"], key: sha(ours.read_bytes())}}
                (self.folder / MANIFEST).write_bytes(dump(data))
                with self.assertRaises(ValueError):
                    self.project.export(self.folder, update=True, allow_breaking=True)
                self.assertEqual(ours.read_bytes(), b"original")
                self.assertEqual(outside.read_bytes(), b"unmanaged")
        for name in ("a.class.x", "net..tools", "bad/name", "dev.NUL.abc", "com1.example"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Java package"):
                self.project.export(self.folder, package=name, dry_run=True)

    def test_atomic_failure(self):
        self.project.export(self.folder)
        before = files_under(self.folder)
        self.project.block("second", texture="minecraft:block/sand")

        def fail_manifest(src, dst, **opts):
            if Path(src).parent.name == "new" and Path(dst).name == MANIFEST:
                raise OSError("out of space")
            return publish_atomic(src, dst, **opts)

        with (
            patch("propstudio.export.publish_atomic", fail_manifest),
            self.assertRaisesRegex(OSError, "out of space"),
        ):
            self.project.export(self.folder, update=True)
        self.assertEqual(files_under(self.folder), before)
        self.assertTrue(self.project.export(self.folder, update=True)["ok"])

    def test_patch_preview_and_upgrade(self):
        p = drawers()
        p.export(self.folder)
        metadata = read_json(self.folder / MANIFEST)
        key = metadata["template"]["fixes"][0]["path"]
        f = self.folder / key
        metadata.pop("template")
        metadata.pop("timeline")
        metadata["propstudio"] = "0.4.0"
        metadata["files"][key] = sha(b"previous template")
        (self.folder / MANIFEST).write_bytes(dump(metadata))
        opts = {"dry_run": True, "update": True}
        covered = p.export(self.folder, **opts)
        delta = covered["delta"]
        self.assertFalse(covered["ok"])
        self.assertEqual(delta["previousTemplateVersion"], "0.4.0")
        self.assertEqual(delta["local"][0]["status"], "matches_generated")
        self.assertEqual(delta["local"][0]["coveredFixes"], [delta["template"]["fixes"][0]["id"]])
        f.write_bytes(f.read_bytes() + b"// hand edit")
        before = files_under(self.folder)
        path = self.base / "upgrade.patch"
        review = p.export(self.folder, patch_out=path, **opts)
        self.assertFalse(review["ok"])
        self.assertEqual(review["patch"]["files"], [key])
        self.assertFalse(review["delta"]["local"][0]["coveredFixes"])
        self.assertIn("-// hand edit", path.read_text("utf-8"))
        for invalid in (path, self.folder / "diff.patch", self.base / "no.txt"):
            with self.assertRaises((ValueError, FileExistsError)):
                p.export(self.folder, patch_out=invalid, **opts)
        with self.assertRaisesRegex(ValueError, "Local edits"):
            p.export(self.folder, update=True)
        self.assertEqual(files_under(self.folder), before)

    def test_separate_development_exports(self):
        p = drawers()
        normal = plan(p.compile(), mode="embedded")[0]
        dev = plan(p.compile(), mode="embedded", timeline=True)[0]

        def runtime(files):
            return b"".join(data for k, data in files.items() if k.endswith(".java"))

        self.assertNotIn(b"PropTimeline", runtime(normal))
        self.assertNotIn(b"@observe", runtime(normal))
        self.assertIn(b"lab.prop.v1", runtime(dev))
        self.assertNotIn(b"PropActions.setHooks(", runtime(dev))
        self.assertNotIn(b"PropLab", runtime(dev))
        p.export(self.folder, mode="embedded", timeline=True)
        with self.assertRaisesRegex(ValueError, "instrumentation"):
            p.export(self.folder, mode="embedded", update=True)
        with self.assertRaises(ValueError):
            p.export(self.base / "a", mode="resources", timeline=True)

    def test_equivalent_key_order(self):
        project = workshop()
        doc = json.loads(json.dumps(project.document, sort_keys=True))
        a, b = project.compile(), Project.from_dict(doc).compile()
        self.assertEqual(a.revision, b.revision)
        fa, fb = [plan(p)[0] for p in (a, b)]
        self.assertEqual(fa.keys(), fb.keys())
        for key, v in fa.items():
            if key.endswith(".java"):
                self.assertEqual(v, fb[key], key)
        click = next(v for k, v in fa.items() if k.endswith("/MotionClick.java"))
        self.assertIn(a.revision[:24].encode(), click)
