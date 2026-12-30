"""Bake one scene or a named set of vfx/1 scenes into a shared NeoForge player."""

import re
from collections.abc import Mapping
from pathlib import Path

from studio_common import java_names
from studio_common.exchange import local
from studio_common.notice import license_text
from studio_common.options import check_options
from studio_common.project import StudioError, fresh, read, revision, save, sha, staged_directory

from . import Project
from .beam import FORMAT as BEAM_FORMAT
from .beam import Beam

ROOT = Path(__file__).resolve().parent
RESERVED = java_names.RESERVED
_PACKAGE_ID = re.compile(r"[a-z][a-z0-9_]*")
_DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[1-9]")
_KEY = re.compile(r"[a-z0-9_][a-z0-9_.-]{0,63}")
_PACKAGE = "studio.embedded.vfx"
_MAX_CLIPS = 256
_TIMING = {"sync_track", "event_ticks", "substeps"}


def sources(package, entitystudio):
    if (
        not java_names.valid_package(package, identifier=_PACKAGE_ID, reserved=RESERVED)
        or len(package) > 100
        or not 1 <= package.count(".") <= 11
        or any(_DEVICE.fullmatch(part) for part in package.split("."))
    ):
        raise StudioError("Choose a valid dotted lowercase Java package")
    for path in sorted((ROOT / "embed").glob("*.java")):
        if path.name == "EntitySockets.java" and not entitystudio:
            continue
        yield path.name, path.read_text("utf8").replace("package studio.embed;", f"package {package};")


def _inputs(source):
    """Only a manifest file can name other files. A plain catalog contains inline scenes."""
    if isinstance(source, Project):
        return [{"key": "default", "source": source}], None
    path = Path(source).resolve() if isinstance(source, (str, Path)) else None
    doc = read(path) if path else source
    if not isinstance(doc, dict):
        raise StudioError("Expected a vfx/1 scene or a clip catalog", "source")
    if doc.get("format") in ("vfx/1", BEAM_FORMAT):
        return [{"key": "default", "source": doc}], None
    if doc.get("format") == "mcstudio.schedule/1":
        from .beam_combat import compiled_sources

        return compiled_sources(doc), None
    if doc.get("format") == "vfx-player-pack/1":
        if doc.keys() - {"format", "clips", "default"} or not isinstance(doc.get("clips"), list):
            raise StudioError("Expected a clips array and optional default key", "clips")
        rows = doc["clips"]
        if not 1 <= len(rows) <= _MAX_CLIPS:
            raise StudioError(f"Expected 1–{_MAX_CLIPS} clips", "clips")
        entries = []
        for i, row in enumerate(rows):
            field = f"clips[{i}]"
            if (
                not isinstance(row, dict)
                or "key" not in row
                or "source" not in row
                or (row.keys() - {"key", "source"} - _TIMING)
            ):
                raise StudioError("Expected key, source and optional timing overrides", field)
            src = row["source"]
            if isinstance(src, str) and path:
                src = local(path.parent, src)
                if src.suffix.lower() != ".json":
                    raise StudioError("Expected a relative JSON scene path", field + ".source")
            elif not isinstance(src, dict):
                raise StudioError("Use an inline scene or a path relative to the manifest", field + ".source")
            entries.append({**row, "source": src})
        return entries, doc.get("default")
    if all(
        isinstance(scene, dict) and scene.get("format") in ("vfx/1", BEAM_FORMAT) for scene in doc.values()
    ):
        return [{"key": key, "source": scene} for key, scene in doc.items()], None
    raise StudioError("Expected vfx/1, vfx-beam/1, a key-to-scene catalog or vfx-player-pack/1", "format")


def build(
    source,
    out,
    package=_PACKAGE,
    sync_track=None,
    event_ticks=None,
    entitystudio=False,
    substeps=2,
):
    """The CLI and MCP accept a single scene, an inline catalog or a manifest."""
    rows, default = _inputs(source)
    options = {"substeps": substeps}
    if sync_track is not None:
        options["sync_track"] = sync_track
    if event_ticks is not None:
        options["event_ticks"] = event_ticks
    return _export(rows, out, package, default, entitystudio, options)


