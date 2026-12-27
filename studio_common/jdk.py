"""Locate a Java 21 installation from its release metadata without running Java."""

import os
import re
import shutil
from pathlib import Path

_VERSION_21 = re.compile(r'^JAVA_VERSION="21(?:[.+-][^"\r\n]+)?"[ \t]*$', re.MULTILINE)


def find_jdk21(*, configured=None):
    """An explicit local configuration comes after JDK21_HOME and before JAVA_HOME."""
    javac = shutil.which("javac")
    path_home = Path(javac).resolve().parent.parent if javac else None
    for home in (os.getenv("JDK21_HOME"), configured, os.getenv("JAVA_HOME"), path_home):
        if not home:
            continue
        release = Path(home) / "release"
        if release.is_file() and _VERSION_21.search(release.read_text(encoding="utf-8-sig")):
            return release.parent.resolve()
    return None
