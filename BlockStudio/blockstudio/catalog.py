"""Block registry snapshots, asset hints and search. No client installation needed."""

from __future__ import annotations

import difflib
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from .common import GAME, VERSION, StudioError, load, mapping, require, resource
from .state import State

FORMAT = "blockstudio.catalog/1"
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def _hints(doc):
    """Inferred constraints are useful to authors, but never replace registry definitions."""
    fields = defaultdict(set)
    models = set()

    def observe(row):
        for k, v in row.items():
            if k in ("AND", "OR"):
                for e in v:
                    observe(e)
            else:
                fields[k].update(str(v).lower().lstrip("!").split("|"))

    def model(choice):
        for m in choice if isinstance(choice, list) else [choice]:
            if isinstance(m, dict) and "model" in m:
                models.add(m["model"])

    for key, choice in doc.get("variants", {}).items():
        if key:
            observe(dict(pair.split("=", 1) for pair in key.split(",") if "=" in pair))
        model(choice)
    for part in doc.get("multipart", []):
        observe(part.get("when", {}))
        model(part.get("apply", {}))
    return {"property_hints": {k: sorted(v) for k, v in sorted(fields.items())}, "models": sorted(models)}


class Catalog:
    def __init__(self, data=None):
        data = mapping(data if data is not None else {"blocks": {}}, "catalog")
        if "blocks" not in data:
            data = {"blocks": data}
        self.meta = {k: v for k, v in data.items() if k != "blocks"}
        self.meta["format"] = FORMAT
        self.blocks = mapping(data["blocks"], "blocks")
        self._translations = {"en_us": {}, "zh_cn": {}}
        for key, info in self.blocks.items():
            resource(key)
            mapping(info, key)
            if "states" in info:
                # Vanilla data generator reports/blocks.json.
                default = next((s for s in info.pop("states") if s.get("default")), {})
                info["default"] = default.get("properties", {})
                info.setdefault("properties", {})
            if "properties" in info:
                for name, values in mapping(info["properties"]).items():
                    require(
                        isinstance(values, list) and all(isinstance(v, str) for v in values),
                        f"Invalid values for {key}.{name}",
                        "catalog",
                    )
            if "default" in info:
                State.make(key, mapping(info["default"]))
            if "color" in info:
                require(
                    isinstance(info["color"], str) and COLOR.fullmatch(info["color"]),
                    f"Expected #rrggbb on {key}",
                    "catalog",
                )

    @classmethod
    def read(cls, filename):
        if not filename:
            return cls()
        path = Path(filename)
        if path.suffix in (".txt", ".tsv"):
            entries = {}
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                rid, _, label = line.strip().partition("\t")
                entries[resource(rid)] = {"name": label} if label else {}
            result = cls({"blocks": entries})
        else:
            result = cls(load(path))
        require(result.blocks, "Provided catalogue is empty", "catalog")
        return result

    def as_dict(self):
        return {**self.meta, "blocks": dict(sorted(self.blocks.items()))}

    def stats(self):
        return {
            "blocks": len(self.blocks),
            "namespaces": len({s.partition(":")[0] for s in self.blocks}),
            "with_states": sum("properties" in b for b in self.blocks.values()),
            "named": sum(bool(b.get("name")) for b in self.blocks.values()),
            "collision": sum("collision" in b and not b.get("dynamic") for b in self.blocks.values()),
            "light": sum("light" in b for b in self.blocks.values()),
            "zh_cn": sum(bool(b.get("zh_cn")) for b in self.blocks.values()),
            "models": sum(bool(b.get("models")) for b in self.blocks.values()),
            "shape_format": self.meta.get("shape_format"),
            "game": self.meta.get("game"),
            "data_version": self.meta.get("data_version"),
        }

    def merge(self, other):
        for field in ("game", "data_version", "shape_format"):
            if field in other.meta:
                require(
                    self.meta.get(field, other.meta[field]) == other.meta[field],
                    "Cannot mix catalogue versions",
                    "catalog",
                )
                self.meta[field] = other.meta[field]
        if "mods" in other.meta:
            self.meta.setdefault("mods", {}).update(other.meta["mods"])
        for rid, block in other.blocks.items():
            current = self.blocks.setdefault(rid, {})
            if block.get("source") == "assets" and "properties" in current:
                block = {k: v for k, v in block.items() if k not in ("source", "properties", "default")}
            elif "properties" in block and current.get("source") == "assets":
                current.pop("source", None)
            current.update(block)

    def add_labels(self, path):
        """A translation TSV may contain items and entities. Never invent block IDs from it."""
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            rid, _, label = line.partition("\t")
            if label and rid in self.blocks:
                self.blocks[rid]["name"] = label

    def add_assets(self, path, *, discover=False):
        """Scan JAR/ZIP resources, unpacked packs and local launcher asset indices."""
        translations = {"en_us": {}, "zh_cn": {}}

        def visit(name, read):
            if not name.startswith("assets/") or not name.endswith(".json"):
                return
            parts = name.split("/", 3)
            if len(parts) != 4:
                return
            _, ns, folder, file = parts
            key = file[:-5]
            if folder == "lang" and key in translations:
                d = json.loads(read().decode("utf-8-sig"))
                translations[key].update(mapping(d, name))
            if folder == "blockstates":
                rid = resource(f"{ns}:{key}")
                if discover:
                    self.blocks.setdefault(rid, {"source": "assets"})
                if rid in self.blocks:
                    try:
                        self.blocks[rid].update(_hints(json.loads(read().decode("utf-8-sig"))))
                    except (AttributeError, KeyError, TypeError, ValueError):
                        self.blocks[rid]["custom_model"] = True

        path = Path(path)
        if path.suffix.lower() == ".json" and path.is_file():
            doc = load(path)
            if "objects" in doc:
                for language in translations:
                    entry = doc["objects"].get(f"minecraft/lang/{language}.json")
                    if entry:
                        digest = entry["hash"]
                        require(re.fullmatch("[0-9a-f]{40}", digest), "Invalid local language asset ID")
                        lang = path.parent.parent / "objects" / digest[:2] / digest
                        if lang.is_file():
                            translations[language].update(mapping(load(lang)))
            else:
                require(path.stem in translations, "Use a launcher index or zh_cn.json / en_us.json")
                translations[path.stem].update(mapping(doc))
        elif path.is_dir():
            base = path.parent if path.name == "assets" else path
            require((base / "assets").is_dir(), f"No assets directory in {path}", "catalog")
            for p in (base / "assets").glob("*/*/**/*.json"):
                visit(p.relative_to(base).as_posix(), p.read_bytes)
        else:
            with zipfile.ZipFile(path) as jar:
                for info in jar.infolist():
                    if info.file_size <= 8 * 1024 * 1024:
                        visit(info.filename, lambda info=info: jar.read(info))
        for lang, labels in translations.items():
            self._translations[lang].update(labels)
        for rid, info in self.blocks.items():
            key = info.get("translation", "block." + rid.replace(":", ".").replace("/", "."))
            for language, labels in self._translations.items():
                if key in labels and isinstance(labels[key], str):
                    info[language] = labels[key]
            name = info.get("zh_cn") or info.get("en_us") or info.get("name")
            if name:
                info["name"] = name

    def physical(self, state: State):
        """Resolve state-specific light, collision and outline. Coordinates are sixteenths."""
        info = self.blocks.get(state.id, {})
        props = {**info.get("default", {}), **dict(state.properties)}
        key = ",".join(props[k] for k in sorted(props))
        result = {k: v for k, v in info.items() if k not in ("variants", "lookup")}
        if key in info.get("lookup", {}):
            result.update(info["variants"][info["lookup"][key]])
        return {**result, "state": props}

    def search(self, query="", namespace=None, color=None, limit=20, prop=None, offset=0):
        def rgb(text):
            require(isinstance(text, str) and COLOR.fullmatch(text), "Use #rrggbb for a colour")
            return tuple(int(text[i : i + 2], 16) for i in (1, 3, 5))

        goal = rgb(color) if color else None
        query = query.strip().casefold()
        words = query.split()
        hits = []
        for rid, info in self.blocks.items():
            if namespace and rid.partition(":")[0] != namespace:
                continue
            if prop and prop not in info.get("properties", info.get("property_hints", {})):
                continue
            labels = [rid, rid.split(":")[1], *[info.get(k, "") for k in ("name", "zh_cn", "en_us")]]
            text = " ".join(labels).casefold()
            if not all(w in text for w in words):
                continue
            if goal and "color" not in info:
                continue
            distance = math.dist(goal, rgb(info["color"])) if goal else 0
            rank = 0 if query and query in [v.casefold() for v in labels] else 1
            hits.append((rank, distance, len(rid), rid))
        hits.sort()
        return {
            "total": len(hits),
            "offset": offset,
            "results": [
                {
                    "id": rid,
                    **{
                        k: self.blocks[rid][k]
                        for k in ("name", "color", "light", "default", "source")
                        if k in self.blocks[rid]
                    },
                }
                for *_, rid in hits[offset : offset + limit]
            ],
        }

    def check(self, state: State):
        if state.id not in self.blocks:
            choices = difflib.get_close_matches(state.id, self.blocks, n=4, cutoff=0.65)
            raise StudioError("unknown_block", f"No registry entry for {state.id}", suggestions=choices)
        info = self.blocks[state.id]
        properties = info.get("properties")
        if properties is not None:
            for key, value in state.properties:
                if key not in properties:
                    raise StudioError(
                        "unknown_property", f"{state.id} has no property {key}", allowed=sorted(properties)
                    )
                if value not in properties[key]:
                    raise StudioError(
                        "invalid_property",
                        f"{value} is invalid for {state.id}.{key}",
                        allowed=properties[key],
                    )
        return properties is not None and info.get("source") != "assets"

    def version_ok(self):
        return self.meta.get("data_version", VERSION) == VERSION and self.meta.get("game", GAME) == GAME