def build_many(scenes, out, package=_PACKAGE, *, default=None, entitystudio=False, substeps=2):
    """Export a mapping or iterable of (key, path/scene/Project) pairs in one pass."""
    pairs = scenes.items() if isinstance(scenes, Mapping) else scenes
    rows = []
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise StudioError("Expected (key, scene) pairs", "clips")
        rows.append({"key": pair[0], "source": pair[1]})
        if len(rows) > _MAX_CLIPS:
            raise StudioError(f"Expected at most {_MAX_CLIPS} clips", "clips")
    return _export(rows, out, package, default, entitystudio, {"substeps": substeps})


def _bake(row, root, options, assets):
    check_options("vfx", "player", options)
    source = row["source"]
    scene = source if isinstance(source, Project) else Project(source)
    beam = None
    if scene.doc.get("format") == BEAM_FORMAT:
        beam = Beam(scene.doc)
        scene = Project(beam.markers())
    scene.validate()
    identifier = scene.doc["id"]
    ns, path = identifier.split(":")
    if any(
        not re.fullmatch(r"[a-z0-9_.-]+", part) or part.endswith(".") or _DEVICE.fullmatch(part.split(".")[0])
        for part in [ns, *path.split("/")]
    ):
        raise StudioError("Invalid VFX resource path", "id")
    asset = f"/assets/{ns}/vfx/{path}.vfxclip"
    if asset in assets:
        raise StudioError(f"Duplicate resource {identifier} also used by {assets[asset]}", "id")
    if any(asset.startswith(p + "/") or p.startswith(asset + "/") for p in assets):
        raise StudioError(f"Resource path conflicts with another clip: {identifier}", "id")
    assets[asset] = row["key"]
    extra = {}
    if beam:
        resource = asset.removesuffix(".vfxclip") + ".vfxbeam"
        if any(resource.startswith(p + "/") or p.startswith(resource + "/") for p in assets):
            raise StudioError(f"Resource path conflicts with another clip: {identifier}", "id")
        assets[resource] = row["key"]
        binary = beam.encode()
        fresh(root / ("src/main/resources" + resource), binary)
        extra["beam"] = dict(
            asset=resource,
            sha256=sha(binary),
            bytes=len(binary),
            component=beam.doc["component"],
            sockets=beam.inputs,
            events=beam.events,
        )
    duration = int(scene.doc["duration"])
    sync = options.get("sync_track")
    cue = duration
    if sync is not None:
        t = next((t for t in scene.doc["tracks"] if t["id"] == sync and t.get("enabled", True)), None)
        if not t or not 0 < t["start"] <= duration or int(t["start"]) != t["start"]:
            raise StudioError(
                "Expected an enabled sync track starting at a positive whole tick", "sync_track"
            )
        cue = int(t["start"])
    actual = options.get("event_ticks", cue)
    # A completed clip goes straight to the staging directory. Do not hold the whole pack in memory.
    baked = scene.bake(root / ("src/main/resources" + asset), substeps=options["substeps"])
    return {
        "key": row["key"],
        "id": identifier,
        "asset": asset,
        "revision": beam.revision if beam else scene.revision,
        **extra,
        "sha256": baked["sha256"],
        "substeps": baked["substeps"],
        "frames": baked["frames"],
        "bytes": baked["bytes"],
        "rawBytes": baked["rawBytes"],
        "timing": {
            "track": sync,
            "sourceCue": cue,
            "eventCue": actual,
            "sourceDuration": duration,
            "end": duration * actual / cue,
            "markers": [{**m, "eventTick": m["tick"] * actual / cue} for m in baked["markers"]],
        },
    }


def _entry(clip):
    timing = clip["timing"]
    return (
        f'new Entry("{clip["key"]}", "{clip["id"]}", {timing["sourceDuration"]}, '
        f"{timing['sourceCue']}, {timing['eventCue']}, {clip['substeps']})"
    )


