"""Source export for NeoForge 1.21.1. Never patch or overwrite the host project."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from .compiler import compile_one, home, publish_atomic
from .motion import compile_graph
from .schema import encode, require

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
    "record",
    "var",
    "yield",
    "sealed",
    "permits",
}
REGISTER = """@SubscribeEvent(priority=EventPriority.LOWEST)
    @SuppressWarnings("unchecked")
    public static void register(EntityRenderersEvent.RegisterRenderers event) {
        var key=ResourceLocation.parse("@TARGET@");
        var type=BuiltInRegistries.ENTITY_TYPE.getOptional(key).orElseThrow(
            ()->new IllegalStateException("Missing replacement target "+key));
        bind(event,(EntityType<? extends LivingEntity>)type);
    }"""
STUB = """package dev.entitystudio;
final class StudioDebug {
    static void emit(StudioMob m,String name,Object... fields){}
    static void timeline(StudioMob m,Definition.Cue cue,RigPose.Anchor anchor){}
}
"""


def validate_ids(namespace, package, mode, target):
    require(
        re.fullmatch("[a-z][a-z0-9_]{1,63}", namespace)
        and namespace
        not in {"minecraft", "neoforge", "java", "entitystudio", "gamebridge"},
        "Expected a new NeoForge mod ID",
    )
    require(
        all(
            re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]*", part) and part not in RESERVED
            for part in package.split(".")
        )
        and not package.startswith("java."),
        "Invalid Java package",
    )
    require(mode in ("standalone", "replace", "embedded"), "Unknown export mode")
    if mode == "replace":
        require(
            target
            and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", target)
            and target != "minecraft:player",
            "Expected registered non-player LivingEntity ID in --target",
        )
    else:
        require(target is None, "--target requires --mode replace")


def template(name):
    return (Path(__file__).with_name("java") / (name + ".java.in")).read_text("utf8")


def runtime_dir():
    package_root = Path(__file__).resolve().parents[1]
    packaged = package_root / "mcstudio/_assets/EntityStudio/runtime"
    return packaged if packaged.is_dir() else package_root / "runtime"


def render_sources(root, package, namespace, key, mode, target, motion):
    standalone = mode == "standalone"
    base = runtime_dir() / "src/main/java/dev/entitystudio"
    dst = root / "src/main/java" / Path(*package.split("."))
    shared = {
        "Definition",
        "RigPose",
        "Motion",
        "StudioRenderer",
        "StudioModel",
        "Molang",
        "Procedural",
        "PoseRecorder",
        "Frame",
        "RenderMesh",
        "GlowLayer",
    }
    for f in sorted(base.rglob("*.java")):
        if not standalone and f.stem not in shared:
            continue
        text = f.read_text("utf8")
        if f.stem == "EntityStudio":
            text = text.replace('ID="entitystudio"', f'ID="{namespace}"').replace(
                "        bus.addListener(StudioDebug::connect);\n", ""
            )
        elif f.stem == "StudioDebug":
            text = STUB
        elif not standalone and f.stem == "StudioRenderer":
            text = (
                template("StudioRenderer")
                .replace("@REGISTER@", REGISTER if target else "")
                .replace(
                    "@SUBSCRIBER@",
                    '@EventBusSubscriber(modid="@NS@",value=Dist.CLIENT)'
                    if target
                    else "",
                )
            )
            text = (
                text.replace("@DEFAULT@", json.dumps(key))
                .replace("@TARGET@", target or "")
                .replace("@NS@", namespace)
            )
        text = text.replace("dev.entitystudio", package).replace(
            "/entitystudio/", "/" + namespace + "/"
        )
        save(dst / f.relative_to(base), text)


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf8"))


def gradle_project(root, namespace, package, mode, key):
    runtime = runtime_dir()
    # Keep the runtime notice in both a standalone jar and an embedded src/main copy.
    save(
        root / "src/main/resources/META-INF/LICENSE-EntityStudio.txt",
        (runtime.parent / "LICENSE").read_bytes(),
    )
    for wrapper in ("gradlew", "gradlew.bat", "gradle.properties"):
        shutil.copy2(runtime / wrapper, root / wrapper)
    (root / "gradlew").chmod(0o755)
    shutil.copytree(runtime / "gradle/wrapper", root / "gradle/wrapper")
    save(
        root / "settings.gradle",
        (runtime / "settings.gradle")
        .read_text("utf8")
        .replace("'entitystudio'", f"'{namespace}'"),
    )
    build = (runtime / "build.gradle").read_text("utf8").split("def authoring")[0]
    build = build.replace("dev.entitystudio", package).replace(
        "mods { entitystudio {", f"mods {{ create('{namespace}') {{"
    )
    # A separate source root makes the verification host impossible to copy accidentally with src/main.
    prefix = "src/main" if mode == "standalone" else "verify"
    if mode != "standalone":
        build += "sourceSets.main.java.srcDir('verify/java')\nsourceSets.main.resources.srcDir('verify/resources')\n"
        host = (
            "package "
            + package
            + ';\n@net.neoforged.fml.common.Mod("'
            + namespace
            + '")\npublic final class VerificationHost {}\n'
        )
        save(
            root
            / prefix
            / "java"
            / Path(*package.split("."))
            / "VerificationHost.java",
            host,
        )
    save(root / "build.gradle", build)
    toml = (runtime / "src/main/resources/META-INF/neoforge.mods.toml").read_text(
        "utf8"
    )
    toml = toml.replace("entitystudio", namespace).replace(
        "EntityStudio Creatures", namespace + " / " + key
    )
    # An exported project can also contain assets licensed by someone else.
    toml = toml.replace('license="MIT"', 'license="MIT (EntityStudio runtime only)"')
    save(root / prefix / "resources/META-INF/neoforge.mods.toml", toml)


def export_runtime(
    data,
    namespace,
    package,
    mode="embedded",
    out=None,
    *,
    target=None,
    motion=None,
    groups=None,
    performance=False,
    build=False,
    offline=True,
):
    validate_ids(namespace, package, mode, target)
    graph = compile_graph(data, motion) if motion is not None else None
    info, _rig, files = compile_one(
        data, performance=performance, groups=groups, graph=graph
    )
    key = info["texture"]
    mod_id = namespace + ":" + key
    dest = Path(out or home() / "out/runtime" / namespace / key / mode).absolute()
    require(
        not dest.exists() and not dest.is_symlink(),
        "Choose an unused output directory with --out",
    )
    if mode != "standalone":
        package += ".entities." + key + "_rig"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".export-") as temp:
        root = Path(temp) / "project"
        resources = root / "src/main/resources"
        for path, content in files.items():
            if mode != "standalone" and (
                "/neoforge/" in path or "/loot_table/" in path
            ):
                continue
            if path.endswith(".json"):
                content = content.replace(
                    encode(data["id"]).strip(), encode(mod_id).strip()
                )
            save(resources / path.replace("entitystudio/", namespace + "/", 1), content)
        if graph is not None:
            save(resources / namespace / "motion" / (key + ".json"), encode(graph))
        if mode == "standalone":
            save(resources / namespace / "creatures.json", encode([key]))
            for language in ("zh_cn", "en_us"):
                save(
                    resources / "assets" / namespace / ("lang/" + language + ".json"),
                    encode({"entity." + namespace + "." + key: data["name"][language]}),
                )
        render_sources(root, package, namespace, key, mode, target, graph)
        gradle_project(root, namespace, package, mode, key)
        renderer = package + ".client.StudioRenderer"
        directions = {
            "embedded": f"Merge src/main into your NeoForge mod. In a client mod-bus RegisterRenderers event handler call {renderer}.bind(event, YOUR_TYPE.get()).",
            "replace": f"Merge src/main into {namespace}. The client registration targets {target}. Ensure the target exists and is a non-player LivingEntity. The original renderer and its layers are replaced. The server entity stays registered by its owner.",
            "standalone": f"Build this project as its own NeoForge mod. The registered entity is {mod_id}.",
        }
        notes = (
            directions[mode]
            + "\n\nMinecraft 1.21.1 / NeoForge 21.1.268 / JDK 21. Run gradlew build.\n"
            + "Keep META-INF/LICENSE-EntityStudio.txt with the generated Java runtime. "
            "Check the terms for your models and textures separately. "
            "Set your mod's license in neoforge.mods.toml before distributing it.\n"
        )
        if mode != "standalone":
            notes += "Do not copy verify or publish the verification host. The generated host exists only for compilation tests.\n"
            notes += f"On the client, use var motion = {renderer}.motion(entity). Use motion.play(clip, entity.tickCount) and motion.resume(entity.tickCount).\n"
            notes += "With a graph, motion.automatic(false) lets your sync handler call motion.fire(trigger, entity.tickCount). Server AI, damage and networking remain under host control.\n"
        save(root / "README.md", notes)
        save(root / "performance.json", encode(info["performance"]))
        doc = {
            "format": "entitystudio.runtime/1",
            "entity": mod_id,
            "sourceRevision": info["revision"],
            "mode": mode,
            "namespace": namespace,
            "package": package,
            "renderer": renderer,
            "target": target,
            "motion": bool(graph),
            "files": {
                p.relative_to(root).as_posix(): hashlib.sha256(
                    p.read_bytes()
                ).hexdigest()
                for p in sorted(root.rglob("*"))
                if p.is_file()
            },
        }
        save(
            root / "manifest.json", json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        )
        publish_atomic(root, dest, replace=False)
    result = {
        "project": str(dest),
        "manifest": str(dest / "manifest.json"),
        "entity": mod_id,
        "performance": info["performance"],
        "mode": mode,
        "renderer": renderer,
    }
    if build:
        from .toolchain import build as assemble

        result["jar" if mode == "standalone" else "verificationJar"] = str(
            assemble(dest, offline=offline)
        )
    return result
