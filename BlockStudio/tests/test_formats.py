import copy
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Scene,
    StudioError,
    assemble,
    compile_scene,
    export_markers,
    export_template,
    import_template,
    nbt,
    split,
    typed,
)
from blockstudio.chunks import fingerprint
from blockstudio.common import VERSION, load, save
from blockstudio.library import library, read_template
from blockstudio.markers import digest


def sparse():
    doc = Scene("test:negative", (256, 256, 256), origin=(-151, -62, -17))
    doc.block((0, 0, 0), "minecraft:stone")
    doc.block((255, 255, 255), "minecraft:stone")
    doc.clear((0, 0, 1), (0, 0, 3))
    doc.group("wing", (5, 0, 0), rotate=90).marker(
        "巡逻", "patrol", (1, 5, 3), to=(3, 6, 1), path=[(1, 5, 3), (1, 5, 4)], facing="west", owner="npc"
    )
    doc.block(
        (45, 20, 42),
        "minecraft:chest[facing=north]",
        nbt={"id": "minecraft:chest", "Items": [], "bonus": typed("long", 2**55)},
    )
    doc.data["entities"] = [
        {
            "pos": [x + 0.25, 14.0, 32.5],
            "blockPos": [x, 14, 32],
            "nbt": {"id": "minecraft:armor_stand", "Invisible": typed("byte", 1)},
        }
        for x in (67, 3, 190)
    ]
    doc.data["nbt_metadata"] = {"author": "工匠", "custom": typed("int_array", [0, 2, 4])}
    return doc


class Format(unittest.TestCase):
    def test_modified_utf_and_all_tag_types(self):
        doc = {
            "a": "a\0b开🧱",
            "b": typed("byte", -128),
            "c": typed("short", 32767),
            "d": 5,
            "e": typed("long", 2**63 - 1),
            "f": typed("float", 1.25),
            "g": 0.25,
            "nested": {"v": [typed("short", 1), typed("short", 2)]},
            "empty": {"$type": "list", "element": "compound", "value": []},
            "reserved": typed("compound", {"$type": "literal", "value": 5}),
        }
        for k in ("long_array", "int_array", "byte_array"):
            doc[k] = typed(k, [-23, 0, 12])
        data = nbt.encode(doc, compress=False)
        self.assertIn(b"\xc0\x80", data)
        self.assertNotIn("🧱".encode(), data)
        self.assertEqual(nbt.decode(data), doc)
        self.assertEqual(nbt.decode(nbt.encode(doc)), doc)
        self.assertEqual(nbt.encode(doc), nbt.encode(dict(reversed(list(doc.items())))))
        for bad in (b"", data + b"x", data[:-2], nbt.encode(doc)[:-6]):
            with self.assertRaises(StudioError):
                nbt.decode(bad)
        for bad in ({"a": [1, "x"]}, {"a": typed("byte", 256)}, {"b": float("inf")}, {"v": None}):
            with self.assertRaises(StudioError):
                nbt.encode(bad)

    def test_legacy_editable_decomposition(self):
        original = sparse()
        for version in (2230, 2586, VERSION):
            original.data["data_version"] = version
            data = export_template(original.compile())
            for mode in ("none", "material", "component", "layer", "island"):
                doc = import_template(data, "test:again", split=mode)
                self.assertEqual(doc["data_version"], version)
                compiled = compile_scene(doc)
                self.assertEqual(export_template(compiled), data)
                self.assertEqual(compiled.inspect((0, 0, 1))["kind"], "air")
                self.assertEqual(compiled.inspect((0, 0, 4))["kind"], "untouched")
                if mode != "none":
                    self.assertGreater(len(compiled.groups), 1)

    def test_version_and_palette_policy(self):
        source = nbt.decode(export_template(sparse().compile()))
        original = source.pop("palette")
        second = copy.deepcopy(original)
        second[next(i for i, b in enumerate(second) if b["Name"] == "minecraft:stone")]["Name"] = "test:brick"
        source["palettes"] = [original, second]
        data = nbt.encode(source)
        with self.assertRaisesRegex(StudioError, "palette-index"):
            import_template(data, "test:pick")
        b = compile_scene(import_template(data, "test:pick", palette_index=1))
        self.assertEqual(b.grid[0, 0, 0].state.id, "test:brick")
        del source["DataVersion"]
        with self.assertRaisesRegex(StudioError, "DataVersion"):
            import_template(nbt.encode(source), "test:pick", palette_index=1)
        self.assertEqual(
            import_template(nbt.encode(source), "test:pick", palette_index=1, assume_version=2230)[
                "data_version"
            ],
            2230,
        )
        source["DataVersion"] = VERSION + 1
        with self.assertRaises(StudioError):
            import_template(nbt.encode(source), "test:pick", palette_index=0)

    def test_sparse_chunks_and_markers(self):
        src = sparse().compile()
        for height in (None, 16, 63):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                result = split(src, root, height=height)
                doc = load(result["layout"])
                self.assertTrue(result["verified"])
                self.assertTrue(any(c["chunk"][0] < 0 for c in doc["chunks"]))
                self.assertEqual(doc["records"], 6)
                after = assemble(root)
                self.assertEqual(fingerprint(after), fingerprint(src))
                self.assertEqual(export_template(after), export_template(src))
                rebuilt = compile_scene(after.source)
                self.assertEqual(digest(src.markers), digest(rebuilt.markers))
                self.assertEqual(export_markers(rebuilt)["count"], 1)
                mark = rebuilt.markers["wing/巡逻"]
                self.assertEqual(mark["world"], (-149, -57, -16))
                self.assertEqual(mark["facing"], "north")
                self.assertEqual(mark["world_path"][-1], (-150, -57, -16))
                self.assertEqual(src.summary()["untouched"], 256**3 - 6)
                original = copy.deepcopy(doc)
                doc["markers"]["wing/巡逻"]["at"] = [0, 0, 0]
                save(result["layout"], doc)
                with self.assertRaisesRegex(StudioError, "markers"):
                    assemble(root)
                save(result["layout"], original)
                file = root / original["chunks"][0]["path"]
                file.write_bytes(file.read_bytes() + b"\0")
                with self.assertRaisesRegex(StudioError, "changed"):
                    assemble(root)

    def test_library_same_id_in_two_jars(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = sparse()
            fixtures = []
            for i, suffix in enumerate(("structures", "structure")):
                src.data["data_version"] = (2230, 2586)[i]
                blob = export_template(src.compile())
                jar = root / f"m{i}.jar"
                with zipfile.ZipFile(jar, "w") as archive:
                    entry = f"data/demo/{suffix}/sub/floor.nbt"
                    archive.writestr(entry, blob)
                self.assertEqual(read_template(str(jar) + "!" + entry), blob)
                fixtures.append(jar)
            report = library(fixtures, output=root / "out", split="component")
            self.assertEqual(report["roundtrips"], 2)
            self.assertEqual(len(list((root / "out").rglob("*.nbt"))), 2)
