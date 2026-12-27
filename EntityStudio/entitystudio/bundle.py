"""Shared embedded output with isolated generated files and optional client-side appearance rules."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

from . import workspace
from .compiler import compile_one, home, publish_atomic
from .motion import compile_graph
from .runtime_export import gradle_project, render_sources, save, template, validate_ids
from .schema import encode, number, read, require, valid_name

FORMAT = "entitystudio.shared/1"
RESOURCE = r"[a-z0-9_.-]+:[a-z0-9_./-]+"
FLAGS = {"passenger", "vehicle", "baby", "named", "leashed", "owned", "tamed"}


def resolve_entries(doc, base="."):
    if isinstance(doc, (str, Path)):
        base = Path(doc).resolve().parent
        doc = read(doc)
    if isinstance(doc, list):
        doc = {"entities": doc}
    require(
        isinstance(doc, dict)
        and set(doc) <= {"entities", "performance", "replacements"},
        "Invalid bundle",
    )
    rows = doc.get("entities")
    require(isinstance(rows, list) and rows, "Expected one or more entities")
    entries = {}
    for row in rows:
        if isinstance(row, str):
            row = {"id": row}
        require(
            isinstance(row, dict)
            and set(row) <= {"id", "source", "motion", "groups", "performance", "qa"},
            "Invalid entity entry",
        )
        key = row["id"].removeprefix("entitystudio:")
        valid_name(key, "entity")
        require(key not in entries, "Duplicate model " + key)
        r = dict(row)
        for k in ("source", "motion", "qa"):
            if isinstance(r.get(k), (str, Path)):
                r[k] = read(Path(base) / r[k])
        if "source" not in r:
            r["source"] = workspace.source(key)
        require(
            r["source"]["id"] == "entitystudio:" + key, "Source mismatch for " + key
        )
        r.setdefault("performance", doc.get("performance", False))
        entries[key] = r
    rules = doc.get("replacements", [])
    require(isinstance(rules, list), "Expected a list of replacement rules")
    checked = []
    for r in rules:
        require(
            isinstance(r, dict)
            and set(r) <= {"target", "model", "conditions"}
            and r["model"] in entries
            and re.fullmatch(RESOURCE, r["target"])
            and r["target"] != "minecraft:player",
            "Invalid appearance rule",
        )
        c = r.get("conditions", {})
        require(
            isinstance(c, dict) and set(c) <= FLAGS | {"dimension", "min_height_ratio"},
            "Invalid appearance conditions",
        )
        for k in FLAGS & c.keys():
            require(type(c[k]) is bool, "Expected boolean " + k)
        if "dimension" in c:
            require(re.fullmatch(RESOURCE, c["dimension"]), "Invalid dimension")
        if "min_height_ratio" in c:
            number(c["min_height_ratio"], 0, 10, "min_height_ratio")
        checked.append({**r, "conditions": c})
    return entries, checked


def _code(root, namespace, package):
    render_sources(root, package, namespace, None, "embedded", None, None)
    for folder, name in (("client", "Coats"), ("mixin", "CoatMixin")):
        text = (
            template(name)
            .replace("dev.entitystudio", package)
            .replace("@NS@", namespace)
        )
        save(
            root
            / "src/main/java"
            / Path(*package.split("."))
            / folder
            / (name + ".java"),
            text,
        )
    config = namespace + ".entitystudio.mixins.json"
    save(
        root / "src/main/resources" / config,
        encode(
            {
                "required": True,
                "minVersion": "0.8",
                "package": package + ".mixin",
                "compatibilityLevel": "JAVA_21",
                "client": ["CoatMixin"],
                "injectors": {"defaultRequire": 1},
            }
        ),
    )
    gradle_project(root, namespace, package, "embedded", "shared")
    declaration = '[[mixins]]\nconfig="' + config + '"\n'
    toml = root / "verify/resources/META-INF/neoforge.mods.toml"
    save(toml, toml.read_text("utf8") + "\n" + declaration)
    save(
        root / "README.md",
        f"""# {namespace} shared renderer

Merge only src/main into the host. Keep your controllers in a separate source directory.
Keep META-INF/LICENSE-EntityStudio.txt with the generated Java runtime.
Check the terms for your models and textures separately.
Register with {package}.client.StudioRenderer.bind(event, ENTITY_TYPE, "model_key", controller).
The callback receives (entity, partialTick, frame). Leaving it empty uses normal animation.
For per-instance appearance selection add this to the host META-INF/neoforge.mods.toml once.

~~~toml
{declaration}~~~

