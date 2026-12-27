"""Generate a relocatable, client-side NeoForge source set from an authored vfx/1 scene."""

import base64
import re
from pathlib import Path

from studio_common.notice import license_text
from studio_common.project import StudioError, fresh, save, sha

from . import Project

ROOT = Path(__file__).resolve().parent
RESERVED = {
    "abstract",
    "assert",
    "boolean",
    "break",
    "byte",
    "case",
    "catch",
    "char",
    "class",
    "const",
    "continue",
    "default",
    "do",
    "double",
    "else",
    "enum",
    "extends",
    "final",
    "finally",
    "float",
    "for",
    "goto",
    "if",
    "implements",
    "import",
    "instanceof",
    "int",
    "interface",
    "long",
    "native",
    "new",
    "package",
    "private",
    "protected",
    "public",
    "return",
    "short",
    "static",
    "strictfp",
    "super",
    "switch",
    "synchronized",
    "this",
    "throw",
    "throws",
    "transient",
    "try",
    "void",
    "volatile",
    "while",
    "true",
    "false",
    "null",
    "_",
}


def sources(package, entitystudio):
    if (
        not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,11}", package)
        or len(package) > 100
        or any(
            k in RESERVED or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", k) for k in package.split(".")
        )
    ):
        raise StudioError("Choose a valid dotted lowercase Java package")
    for path in sorted((ROOT / "embed").glob("*.java")):
        if path.name == "EntitySockets.java" and not entitystudio:
            continue
        yield path.name, path.read_text("utf8").replace("package studio.embed;", f"package {package};")


def build(
    source,
    out,
    package="studio.embedded.vfx",
    sync_track=None,
    event_ticks=None,
    entitystudio=False,
    substeps=2,
):
    template = list(sources(package, entitystudio))
    scene = Project(source)
    scene.validate()
    duration = scene.doc["duration"]
    cue = duration
    if sync_track is not None:
        t = next((t for t in scene.doc["tracks"] if t["id"] == sync_track and t.get("enabled", True)), None)
        if not t or not 0 < t["start"] <= duration or int(t["start"]) != t["start"]:
            raise StudioError(
                "Expected an enabled sync track starting at a positive whole tick", "sync_track"
            )
        cue = int(t["start"])
    actual = event_ticks if event_ticks is not None else cue
    baked = scene.request("bake", substeps=substeps)
    ns, path = baked["id"].split(":")
    if any(
        not re.fullmatch(r"[a-z0-9_.-]+", k)
        or k.endswith(".")
        or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", k.split(".")[0])
        for k in [ns, *path.split("/")]
    ):
        raise StudioError("Invalid VFX resource path")
    resource = f"assets/{ns}/vfx/{path}.vfxclip"
    files = {"src/main/resources/" + resource: base64.b64decode(baked["data"], validate=True)}
    files["LICENSE"] = license_text().encode("utf8")
    for name, text in template:
        text = (
            text.replace("__CUE__", str(cue))
            .replace("__TICKS__", str(actual))
            .replace("__ASSET__", "/" + resource)
        )
        files["src/main/java/" + package.replace(".", "/") + "/" + name] = text.encode("utf8")
    timing = {
        "track": sync_track,
        "sourceCue": cue,
        "eventCue": actual,
        "sourceDuration": duration,
        "end": duration * actual / cue,
        "markers": [{**m, "eventTick": m["tick"] * actual / cue} for m in baked["markers"]],
    }
    report = {
        "format": "vfx-java-player/1",
        "id": baked["id"],
        "package": package,
        "revision": scene.revision,
        "target": "Java 21 / NeoForge 21.1.268 / Minecraft 1.21.1",
        "entitystudio": entitystudio,
        "timing": timing,
        "substeps": substeps,
        "files": {k: sha(v) for k, v in files.items()},
    }
    out.mkdir(exist_ok=False, parents=True)
    for name, data in files.items():
        fresh(out / name, data)
    save(out / "player.json", report)
    fresh(
        out / "README.md",
        (ROOT / "embed/USAGE.md")
        .read_text("utf8")
        .replace("__PACKAGE__", package)
        .replace("__ASSET__", baked["id"])
        .replace("__TRACK__", sync_track or "end")
        .replace("__CUE__", str(cue))
        .replace("__TICKS__", str(actual))
        .replace("__ADAPTER__", "已包含" if entitystudio else "本次未包含")
        .encode("utf8"),
    )
    return {
        "directory": str(out),
        "manifest": str(out / "player.json"),
        "revision": scene.revision,
        "timing": timing,
        "entitystudio": entitystudio,
    }
