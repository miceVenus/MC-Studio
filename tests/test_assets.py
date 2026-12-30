"""Exercise P0 with repository-generated documents, without any Atlas installation or private samples."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mcstudio.assets import store
from mcstudio.cli import main
from mcstudio.workspace import ASSETS
from studio_common.nbt import encode as nbt
from studio_common.project import sha
from VFXStudio import Project

SCENE = "scenes/test/pier.json"
ENTITY = "EntityStudio/entities/crystal_crab.json"
EFFECT = "VFXStudio/test/pier.json"
LOCK = "atlas.lock.json"
NBT = "data/test/structure/pier.nbt"
CUSTOM = "studio_test:opal"


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, bytes):
        data = (json.dumps(data, ensure_ascii=False, indent=2) + "\r\n").encode()
    path.write_bytes(data)
    return sha(data)


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): sha(p.read_bytes()) if p.is_file() else None for p in root.rglob("*")
    }


class AssetImport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / "作者 workspace"
        self.src = self.base / "export"
        self.catalog = self.base / "blocks.json"
        self.root.mkdir()
        put(self.root / LOCK, b"previous unrelated lock")
        put(self.root / "scenes/handmade.json", {"custom": True})
        put(self.catalog, {CUSTOM: {"properties": {}}, "minecraft:stone": {"properties": {}}})
        self.lock = {
            "format": "atlas.lock/1",
            "minecraft": "1.21.1",
            "status": "internal",
            "vanilla": False,
            "nbt": True,
            "assets": [],
        }
        self.scene = {
            "format": "blockstudio.scene/1",
            "id": "test:pier",
            "size": [3, 3, 3],
            "nodes": [
                {"op": "box", "from": [0, 0, 0], "to": [2, 0, 2], "block": "minecraft:stone"},
                {"op": "block", "at": [1, 1, 1], "block": CUSTOM},
                {
                    "op": "marker",
                    "at": [1, 2, 1],
                    "name": "glow",
                    "kind": "vfx",
                    "data": {"effect": "test:pier"},
                },
            ],
        }
        template = put(self.src / NBT, nbt({"DataVersion": 3955}))
        self.pier = self.add("building", SCENE, self.scene)
        self.pier.update(requires=["studio_test"], template={"path": NBT, "sha256": template})
        self.crab = self.add("creature", ENTITY, (ASSETS / ENTITY).read_bytes())
        self.save()

    def save(self):
        put(self.src / LOCK, self.lock)

    def add(self, key, path, data):
        digest = put(self.src / path, data)
        item = {
            "id": key,
            "version": "2.0",
            "origin": "collection/" + key,
            "sourceRelease": "r4",
            "source": digest,
            "path": path,
            "sha256": digest,
            "replacements": {},
            "requires": [],
            "credit": "Studio test",
            "license": "MIT",
            "review": "pending",
        }
        self.lock["assets"].append(item)
        return item

    def effect(self):
        self.add("glimmer", EFFECT, {**Project.example().doc, "id": "test:pier"})
        self.save()

    def cli(self, *args, ok=True):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--root", str(self.root), "assets", *map(str, args)])
        report = json.loads(output.getvalue())
        self.assertEqual(report["ok"], ok, report)
        self.assertEqual(code == 0, ok, report)
        return report

    def preview(self, *, ok=True, expect=None, catalog=True):
        args = ["import", "--from", self.src]
        if catalog:
            args.extend(["--catalog", self.catalog])
        if expect is not None:
            args.extend(["--apply", "--expect", expect])
        return self.cli(*args, ok=ok)

    def apply(self):
        return self.preview(expect=self.preview()["planId"])

    def test_prop_family_ownership_and_mixed_delivery(self):
        self.effect()
        prop = dict(
            format="propstudio/1",
            namespace="demo",
            families={"amber": {"texture": "#123456", "forms": ["block", "slab"]}},
        )
        name = "PropStudio/demo/amber.json"
        self.add("amber", name, prop)
        self.save()
        item = self.preview()["items"][-1]
        self.assertEqual(item["blockIds"], ["demo:amber_block", "demo:amber_slab"])
        self.apply()
        self.assertEqual(self.preview()["items"][-1]["state"], "unchanged")
        (self.root / name).unlink()
        self.lock["assets"].clear()
        self.add(
            "other",
            "PropStudio/demo/other.json",
            dict(format="propstudio/1", namespace="demo", blocks={"amber_slab": {"texture": "#777777"}}),
        )
        self.save()
        self.assertEqual(self.preview(ok=False)["items"][0]["state"], "conflict")

    def test_prop_duplicate_unregistered_and_unlisted_png(self):
        doc = dict(format="propstudio/1", namespace="demo", blocks={"tile": {"texture": "#123456"}})
        self.add("tiles", "PropStudio/demo/tiles.json", doc)
        self.save()
        put(self.root / "PropStudio/other/place.json", doc)
        self.assertEqual(self.preview(ok=False)["items"][-1]["state"], "conflict")
        self.add("more", "PropStudio/demo/more.json", doc)
        self.save()
        issue = self.preview(ok=False)["items"][-1]["issues"][0]
        self.assertEqual(issue["code"], "duplicate_block_id")
        self.assertEqual(issue["value"], "demo:tile")
        self.assertEqual(issue["occupiedBy"], "tiles")
        self.add(
            "external",
            "PropStudio/demo/file.json",
            dict(format="propstudio/1", namespace="demo", blocks={"loose": {"texture": "unlisted.png"}}),
        )
        self.save()
        failure = self.preview(ok=False)["items"][-1]
        self.assertEqual(failure["state"], "invalid")
        self.assertIn("embed", failure["issues"][0]["message"])

    def vanilla(self):
        self.lock.update(vanilla=True, nbt=False)
        self.scene["nodes"][1]["block"] = "minecraft:stone"
        self.pier.pop("template")
        self.pier.update(
            replacements={CUSTOM: "minecraft:stone"}, requires=[], sha256=put(self.src / SCENE, self.scene)
        )
        self.save()

    def test_preview_apply_repeat_and_offline_status(self):
        self.effect()
        original, files = snapshot(self.root), snapshot(self.src)
        pre = self.preview()
        self.assertEqual(pre["summary"], {"new": 3, "derived_skipped": 1})
        self.assertEqual(pre["items"][0]["template"]["state"], "derived_skipped")
        self.assertTrue(pre["canApply"])
        self.assertEqual(snapshot(self.root), original)
        done = self.preview(expect=pre["planId"])
        self.assertEqual(done["imported"], 3)
        batch = self.root / ".mcstudio/imports" / done["batchId"]
        self.assertEqual((batch / LOCK).read_bytes(), (self.src / LOCK).read_bytes())
        self.assertEqual(len(json.loads((batch / "receipt.json").read_bytes())["items"]), 3)
        for path in (SCENE, ENTITY, EFFECT):
            self.assertEqual((self.src / path).read_bytes(), (self.root / path).read_bytes())
        self.assertFalse((self.root / NBT).exists())
        self.assertEqual((self.root / LOCK).read_bytes(), b"previous unrelated lock")
        after = snapshot(self.root)
        self.assertEqual(self.apply()["skipped"], 3)
        self.assertEqual(snapshot(self.root), after)
        self.assertEqual(snapshot(self.src), files)
        self.assertTrue(original.items() <= after.items())
        put(self.root / ENTITY, b"unfinished model")
        (self.root / EFFECT).unlink()
        away = self.src.rename(self.base / "offline")
        rows = {r["id"]: r for r in self.cli("status")["items"]}
        self.assertEqual(rows["creature"]["state"], "local_modified")
        self.assertEqual(rows["creature"]["sourceRelease"], "r4")
        self.assertEqual(rows["creature"]["credit"], "Studio test")
        self.assertEqual(rows["glimmer"]["state"], "missing")
        self.assertEqual(rows["building"]["review"], "pending")
        away.rename(self.src)
        before = snapshot(self.root)
        self.assertEqual(self.preview(ok=False)["summary"]["local_modified"], 1)
        self.assertEqual(snapshot(self.root), before)

    def test_dependency_errors_and_workspace_catalog(self):
        self.assertEqual(
            self.preview(catalog=False, ok=False)["items"][0]["issues"][0]["code"], "catalog_required"
        )
        put(self.catalog, {"minecraft:stone": {"properties": {}}})
        bad = self.preview(ok=False)
        detail = bad["items"][0]["issues"][0]
        self.assertEqual(
            (detail["code"], detail["block"], detail["at"]), ("unknown_block", CUSTOM, "nodes[1]")
        )
        self.assertFalse(bad["canApply"])
        self.preview(ok=False, expect=bad["planId"])
        self.assertFalse((self.root / ".mcstudio").exists())
        self.vanilla()
        put(self.root / ".mcstudio/catalog.json", self.catalog.read_bytes())
        plan = self.preview(catalog=False)
        self.assertEqual((plan["items"][0]["blocks"], plan["items"][0]["markers"]), (10, 1))
        self.preview(catalog=False, expect=plan["planId"])
        self.assertEqual(
            json.loads((self.root / SCENE).read_bytes())["nodes"][2]["data"]["effect"], "test:pier"
        )
        item = next(r for r in self.cli("status")["items"] if r["path"] == SCENE)
        self.assertNotEqual(item["source"], item["sha256"])
        self.assertEqual(item["replacements"], {CUSTOM: "minecraft:stone"})

    def test_collect_multiple_missing_states_without_masking_first_location(self):
        self.scene["nodes"].append({"op": "block", "at": [2, 1, 2], "block": "extra:rune[lit=true]"})
        self.pier["sha256"] = put(self.src / SCENE, self.scene)
        self.save()
        put(self.catalog, {"minecraft:stone": {"properties": {}}})
        result = self.preview(ok=False)
        issues = result["items"][0]["issues"]
        self.assertEqual(issues[0]["at"], "nodes[1]")
        self.assertEqual([i["state"] for i in issues], [CUSTOM, "extra:rune[lit=true]"])
        self.assertFalse(result["canApply"])

    def test_changes_are_per_component(self):
        self.effect()
        self.apply()
        self.vanilla()
        report = self.preview(ok=False)
        self.assertEqual(report["summary"]["unchanged"], 2)
        self.assertEqual(report["items"][0]["state"], "incoming_changed")
        self.assertIn("replacements", report["items"][0]["changes"])
        self.assertEqual(
            report["items"][0]["differences"]["replacements"],
            {"imported": {}, "incoming": {CUSTOM: "minecraft:stone"}},
        )
        put(self.root / SCENE, {"local": True})
        self.assertEqual(self.preview(ok=False)["items"][0]["state"], "both_changed")
        self.crab["sourceRelease"] = "r5"
        self.save()
        self.assertEqual(self.preview(ok=False)["items"][1]["changes"], ["sourceRelease"])

    def test_mixed_batch_keeps_prior_ownership(self):
        self.lock["assets"] = [self.crab]
        self.save()
        first = self.preview(catalog=False)
        batch = self.preview(catalog=False, expect=first["planId"])["batchId"]
        self.lock["assets"].append(self.pier)
        self.save()
        report = self.apply()
        self.assertEqual((report["imported"], report["skipped"]), (1, 1))
        rows = self.cli("status")["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(next(r["batchId"] for r in rows if r["path"] == ENTITY), batch)
        self.pier["id"] = "other"
        self.save()
        self.assertEqual(self.preview(ok=False)["items"][1]["state"], "conflict")

    def test_conflicts_include_renamed_files_and_identical_untracked_copy(self):
        put(self.root / SCENE, (self.src / SCENE).read_bytes())
        put(self.root / "EntityStudio/entities/renamed.json", (self.src / ENTITY).read_bytes())
        report = self.preview(ok=False)
        self.assertEqual(report["summary"]["conflict"], 2)
        self.assertEqual(report["items"][1]["issues"][0]["code"], "native_id_taken")
        self.assertFalse((self.root / ".mcstudio").exists())

    def test_requires_confirmation_and_rechecks_destinations(self):
        plan = self.preview()
        for flags in (["--apply"], ["--expect", plan["planId"]]):
            error = self.cli("import", "--from", self.src, *flags, ok=False)["error"]
            self.assertEqual(error["code"], "confirmation_required")
        put(self.root / ENTITY, b"claimed")
        before = snapshot(self.root)
        self.assertEqual(self.preview(ok=False, expect=plan["planId"])["error"]["code"], "stale_plan")
        self.assertEqual(snapshot(self.root), before)

    def test_recheck_inputs_and_receipts(self):
        plan = self.preview()["planId"]
        for path in (self.src / LOCK, self.src / NBT, self.src / SCENE, self.catalog):
            with self.subTest(path=path):
                data = path.read_bytes()
                put(path, data + b" ")
                self.assertEqual(self.preview(ok=False, expect=plan)["error"]["code"], "stale_plan")
                self.assertFalse((self.root / ".mcstudio").exists())
                put(path, data)
        put(self.root / "unrelated.txt", b"notes")
        report = self.preview(expect=plan)
        plan = self.preview()["planId"]
        batch = self.root / ".mcstudio/imports" / report["batchId"]
        receipt = batch / "receipt.json"
        put(receipt, receipt.read_bytes() + b" ")
        self.assertEqual(self.preview(ok=False, expect=plan)["error"]["code"], "stale_plan")
        put(batch / LOCK, b"{}")
        self.assertEqual(self.cli("status", ok=False)["error"]["code"], "invalid_history")

    def test_invalidated_manifest_and_nested_root(self):
        preview = self.preview()
        put(self.src / LOCK, b"{")
        before = snapshot(self.root)
        rejected = self.preview(ok=False, expect=preview["planId"])
        self.assertEqual(rejected["error"]["code"], "stale_plan")
        self.assertEqual(rejected["error"]["cause"]["code"], "json")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(
            self.cli("import", "--from", self.root, ok=False)["error"]["code"], "overlapping_roots"
        )

    def test_batch_errors_are_aggregated(self):
        put(self.src / NBT, b"corrupt")
        put(self.src / ENTITY, b"corrupt")
        self.assertEqual(self.preview(ok=False)["summary"]["invalid"], 2)
        self.crab["path"] = "../escape.json"
        self.pier["template"]["path"] = "data/../escape.nbt"
        self.save()
        report = self.preview(ok=False)
        for row in report["items"]:
            self.assertEqual(row["issues"][0]["code"], "unsafe_path")
        self.assertFalse((self.base / "escape.json").exists())

    def test_duplicate_identity_case_and_format(self):
        copy = {**self.crab, "path": ENTITY.upper()}
        self.lock["assets"].append(copy)
        self.save()
        result = self.preview(ok=False)
        codes = {i["code"] for i in result["items"][1]["issues"]}
        self.assertTrue({"duplicate_id", "duplicate_path"} <= codes)
        self.lock["assets"].pop()
        self.pier["sha256"] = put(self.src / SCENE, {**self.scene, "id": "test:different"})
        self.save()
        self.assertEqual(self.preview(ok=False)["items"][0]["issues"][0]["code"], "path_mismatch")
        self.lock["minecraft"] = "wrong"
        self.save()
        self.assertEqual(self.preview(ok=False)["error"]["code"], "minecraft_version")
        self.lock["format"] = "unexpected"
        self.save()
        self.assertEqual(self.preview(ok=False)["error"]["code"], "unsupported_format")

    def test_scene_reference_only_reads_verified_delivery(self):
        other = {**self.scene, "id": "test:inner", "nodes": self.scene["nodes"][:1]}
        path = "scenes/test/inner.json"
        put(self.src / path, other)
        self.scene["nodes"] = [{"op": "reference", "name": "child", "file": "inner.json"}]
        self.pier["sha256"] = put(self.src / SCENE, self.scene)
        self.save()
        self.assertEqual(self.preview(ok=False)["items"][0]["issues"][0]["code"], "reference")
        self.add("inner", path, other)
        self.save()
        self.assertEqual(self.preview()["items"][0]["blocks"], 9)

    def test_native_errors(self):
        self.effect()
        for item in self.lock["assets"][1:]:
            path = self.src / item["path"]
            doc = json.loads(path.read_bytes())
            del doc["name"]
            item["sha256"] = put(path, doc)
        self.save()
        result = self.preview(ok=False)
        self.assertEqual(result["summary"]["invalid"], 2)
        self.assertIn("name", result["items"][1]["issues"][0]["message"])

    def test_directory_links_are_not_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        try:
            (self.root / "EntityStudio").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Directory links unavailable on this host")
        self.assertEqual(self.preview(ok=False)["items"][1]["issues"][0]["code"], "unsafe_path")
        self.assertFalse(list(outside.iterdir()))
        (self.root / "EntityStudio").unlink()
        original = self.src / "scenes"
        original.rename(outside / "scenes")
        original.symlink_to(outside / "scenes", target_is_directory=True)
        self.assertEqual(self.preview(ok=False)["items"][0]["issues"][0]["code"], "unsafe_path")

    def test_rollback_after_document_or_receipt_failure(self):
        original = store._publish
        plan = self.preview()["planId"]
        before = snapshot(self.root)
        for fail_at in (2, 4):
            calls = 0

            def fail(staged, dest, fail_at=fail_at):
                nonlocal calls
                calls += 1
                if calls == fail_at:
                    raise OSError("injected failure")
                original(staged, dest)

            with self.subTest(fail_at=fail_at), patch.object(store, "_publish", side_effect=fail):
                result = self.preview(ok=False, expect=plan)
                self.assertEqual(result["error"]["code"], "write_failed")
                self.assertEqual(snapshot(self.root), before)

    def test_racing_writer_and_busy_lock(self):
        plan = self.preview()["planId"]
        with store.writer(self.root):
            self.assertEqual(self.preview(ok=False)["error"]["code"], "import_busy")
        original = store._publish

        def interrupt(staged, dest):
            if dest == self.root / ENTITY:
                put(dest, b"other work")
            original(staged, dest)

        with patch.object(store, "_publish", side_effect=interrupt):
            self.assertEqual(self.preview(ok=False, expect=plan)["error"]["code"], "stale_plan")
        self.assertEqual((self.root / ENTITY).read_bytes(), b"other work")
        self.assertFalse((self.root / SCENE).exists())
        self.assertFalse((self.root / ".mcstudio").exists())
