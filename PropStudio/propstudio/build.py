"""Standalone build scaffolding. Reuse the bundled, licensed wrapper and Gradle settings."""

import json

from studio_common.neoforge import NEOFORGE, project_files

from .validation import PropError


def gradle(pack, package, *, lab=False):
    ns = pack.ns
    try:
        files = project_files(ns, package, pack.version)
    except FileNotFoundError as exc:
        raise PropError(str(exc)) from exc
    files["src/main/resources/META-INF/neoforge.mods.toml"] = f"""modLoader="javafml"
loaderVersion="[4,)"
license="MIT"

[[mods]]
modId="{ns}"
version="{pack.version}"
displayName={json.dumps(pack.name, ensure_ascii=False)}

[[dependencies.{ns}]]
modId="neoforge"
type="required"
versionRange="[{NEOFORGE},21.2)"
ordering="NONE"
side="BOTH"

[[dependencies.{ns}]]
modId="minecraft"
type="required"
versionRange="[1.21.1]"
ordering="NONE"
side="BOTH"
""".encode()
    if lab:
        files["build.gradle"] += b"tasks.named('jar') { archiveClassifier.set('lab') }\n"
    return files


def instructions(pack, package, mode, *, lab=False):
    action = (
        "Use JDK 21 and run `./gradlew build` (Windows `.\\gradlew.bat build`). Install the jar under "
        "`build/libs` on the client and server. Test new versions on a copy of the world."
        if mode == "standalone"
        else f"""Include the generated `src/main/java` and `src/main/resources` in your NeoForge 21.1.268 source set.
Call `{package}.StudioProps.register(modBus)` exactly once from your `{pack.ns}` mod constructor.
Keep host code outside these generated files. Check for duplicate block IDs, language, tag and resource paths
when combining source sets. Ship META-INF/LICENSE-PropStudio.txt with the generated runtime."""
    )
    if lab:
        action = (
            "GameBridge development build. Use the -lab.jar only in an isolated test instance. "
            "Create a separate export without --lab for distribution."
        )
    return f"""# {pack.ns}

{action}

Use `catalog.json` with BlockStudio. See `report.json` for the generated block IDs and runtime choices.
The manifest protects tracked outputs when using `mcstudio prop export --update`.
Keep the authoring document and PNG sources in a separate directory.
Check asset rights and the distribution license before release.
""".encode()
