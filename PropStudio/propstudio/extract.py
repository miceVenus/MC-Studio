"""Create a portable selection and verify it by compiling the serialized result again."""

from __future__ import annotations

import base64
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from studio_common.project import sha

from .family import expand
from .inspect import Frame
from .project import Project, save_bytes
from .resources import craft, tags
from .templates import FORM_SLOTS, combinations
from .validation import MAX_SOURCE, decode, dump, require, string


def _closure(pack, block, family):
    require((block is None) != (family is None), "Select exactly one block or family")
    if block is not None:
        key = string(block, "block").removeprefix(pack.ns + ":")
        require(key in pack.blocks, f"Unknown block {block}")
        roots = [key]
    else:
        name = string(family, "family").removeprefix(pack.ns + ":")
        roots = [b.key for b in pack.blocks.values() if b.origin.startswith(name + "/")]
        require(roots, f"Unknown family {family}")
    local = {b.id: b.key for b in pack.blocks.values()}
    members = defaultdict(list)
    for b in pack.blocks.values():
        for tag in tags(b)["item"]:
            members[tag].append(b.id)
    included = set()
    pending = list(roots)
    edges = set()

    def edge(kind, ref):
        edges.add((b.id, kind, ref, ref in local))
        if ref in local and local[ref] not in included:
            pending.append(local[ref])

    while pending:
        key = pending.pop()
        if key in included:
            continue
        included.add(key)
        b = pack.blocks[key]
        if base := b.cfg.get("base"):
            edge("base", pack.ns + ":" + base)
        if b.cfg["recipe"]:
            for item in craft(b)["key"].values():
                if "item" in item:
                    edge("recipe", item["item"])
                else:
                    tag = item["tag"]
                    edge("recipe", "#" + tag)
                    for member in members[tag]:
                        edge("tag:" + tag, member)
        if b.cfg["drop"] not in ("none", "self"):
            edge("drop", b.cfg["drop"])
        if loot := b.components.get("inventory", {}).get("loot"):
            edges.add((b.id, "loot_table", loot, False))
        if "host" in b.components:
            edges.add((b.id, "host", "PropActions.Hooks", False))
        for spec in [*b.rig.get("parts", {}).values(), b.components.get("switch", {})]:
            for k in ("open_sound", "close_sound", "on_sound", "off_sound"):
                if sound := spec.get(k):
                    edges.add((b.id, "sound", sound, False))
    return (
        roots,
        sorted(included),
        [{"from": src, "kind": kind, "ref": ref, "included": own} for src, kind, ref, own in sorted(edges)],
    )


class _Materials:
    """Walk texture fields only. A cube texture is a slot, not a project alias."""

    def __init__(self, textures):
        self.textures = textures
        self.output = {}

    def embed(self, spec):
        if isinstance(spec, str) and spec in self.textures.paths:
            png = self.textures.files[self.textures.paths[spec]]
            return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        return spec

    def use(self, spec):
        if not isinstance(spec, str):
            return spec
        if spec in self.textures.aliases:
            if spec not in self.output:
                source = self.textures.sources[spec]
                self.output[spec] = self.embed(source)
                if isinstance(source, str) and source in self.textures.files:
                    self.output[spec] = self.local(source)
            return spec
        return self.local(spec) if spec in self.textures.files else self.embed(spec)

    def local(self, rid):
        if rid not in self.textures.files:
            return rid
        name = rid.split(":block/", 1)[1]
        if name in self.textures.aliases:
            self.use(name)
            return rid
        # A qualified reference may point at an anonymous texture defined by an omitted block.
        return "data:image/png;base64," + base64.b64encode(self.textures.files[rid]).decode("ascii")

    def rewrite(self, spec):
        if "texture" in spec:
            spec["texture"] = self.use(spec["texture"])
        for slot, value in spec.get("textures", {}).items():
            spec["textures"][slot] = self.use(value)
        for row in spec.get("variants", []) + spec.get("alternates", []):
            self.rewrite(row)