def _export(rows, out, package, default, entitystudio, options):
    out = Path(out)
    if not 1 <= len(rows) <= _MAX_CLIPS:
        raise StudioError(f"Expected 1–{_MAX_CLIPS} clips", "clips")
    keys = set()
    for i, row in enumerate(rows):
        key = row["key"]
        if not isinstance(key, str) or not _KEY.fullmatch(key) or key in keys:
            raise StudioError("Expected a unique lowercase clip key (1–64 characters)", f"clips[{i}].key")
        keys.add(key)
    if default is None:
        default = rows[0]["key"]
    if not isinstance(default, str) or default not in keys:
        raise StudioError("Default must be an exported clip key", "default")
    check_options("vfx", "player", {"entitystudio": entitystudio, "package": package, **options})
    template = list(sources(package, entitystudio))
    assets = {}
    clips = []
    with staged_directory(out) as root:
        for i, row in enumerate(rows):
            settings = {**options, **{k: row[k] for k in _TIMING if k in row}}
            try:
                clips.append(_bake(row, root, settings, assets))
            except ValueError as exc:
                if len(rows) == 1:
                    raise
                field = getattr(exc, "field", None) or "source"
                raise StudioError(f"Clip {row['key']}: {exc}", f"clips[{i}].{field}") from exc

        first = next(c for c in clips if c["key"] == default)
        timing = first["timing"]
        files = {"src/main/resources" + c["asset"]: c["sha256"] for c in clips}
        beams = [c for c in clips if "beam" in c]
        files.update({"src/main/resources" + c["beam"]["asset"]: c["beam"]["sha256"] for c in beams})

        def write(name, text):
            data = text.encode("utf8")
            fresh(root / name, data)
            files[name] = sha(data)

        notice = license_text()
        write("LICENSE", notice)
        write("src/main/resources/META-INF/LICENSE-VFXStudio.txt", notice)
        entries = ",\n            ".join(map(_entry, clips))
        for name, text in template:
            text = (
                text.replace("__CUE__", str(timing["sourceCue"]))
                .replace("__TICKS__", str(timing["eventCue"]))
                .replace("__ASSET__", first["asset"])
                .replace("__DEFAULT__", default)
                .replace("__ENTRIES__", entries)
                .replace("__BEAMS__", ", ".join(f'"{c["id"]}"' for c in beams))
            )
            write("src/main/java/" + package.replace(".", "/") + "/" + name, text)

        # Preserve the single-source revision and top-level fields for existing clients.
        rev = first["revision"] if len(clips) == 1 else revision({"default": default, "clips": clips})
        report = {
            "format": "vfx-java-player/1",
            "id": first["id"],
            "package": package,
            "revision": rev,
            "target": "Java 21 / NeoForge 21.1.268 / Minecraft 1.21.1",
            "entitystudio": entitystudio,
            "timing": timing,
            "substeps": first["substeps"],
            "default": default,
            "clips": clips,
            "files": files,
        }
        save(root / "player.json", report)
        usage = (
            (ROOT / "embed/USAGE.md")
            .read_text("utf8")
            .replace("__PACKAGE__", package)
            .replace("__ASSET__", first["id"])
            .replace("__DEFAULT__", default)
            .replace("__TRACK__", timing["track"] or "end")
            .replace("__CUE__", str(timing["sourceCue"]))
            .replace("__TICKS__", str(timing["eventCue"]))
            .replace("__ADAPTER__", "已包含" if entitystudio else "本次未包含")
            .replace(
                "__CLIPS__",
                "\n".join(
                    f"| `{c['key']}` | `{c['id']}` | {c['timing']['sourceDuration']} | "
                    f"{c['timing']['sourceCue']} → {c['timing']['eventCue']} | {c['substeps']} |"
                    for c in clips
                ),
            )
        )
        fresh(root / "README.md", usage.encode("utf8"))
    return {
        "directory": str(out),
        "manifest": str(out / "player.json"),
        "revision": rev,
        "timing": timing,
        "entitystudio": entitystudio,
        "default": default,
        "clips": [c["key"] for c in clips],
    }