Do not register a replacement renderer for these targets. Unmatched instances keep the original layers.
The verify directory and the verification jar are for compilation only.
""",
    )


def _assets(root, entries, rules, namespace):
    reports = {}
    revisions = {}
    resources = root / "src/main/resources"
    for key, r in entries.items():
        data = r["source"]
        graph = (
            compile_graph(data, r["motion"]) if r.get("motion") is not None else None
        )
        info, _, files = compile_one(
            data, performance=r["performance"], groups=r.get("groups"), graph=graph
        )
        reports[key] = info["performance"]
        revisions[key] = info["revision"]
        for path, body in files.items():
            if "/neoforge/" in path or "/loot_table/" in path:
                continue
            if path.endswith(".json"):
                body = body.replace(
                    encode(data["id"]).strip(), encode(namespace + ":" + key).strip()
                )
            save(resources / path.replace("entitystudio/", namespace + "/", 1), body)
        if graph is not None:
            save(resources / namespace / "motion" / (key + ".json"), encode(graph))
    save(
        resources / namespace / "bundle.json",
        encode({"models": list(entries), "replacements": rules}),
    )
    save(root / "performance.json", json.dumps(reports, indent=2) + "\n")
    return revisions


def _hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _asset_path(path, ns):
    return path == "performance.json" or path.startswith(
        tuple("src/main/resources/" + s + ns + "/" for s in ("", "assets/", "data/"))
    )


def _publish(staged, dest, doc, strategy, update):
    files = doc["files"] = {
        p.relative_to(staged).as_posix(): _hash(p)
        for p in staged.rglob("*")
        if p.is_file()
    }
    manifest = "manifest.json"
    if not dest.exists():
        require(not dest.is_symlink(), "Invalid destination")
        save(staged / manifest, encode(doc))
        publish_atomic(staged, dest, replace=False)
        return
    require(
        update and dest.is_dir() and not dest.is_symlink(),
        "Use --update with a previously exported shared directory",
    )

    def safe(name):
        p = dest / name
        require(
            p.resolve() == p
            and p.is_relative_to(dest)
            and not p.is_symlink()
            and (not p.exists() or p.is_file()),
            "Unsafe output path " + name,
        )
        return p

    prior = read(safe(manifest))
    require(
        all(prior[k] == doc[k] for k in ("format", "package", "namespace")),
        "Incompatible bundle",
    )
    if strategy == "runtime-only":
        doc["entities"] = prior["entities"]
    old = prior["files"]
    for k, v in old.items():
        if strategy != "full" and _asset_path(k, doc["namespace"]) != (
            strategy == "resources-only"
        ):
            files[k] = v
    # Only remove stale model assets from this namespace, never an arbitrary path from a manifest.
    obsolete = set(old) - set(files)
    ns = re.escape(doc["namespace"])
    valid = rf"src/main/resources/(?:{ns}/(?:motion|catalog)/[a-z0-9_]+\.json|assets/{ns}/textures/entity/[a-z0-9_]+\.png|data/{ns}/timelines/[a-z0-9_]+\.json)"
    require(
        all(re.fullmatch(valid, k) for k in obsolete),
        "Unexpected obsolete output, choose a new directory",
    )
    changes = []
    for k in sorted(set(old) | set(files)):
        p = safe(k)
        if p.exists():
            require(k in old and _hash(p) == old[k], "Edited or unowned file " + k)
            if files.get(k) == old[k]:
                continue
        elif k in files:
            require((staged / k).is_file(), "Missing preserved file " + k)
        else:
            continue
        changes.append(k)
    save(staged / manifest, encode(doc))
    backup = staged.parent / "prior"
    written = []
    try:
        for k in [*changes, manifest]:
            target = safe(k)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                (backup / k).parent.mkdir(parents=True, exist_ok=True)
                publish_atomic(target, backup / k)
            written.append(k)
            if (staged / k).exists():
                publish_atomic(staged / k, target)
    except BaseException:
        for name in reversed(written):
            if (backup / name).exists():
                publish_atomic(backup / name, dest / name)
            else:
                (dest / name).unlink(missing_ok=True)
        raise


def export_bundle(
    bundle,
    namespace,
    package,
    out=None,
    *,
    strategy="full",
    update=False,
    build=False,
    offline=True,
):
    validate_ids(namespace, package, "embedded", None)
    require(strategy in ("full", "resources-only", "runtime-only"), "Unknown strategy")
    package += ".entityrig"
    dest = Path(out or home() / "out/runtime" / namespace / "shared").absolute()
    dest = dest.parent.resolve() / dest.name
    require(dest.name not in (".", "..", ""), "Invalid bundle destination")
    if build and strategy != "full":
        require(
            update and (dest / "build.gradle").is_file(), "Build a full bundle first"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".shared-") as tmp:
        root = Path(tmp) / "output"
        entities = {}
        if strategy != "runtime-only":
            entries, rules = resolve_entries(bundle)
            entities = _assets(root, entries, rules, namespace)
        if strategy != "resources-only":
            _code(root, namespace, package)
        doc = {
            "format": FORMAT,
            "package": package,
            "namespace": namespace,
            "entities": entities,
            "renderer": package + ".client.StudioRenderer",
        }
        _publish(root, dest, doc, strategy, update)
    result = {
        "project": str(dest),
        "renderer": doc["renderer"],
        "entities": list(doc["entities"]),
        "manifest": str(dest / "manifest.json"),
        "strategy": strategy,
    }
    if (dest / "performance.json").is_file():
        result["performance"] = str(dest / "performance.json")
    if build:
        from .toolchain import build as assemble

        result["verificationJar"] = str(assemble(dest, offline=offline))
    return result