def _document(pack, keys):
    doc = {k: v for k, v in pack.document.items() if k not in ("families", "blocks", "textures")}
    doc.update(blocks={}, families={})
    rows = expand(pack.document, [])
    materials = _Materials(pack.textures)
    selected = defaultdict(list)
    for key in keys:
        b = pack.blocks[key]
        if b.origin.startswith("blocks."):
            item = deepcopy(pack.document["blocks"][key])
            materials.rewrite(item)
            doc["blocks"][key] = item
        else:
            selected[b.origin.split("/")[0]].append(key)
    for family, keep in selected.items():
        spec = deepcopy(pack.document["families"][family])
        forms = spec.pop("forms")
        # Retain family editing, including custom IDs and form-relative base names.
        # Use only effective slots so that an omitted door cannot drag in its textures.
        inherited = set()
        spec["forms"] = {}
        shared = False
        for key in keep:
            form = pack.blocks[key].form
            config = forms[form] if isinstance(forms, dict) else {}
            if "texture" not in config and "base" not in config:
                shared = True
            for slot in FORM_SLOTS.get(form, ()):
                if slot in config:
                    config[slot] = materials.use(config[slot])
                    config.get("textures", {}).pop(slot, None)
                elif slot not in config.get("textures", {}):
                    inherited.add(slot)
            materials.rewrite(config)
            spec["forms"][form] = config
        if "textures" in spec:
            spec["textures"] = {k: materials.use(v) for k, v in spec["textures"].items() if k in inherited}
        if isinstance(forms, list):
            spec["forms"] = [k for k in forms if k in spec["forms"]]
        spec["texture"] = materials.use(spec["texture"] if shared else rows[keep[0]][0]["texture"])
        doc["families"][family] = spec
    doc["textures"] = materials.output
    return doc


def _verify(before, after, keys):
    require(set(after.blocks) == set(keys), "Extraction changed the selected block IDs")
    require(not after.textures.paths, "Extraction left a local file reference")
    samples = states = 0
    cache = {}

    def material(pack, rid):
        if rid not in pack.textures.files:
            return rid
        key = (id(pack), rid)
        if key not in cache:
            cache[key] = sha(pack.textures.files[rid])
        return cache[key]

    def slots(pack, values):
        return {key: material(pack, rid) for key, rid in values.items()}

    for key in keys:
        a, b = before.blocks[key], after.blocks[key]
        for field in ("form", "origin", "en", "zh", "color", "domains", "cfg", "components", "rig"):
            require(getattr(a, field) == getattr(b, field), f"{key}: changed {field}")
        require(slots(before, a.textures) == slots(after, b.textures), f"{key}: changed texture")
        require(
            [(material(before, r), w) for r, w in a.alternates]
            == [(material(after, r), w) for r, w in b.alternates],
            f"{key}: changed alternates",
        )
        for state in combinations(a.domains):
            require(a.physical(state) == b.physical(state), f"{key}: changed shape at {state}")
            states += 1
        for selector, view in a.views.items():
            clone = b.views[selector]
            require(view.model == clone.model, f"{key}: changed model at {selector}")
            require(
                slots(before, view.textures) == slots(after, clone.textures),
                f"{key}: changed variant texture",
            )
        for name, clip in a.rig.get("clips", {}).items():
            for tick in (0, clip["length"] / 2, clip["length"]):
                p, q = (Frame(item, item.defaults, name, tick) for item in (a, b))
                require(
                    p.matrices == q.matrices and p.sample([0, 0, 0], None) == q.sample([0, 0, 0], None),
                    f"{key}: changed pose in {name} at {tick}",
                )
                samples += 1
    return {
        "states": states,
        "poseSamples": samples,
        "textureSHA256": {rid: material(after, rid) for rid in sorted(after.textures.files)},
    }


def extract(project, output, *, block=None, family=None, strict=False, dry_run=False):
    path = Path(output).absolute()
    require(path.suffix.lower() == ".json", "Use a new .json output")
    require(not path.exists() and not path.is_symlink(), "Extraction output already exists")
    original = project.compile()
    roots, keys, edges = _closure(original, block, family)
    data = dump(_document(original, keys))
    require(len(data) <= MAX_SOURCE, "Portable JSON exceeds 16 MiB. Reduce the selection or use bundle")
    clone = Project.from_dict(decode(data), base=path.parent)
    pack = clone.compile(strict=strict)
    checks = _verify(original, pack, keys)
    if not dry_run:
        save_bytes(path, data)
    return {
        "ok": True,
        "dry_run": dry_run,
        "path": str(path),
        "revision": clone.revision,
        "packRevision": pack.revision,
        "sourceRevision": project.revision,
        "selected": roots,
        "blocks": keys,
        "dependencies": edges,
        "textures": len(pack.textures.files),
        "externalTextures": sorted(pack.textures.external - pack.textures.files.keys()),
        "verified": checks,
        "warnings": pack.warnings,
    }
