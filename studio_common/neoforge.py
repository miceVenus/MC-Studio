"""Common offline Java 21 project skeleton for generated NeoForge mods."""

import re
from pathlib import Path

NEOFORGE = "21.1.268"
MODDEV = "2.0.151"


def bundled_runtime():
    # The wrapper and its notices have a single licensed source in the distribution.
    base = Path(__file__).resolve().parent.parent
    for root in (base, base / "mcstudio/_assets"):
        runtime = root / "EntityStudio/runtime"
        if (runtime / "gradle/wrapper/gradle-wrapper.jar").is_file():
            return runtime
    raise FileNotFoundError("Install MC Studio to include the bundled Gradle runtime.")


def project_files(ns, package, version, *, runtime=None):
    """Produce a portable wrapper, license notices and deterministic build settings."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", ns) or not re.fullmatch(r"[a-zA-Z_$][a-zA-Z0-9_$.]*", package):
        raise ValueError("Invalid mod ID or Java package")
    if not re.fullmatch(r"[a-zA-Z0-9_.+-]+", version):
        raise ValueError("Invalid mod version")
    base = runtime if runtime is not None else bundled_runtime()
    paths = [
        "gradlew",
        "gradlew.bat",
        "gradle.properties",
        "gradle/wrapper/gradle-wrapper.jar",
        "gradle/wrapper/gradle-wrapper.properties",
        "gradle/wrapper/legal/LICENSE",
        "gradle/wrapper/legal/NOTICE",
    ]
    files = {name: (base / name).read_bytes() for name in paths}
    settings = (base / "settings.gradle").read_text("utf-8")
    settings, count = re.subn(r"(?m)^rootProject\.name\s*=.*$", f"rootProject.name = '{ns}'", settings)
    if count != 1:
        raise ValueError("Expected one Gradle rootProject.name assignment")
    files["settings.gradle"] = settings.encode()
    files["build.gradle"] = f"""plugins {{
    id 'java-library'
    id 'net.neoforged.moddev' version '{MODDEV}'
}}

group = '{package}'
version = '{version}'
java.toolchain.languageVersion = JavaLanguageVersion.of(21)
tasks.withType(JavaCompile).configureEach {{ options.encoding = 'UTF-8' }}
tasks.withType(AbstractArchiveTask).configureEach {{
    preserveFileTimestamps = false
    reproducibleFileOrder = true
}}
repositories {{ mavenCentral() }}
neoForge {{
    version = '{NEOFORGE}'
    mods {{
        create('{ns}') {{ sourceSet sourceSets.main }}
    }}
}}
""".encode()
    return files
