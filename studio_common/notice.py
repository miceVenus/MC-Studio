"""Keep the MIT notice with exported copies of Studio code."""

from importlib.metadata import distribution
from pathlib import Path


def license_text():
    root = Path(__file__).resolve().parents[1]
    if (root / "pyproject.toml").is_file() and (root / "LICENSE").is_file():
        return (root / "LICENSE").read_text(encoding="utf8")
    package = distribution("mc-studio-tools")
    for file in package.files or ():
        if file.as_posix().endswith(".dist-info/licenses/LICENSE"):
            return file.read_text(encoding="utf8")
    raise FileNotFoundError("Missing MC Studio license in this installation")


def licensed_html(html):
    return html + "\n<!--\n" + license_text() + "-->\n"
