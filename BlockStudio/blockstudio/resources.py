"""Prepare relocatable local profiles and diagnose missing model/texture/registry data."""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from pathlib import Path

from .assets import Assets
from .catalog import Catalog
from .common import integer, require, save
from .state import AIR, parse


def _local(p, folder):
    try:
        return Path(os.path.relpath(Path(p).resolve(), folder)).as_posix()
    except ValueError:
        return Path(p).resolve().as_posix()


def _entries(path):
    root = Path(path)
    require(root.is_dir(), "Missing mods folder", "assets", path=str(root))
    return sorted(
        (p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".jar"),
        key=lambda p: p.name.casefold(),
    )


def audit_resources(catalog, assets, *, namespace=None, limit=12, output=None):
    """Resolve default models with the effective pack order. No Mod code is executed."""
    integer(limit, 0, 256)
    require(catalog.blocks, "Select a non-empty block catalog", "catalog")
    require(assets, "Provide a profile containing assets or one or more --assets", "assets")
    errors = defaultdict(list)
    namespaces = defaultdict(Counter)
    inactive = {
        "minecraft:structure_void",
        "minecraft:barrier",
        "minecraft:light",
        "minecraft:moving_piston",
    } | AIR
    with Assets(assets) as packs:
        for rid, info in sorted(catalog.blocks.items()):
            ns = rid.partition(":")[0]
            if namespace and namespace != ns:
                continue
            counts = namespaces[ns]
            counts["blocks"] += 1

            def issue(key, detail="", *, counts=counts, rid=rid):
                counts[key] += 1
                errors[key].append({"id": rid, **({"detail": detail} if detail else {})})

            if not info.get("zh_cn"):
                issue("missing_zh_cn")
            if "collision" not in info or info.get("dynamic"):
                issue("missing_collision")
            if "light" not in info or info.get("dynamic"):
                issue("missing_light")
            if not catalog.check(parse(rid)):
                issue("unverified")
            if rid in inactive:
                counts["invisible"] += 1
                continue
            # The 1024-texture limit is per render, not per installed modpack.
            packs.images.clear()
            packs.indices.clear()
            try:
                packs.resolve(rid, info.get("default", {}))
                counts["textured"] += 1
                if rid in packs.special:
                    counts["adapters"] += 1
            except (
                KeyError,
                ValueError,
                IndexError,
                TypeError,
                AttributeError,
                OSError,
                OverflowError,
            ) as exc:
                problem = str(exc)[:240]
                if "/blockstates/" in problem:
                    key = "missing_blockstate"
                elif "/textures/" in problem:
                    key = "missing_texture"
                elif "/models/" in problem:
                    key = "missing_parent_or_model"
                else:
                    key = "requires_adapter"
                issue(key, problem)
    totals = sum(namespaces.values(), Counter())
    require(totals, "No blocks from the selected namespace", "catalog", namespace=namespace)
    report = {
        "format": "blockstudio.coverage/1",
        "scope": "default_states",
        "packs": len(assets),
        "totals": dict(totals),
        "namespaces": dict(namespaces),
    }
    if output:
        save(output, {**report, "issues": errors})
        report["report"] = str(output)
    return {**report, "examples": {k: rows[:limit] for k, rows in errors.items()}}


def scan(
    output,
    *,
    minecraft=None,
    mods=None,
    assets=(),
    language=(),
    inputs=(),
    live=False,
    discover=False,
    runtime=None,
    limit=8,
):
    """Build registry, asset profile and diagnostics. Only explicit live=True runs trusted JARs."""
    root = Path(output).resolve()
    paths = [root / f for f in ("profile.json", "catalog.json", "coverage.json", "registry.json")]
    for p in paths:
        require(
            not p.exists(), "Scan destination already contains a profile file", "output_conflict", path=str(p)
        )
    sources = []
    if minecraft:
        sources.append(Path(minecraft))
    if mods:
        sources.extend(_entries(mods))
    sources.extend(Path(a) for a in assets)
    require(sources, "Provide --minecraft, --mods or --assets", "assets")
    cat = Catalog()
    for filename in inputs:
        cat.merge(Catalog.read(filename))
    if live:
        from .runtime import run_probe

        run_probe(snapshot=paths[3], mods=mods, **(runtime or {}))
        cat.merge(Catalog.read(paths[3]))
    infer = discover or not cat.blocks
    for lang in language:
        cat.add_assets(lang)
    for source in sources:
        cat.add_assets(source, discover=infer)
    if infer:
        require(cat.blocks, "No blockstates found in the selected assets", "catalog")
    report = audit_resources(cat, sources, limit=limit, output=paths[2])
    save(paths[1], cat.as_dict())
    save(paths[0], {"catalog": "catalog.json", "assets": [_local(p, root) for p in sources]})
    return {**cat.stats(), "profile": str(paths[0]), "catalog": str(paths[1]), "coverage": report}
