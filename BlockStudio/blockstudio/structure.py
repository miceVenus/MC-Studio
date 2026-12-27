"""Read-only inventory of data-pack structure graphs. Never load Java classes or simulate placement."""

from __future__ import annotations

import hashlib
import zipfile
from collections import Counter, defaultdict, deque
from contextlib import ExitStack
from pathlib import Path

from . import nbt
from .audit_view import page
from .common import StudioError, integer, items, keys, loads, mapping, require, resource, save
from .compiler import name
from .integrity import selector
from .markers import digest
from .state import State, pos, within
from .templates import _list
from .web_io import publish

FORMAT = "blockstudio.structure/1"
REPORT = "blockstudio.structure-report/1"
EMPTY = "minecraft:empty"
CORE = {
    "minecraft:jigsaw": "jigsaw",
    "minecraft:structure_block": "structure_block",
    "minecraft:spawner": "spawner",
    "minecraft:trial_spawner": "spawner",
}
MATCH = {
    "trap": ["*:*_trap_*"],
    "container": [
        "minecraft:chest",
        "minecraft:trapped_chest",
        "minecraft:barrel",
        "minecraft:dispenser",
        "minecraft:dropper",
    ],
}


def _id(text):
    require(isinstance(text, str), "Expected a resource ID", "invalid_id")
    return resource(text if ":" in text else "minecraft:" + text)


def _config(value):
    if isinstance(value, str) and value.startswith("data/") and value.endswith(".json"):
        prefix, sep, suffix = value[5:-5].partition("/worldgen/structure/")
        require(sep and "/" not in prefix, "Use data/<namespace>/worldgen/structure/<id>.json", "invalid_id")
        return _id(prefix + ":" + suffix)
    return _id(value)


