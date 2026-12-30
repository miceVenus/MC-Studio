"""Seal the inputs actually used for a run, including indirect fixtures and packaged timelines."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

from . import spec


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode()


def suite_assets(suite):
    for steps in suite.get("fixtures", {}).values():
        yield from _assets(steps)
    for case in suite["cases"]:
        yield from _assets(case.get("setup", []))
        yield from _assets(case.get("timeline", []))


def _assets(steps):
    for step in steps:
        if isinstance(step, dict) and step["op"] == "paste":
            for key in ("template", "markers"):
                if key in step:
                    yield step[key]


def local_path(folder, name):
    path = PurePosixPath(name)
    spec.require(
        path.parts
        and not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in name
        and ":" not in name,
        f"Expected relative asset path, got {name}",
    )
    dest = (folder / path).resolve()
    spec.require(dest.is_relative_to(folder.resolve()), f"Asset escapes bundle {name}")
    return dest


def environment(client, status):
    return {
        "seed": status.get("seedText", str(status["seed"])),
        "profile": status["profile"],
        "minecraft": status.get("minecraft", client.meta.get("minecraft")),
        "loader": status.get("loader", client.meta.get("loader")),
        "resolution": [client.meta.get("width"), client.meta.get("height")],
        "dimension": status.get("dimension"),
        "mods": client.meta["mods"],
    }


def archive(path, suite, folder, client, status, selection, repeat, record):
    source = folder / "replay"
    source.mkdir()
    deps = {}
    env = environment(client, status)
    catalog = {"timelines": {}, "entities": {}, "effects": {}, "mods": {}}

    def put(name, raw, rid=None, rev=None):
        p = local_path(source, name)
        spec.require(not p.exists(), f"Replay asset conflict {name}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        digest = sha(raw)
        deps[name] = {
            "path": name,
            "sha256": digest,
            "revision": rev or digest,
            "id": rid or ("battlestudio:file/" + digest[:20]),
        }

    path = Path(path).resolve()
    original = path.read_bytes()
    spec.require(
        spec.expand(path) == suite,
        "Scenario changed during validation. Retry with a stable file.",
    )
    put("original.json", original)
    put("suite.json", canonical(suite))
    for name in sorted(set(suite_assets(suite))):
        put(name, spec.local(path.parent, name).read_bytes())
    for index, (name, expected) in enumerate(sorted(client.meta["mods"].items())):
        jar = client.run / "mods" / name
        if not jar.is_file():
            raise ValueError(
                f"Missing installed JAR {name}. Recreate the test instance."
            )
        with jar.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        spec.require(
            actual == expected,
            f"{name} expected {expected}, got {actual}. Restart with matching jars.",
        )
        prefix = f"runtime/{index}/"
        with zipfile.ZipFile(jar) as z:
            members = set(z.namelist())
            if "META-INF/neoforge.mods.toml" in members:
                manifest = tomllib.loads(
                    z.read("META-INF/neoforge.mods.toml").decode("utf8")
                )
                catalog["mods"][name] = [
                    {k: d.get(k) for k in ("modId", "version")}
                    for d in manifest.get("mods", [])
                ]
            for entry in sorted(members):
                if re.fullmatch("data/entitystudio/timelines/[a-z0-9_]+[.]json", entry):
                    payload = z.read(entry)
                    info = json.loads(payload)
                    spec.require(
                        info.get("format") == "entitystudio.timeline/1",
                        f"{entry}.format expected entitystudio.timeline/1",
                    )
                    ident = info["entity"]
                    spec.require(
                        ident not in catalog["timelines"],
                        f"Duplicate timeline for {ident}",
                    )
                    put(prefix + entry, payload, ident, info["revision"])
                    catalog["timelines"][ident] = prefix + entry
                    definition = "entitystudio/catalog/" + entry.split("/")[-1]
                    raw = z.read(definition)
                    definition_data = json.loads(raw)
                    spec.require(
                        definition_data["revision"] == info["revision"]
                        and definition_data["id"] == ident,
                        f"{entry}.revision does not match {definition}. Rebuild the entity jar.",
                    )
                    put(prefix + definition, raw, ident, info["revision"])
                    catalog["entities"][ident] = prefix + definition
                if entry.startswith("assets/") and entry.endswith("/runtime.json"):
                    payload = z.read(entry)
                    try:
                        info = json.loads(payload)
                    except ValueError:
                        continue
                    if (
                        not isinstance(info, dict)
                        or info.get("format") != "web-vfx-bindings/1"
                    ):
                        continue
                    put(prefix + entry, payload, info["id"], info["revision"])
                    ident = info["entity"]
                    spec.require(
                        ident not in catalog["effects"],
                        f"Duplicate VFX binding for {ident}",
                    )
                    catalog["effects"][ident] = prefix + entry
                    for dep in info["dependencies"]:
                        child = str(PurePosixPath(entry).parent / dep["path"])
                        content = z.read(child)
                        spec.require(
                            sha(content) == dep["sha256"],
                            f"{child}.sha256 expected {dep['sha256']}, got {sha(content)}. Rebuild the VFX jar.",
                        )
                        put(prefix + child, content, dep["id"], dep["revision"])
    resources = load_resources(source, catalog)
    for ident, binding in resources["effects"].items():
        if ident in resources["timelines"]:
            spec.require(
                binding["entityRevision"] == resources["timelines"][ident]["revision"],
                f"{ident} VFX binding and timeline revision differ. Supply a matching runtime pair.",
            )
    doc = {
        "format": "battlestudio.replay/1",
        "id": "battlestudio:" + suite["id"].lower(),
        "environment": env,
        "catalog": catalog,
        "selection": selection,
        "repeat": repeat,
        "record": sorted(record or []),
        "dependencies": list(deps.values()),
    }
    doc["revision"] = sha(canonical(doc))
    (source / "manifest.json").write_bytes(canonical(doc))
    return doc, resources


def load_resources(source, catalog):
    return {
        kind: {
            identifier: spec.load(spec.local(source, p))
            for identifier, p in catalog[kind].items()
        }
        for kind in ("timelines", "entities", "effects")
    }


def check(folder, *, client=None, status=None, current=None):
    folder = Path(folder).resolve()
    if (folder / "replay").is_dir():
        folder = folder / "replay"
    doc = spec.load(folder / "manifest.json")
    if doc.get("format") == "battlestudio.barrage/1":
        from .barrage_run import verify

        proof = verify(folder.parent, current=current)
        return dict(
            proof,
            changes=proof["errors"],
            suite=str(folder / "manifest.json"),
            selection=doc["only"],
            repeat=1,
            record=None,
        )
    spec.require(
        doc["format"] == "battlestudio.replay/1",
        "Unsupported replay manifest. Use an exported v1 bundle.",
    )
    changes = []

    def compare(field, expected, actual):
        if expected != actual:
            changes.append(
                {
                    "path": field,
                    "expected": expected,
                    "actual": actual,
                    "repair": "Restore the original dependency or record a new baseline.",
                }
            )

    compare(
        "manifest.json.revision",
        doc["revision"],
        sha(canonical({k: v for k, v in doc.items() if k != "revision"})),
    )
    sealed = {}
    for item in doc["dependencies"]:
        name = item["path"]
        f = local_path(folder, name)
        spec.require(name not in sealed, f"Repeated replay dependency {name}")
        sealed[name] = item["sha256"]
        compare(name, item["sha256"], sha(f.read_bytes()) if f.is_file() else None)
    if current:
        current = Path(current).resolve()
        compare(
            "current/scene",
            sealed["original.json"],
            sha(current.read_bytes()) if current.is_file() else None,
        )
        for name, value in sealed.items():
            if name not in ("suite.json", "original.json") and not name.startswith(
                "runtime/"
            ):
                f = local_path(current.parent, name)
                compare(
                    "current/" + name,
                    value,
                    sha(f.read_bytes()) if f.is_file() else None,
                )
    if client:
        env = environment(client, status or client.call("status"))
        for key, expected in doc["environment"].items():
            if key == "mods":
                for name in sorted(set(env[key]) | set(expected)):
                    f = local_path(client.run / "mods", name)
                    actual = (
                        sha(f.read_bytes())
                        if f.is_file() and name in env[key]
                        else None
                    )
                    compare("mods/" + name, expected.get(name), actual)
            else:
                compare(key, expected, env.get(key))
    if not changes:
        expanded = spec.expand(folder / "suite.json")
        compare(
            "suite.json expanded content",
            expanded,
            spec.expand(folder / "original.json"),
        )
        spec.require(
            all(p in sealed for p in suite_assets(expanded)),
            "Unsealed fixture in replay",
        )
    return {
        "ok": not changes,
        "changes": changes,
        "dependencies": len(sealed),
        "revision": doc["revision"],
        "selection": doc["selection"],
        "repeat": doc["repeat"],
        "record": doc["record"],
        "suite": str(folder / "suite.json"),
        "environmentChecked": client is not None,
    }