class _Packs:
    """Look up exact names in reverse priority. No extraction, path search or code execution."""

    def __init__(self, sources, stack):
        self.sources = []
        if isinstance(sources, (str, Path)):
            sources = [sources]
        require(1 <= len(items(sources)) <= 256, "Provide 1 to 256 resource packs", "limit")
        for path in sources:
            require(isinstance(path, (str, Path)), "Use a resource pack path")
            p = Path(path).resolve()
            jar = None
            if not p.is_dir():
                require(
                    p.is_file() and zipfile.is_zipfile(p),
                    "Expected a JAR, ZIP or data pack folder",
                    "pack",
                    file=p.name,
                )
                jar = stack.enter_context(zipfile.ZipFile(p))
            self.sources.append((p, jar))
        self.remaining = 512 * 1024 * 1024

    def get(self, kind, rid):
        ns, part = _id(rid).split(":", 1)
        options = [f"data/{ns}/worldgen/{kind}/{part}.json"]
        if kind == "template":
            options = [f"data/{ns}/{k}/{part}.nbt" for k in ("structure", "structures")]
        for i in reversed(range(len(self.sources))):
            p, jar = self.sources[i]
            for entry in options:
                if jar:
                    try:
                        size = jar.getinfo(entry).file_size
                    except KeyError:
                        continue
                else:
                    file = (p / entry).resolve()
                    require(file.is_relative_to(p), "Resource outside pack", "workspace_path", entry=entry)
                    if not file.is_file():
                        continue
                    size = file.stat().st_size
                self.remaining -= size
                require(
                    self.remaining >= 0 and size <= (nbt.MAX_BYTES if kind == "template" else 8 << 20),
                    "Structure resource exceeds read budget",
                    "limit",
                    entry=entry,
                )
                raw = jar.read(entry) if jar else file.read_bytes()
                source = {
                    "pack": i,
                    "file": p.name,
                    "entry": entry,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
                try:
                    doc = nbt.decode(raw) if kind == "template" else loads(raw.decode("utf-8-sig"))
                    return mapping(doc), source
                except StudioError as exc:
                    exc.details["entry"] = entry
                    raise
        return None


def _matches(spec):
    patterns = {**MATCH, **mapping(spec.get("match", {}))}
    result = {}
    for k, v in patterns.items():
        require(name(k) not in CORE.values(), "Cannot replace a built-in interaction type", kind=k)
        result[k] = selector(v)
    return result


def _inspect(rid, doc, source, matchers, palette_index, unresolved):
    size = pos(doc.get("size"), lo=1, hi=1024)
    palettes = _list(doc["palettes"]) if "palettes" in doc else [doc.get("palette")]
    require(palettes, "Missing palette choices", "multi_palette", template=rid)
    index = integer(palette_index, 0, len(palettes) - 1) if len(palettes) > 1 else 0
    palette = []
    for entry in _list(palettes[index]):
        mapping(entry)
        state = State.make(entry.get("Name"), mapping(entry.get("Properties", {})))
        kinds = [CORE[state.id]] if state.id in CORE else []
        kinds.extend(k for k, f in matchers.items() if f(state))
        palette.append((state, kinds))
    rows = []
    counts = Counter()
    blocks = _list(doc.get("blocks"))
    for b in blocks:
        mapping(b)
        state, kinds = palette[integer(b.get("state"), 0, len(palette) - 1)]
        if not kinds:
            continue
        p = pos(b.get("pos"))
        require(within(p, size), "Interaction outside template", "out_of_bounds", template=rid, local=p)
        row = {"template": rid, "local": list(p), "block": str(state), "kinds": kinds}
        data = mapping(b.get("nbt", {}))
        if "spawner" in kinds:
            spawn = data.get("SpawnData", {})
            if isinstance(spawn, dict):
                entity = spawn.get("entity", spawn)
                if isinstance(entity, dict):
                    row["entity"] = entity.get("id", data.get("EntityId"))
        if "jigsaw" in kinds:
            legacy = data.get("attachment_type", data.get("attachement_type"))
            pool = data.get("pool", data.get("target_pool"))
            if pool is None or (pool != EMPTY and "target" not in data and not legacy):
                unresolved.append({"reason": "missing_jigsaw_data", "template": rid, "local": list(p)})
            row.update(
                pool=_id(pool or EMPTY),
                name=_id(data.get("name", legacy or EMPTY)),
                target=_id(data.get("target", legacy or EMPTY)),
                joint=data.get("joint"),
                orientation=dict(state.properties).get("orientation"),
                final_state=data.get("final_state"),
            )
        if "structure_block" in kinds:
            row.update(mode=data.get("mode"), metadata=data.get("metadata"))
        if "LootTable" in data:
            row["loot_table"] = data["LootTable"]
        counts.update(kinds)
        rows.append(row)
    rows.sort(key=lambda r: tuple(r["local"]))
    return {
        "id": rid,
        "source": source,
        "size": list(size),
        "data_version": doc.get("DataVersion"),
        "palette_index": index,
        "palettes": len(palettes),
        "blocks": len(blocks),
        "counts": dict(counts),
    }, rows


def _elements(pool, element, weight, unresolved, depth=0):
    require(depth < 32, "Too many nested pool elements", "limit", pool=pool)
    mapping(element)
    kind = element.get("element_type", "minecraft:single_pool_element")
    if kind == "minecraft:list_pool_element":
        for child in items(element.get("elements")):
            yield from _elements(pool, child, weight, unresolved, depth + 1)
    elif kind in ("minecraft:single_pool_element", "minecraft:legacy_single_pool_element") and isinstance(
        element.get("location"), str
    ):
        yield {
            "template": _id(element["location"]),
            "weight": weight,
            "element_type": kind,
            "projection": element.get("projection"),
            "processors": element.get("processors"),
        }
    elif kind != "minecraft:empty_pool_element":
        unresolved.append({"reason": "unsupported_element", "pool": pool, "type": kind})


def _endpoint(row):
    return {k: row[k] for k in ("template", "local", "orientation")}


def _connections(ports, pools, unresolved):
    by_name = defaultdict(list)
    for row in ports:
        by_name[row["template"], row["name"]].append(row)
    edges = []
    for start in ports:
        pool = start["pool"]
        if pool == EMPTY:
            continue
        if start["target"] == EMPTY:
            unresolved.append({"reason": "empty_target", "from": _endpoint(start), "pool": pool})
            continue
        visited = set()
        found = set()
        while pool != EMPTY and pool not in visited and pool in pools:
            visited.add(pool)
            for element in pools[pool]["elements"]:
                for end in by_name[element["template"], start["target"]]:
                    key = (end["template"], tuple(end["local"]))
                    if key in found:
                        continue
                    found.add(key)
                    require(len(edges) < 100000, "Too many candidate links", "limit")
                    edges.append(
                        {
                            "from": _endpoint(start),
                            "to": _endpoint(end),
                            "target": start["target"],
                            "pool": pool,
                            "fallback": pool != start["pool"],
                        }
                    )
            pool = pools[pool]["fallback"]
        if not found:
            unresolved.append(
                {
                    "reason": "missing_target",
                    "from": _endpoint(start),
                    "pool": start["pool"],
                    "target": start["target"],
                }
            )
    return edges


def inspect_structure(sources, structure, spec=None, *, output=None):
    """Trace a configuration to template pools, raw NBT interactions and candidate links, without simulating generation."""
    spec = {} if spec is None else mapping(spec)
    keys(spec, "format match palette_index")
    require(spec.get("format", FORMAT) == FORMAT, "Expected " + FORMAT, "version")
    matchers = _matches(spec)
    palette = integer(spec.get("palette_index", 0), 0, 65535)
    root = _config(structure)
    unresolved = []
    pools = {}
    templates = []
    blocks = []
    seen = set()
    with ExitStack() as stack:
        packs = _Packs(sources, stack)
        first = packs.get("structure", root)
        require(first, "Structure configuration not found", "missing_entry", structure=root)
        doc, source = first
        kind = doc.get("type")
        if kind != "minecraft:jigsaw":
            unresolved.append({"reason": "custom_structure_type", "type": kind, "simulated": False})
        start = doc.get("start_pool")
        queue = deque()
        if isinstance(start, str):
            start = _id(start)
            queue.append(("template_pool", start))
        else:
            unresolved.append({"reason": "missing_or_inline_start_pool", "structure": root})
        while queue:
            category, rid = queue.popleft()
            if (category, rid) in seen or (category == "template_pool" and rid == EMPTY):
                continue
            seen.add((category, rid))
            require(len(seen) <= 8192, "Structure graph is too large", "limit")
            pair = packs.get(category, rid)
            if pair is None:
                unresolved.append({"reason": "missing_" + category, "id": rid})
                continue
            obj, origin = pair
            try:
                if category == "template_pool":
                    fallback = _id(obj.get("fallback", EMPTY))
                    elements = []
                    for entry in items(obj.get("elements")):
                        mapping(entry)
                        elements.extend(
                            _elements(
                                rid, entry.get("element"), integer(entry.get("weight", 1), 1), unresolved
                            )
                        )
                    pools[rid] = {"id": rid, "source": origin, "fallback": fallback, "elements": elements}
                    queue.extend(("template", e["template"]) for e in elements)
                    queue.append(("template_pool", fallback))
                else:
                    meta, rows = _inspect(rid, obj, origin, matchers, palette, unresolved)
                    templates.append(meta)
                    blocks.extend(rows)
                    queue.extend(("template_pool", r["pool"]) for r in rows if "pool" in r)
            except StudioError as exc:
                exc.details["entry"] = origin["entry"]
                raise
    ports = [r for r in blocks if "pool" in r]
    links = _connections(ports, pools, unresolved)
    counts = Counter(k for row in blocks for k in row["kinds"])
    report = {
        "format": REPORT,
        "structure": root,
        "source": source,
        "type": kind,
        "start_pool": start,
        "simulated": False,
        "space": "template_local",
        "count_basis": "unique_raw_templates",
        "match": {**MATCH, **spec.get("match", {})},
        "counts": dict(counts),
        "by_block": dict(sorted(Counter(b["block"].partition("[")[0] for b in blocks).items())),
        "pools": list(pools.values()),
        "templates": templates,
        "blocks": blocks,
        "connections": links,
        "unresolved": unresolved,
        "inventory_complete": not any(u["reason"] != "custom_structure_type" for u in unresolved),
    }
    report["revision"] = digest(report)
    if output is not None:
        with publish(output) as stage:
            save(stage / "structure.json", report)
            save(stage / "index.html", page(report))
        report["files"] = {
            "report": str(Path(output) / "structure.json"),
            "viewer": str(Path(output) / "index.html"),
        }
    return report
