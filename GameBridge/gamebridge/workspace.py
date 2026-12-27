"""Support 'python GameBridge', 'python EntityStudio' and 'python BattleStudio' from a checkout."""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from importlib import import_module
from pathlib import Path

from .client import root


def local_python():
    return root() / ".local/venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def enable():
    for name in ("GameBridge", "EntityStudio", "BattleStudio"):
        # A session directory can hold input data. Only import sibling code from the checkout.
        folder = Path(__file__).resolve().parents[2] / name
        if (folder / name.lower()).is_dir() and str(folder) not in sys.path:
            sys.path.insert(0, str(folder))


def setup(tools=False):
    folder = local_python().parent.parent
    if not local_python().is_file():
        venv.EnvBuilder(with_pip=True).create(folder)
    dependencies = ["Pillow>=10", "imageio-ffmpeg>=0.5", "playwright>=1.49", "PyYAML>=6.0.2,<7"]
    if tools:
        dependencies += ["ruff"]
    subprocess.run(
        [str(local_python()), "-m", "pip", "install", "--disable-pip-version-check", *dependencies],
        check=True,
        stdout=sys.stderr,
    )
    return {"python": str(local_python()), "dependencies": dependencies}


def launch(module):
    py = local_python()
    if py.is_file() and not os.path.samefile(py, sys.executable) and os.getenv("STUDIO_PYTHON") != "current":
        # Avoid changing the user's environment or relying on the current directory.
        env = {**os.environ, "PYTHONUTF8": "1", "STUDIO_PYTHON": "current"}
        return subprocess.call([str(py), str(Path(sys.argv[0]).resolve()), *sys.argv[1:]], env=env)
    enable()
    try:
        main = import_module(module + ".cli").main
    except ModuleNotFoundError as err:
        if err.name not in ("PIL", "imageio_ffmpeg"):
            raise
        print("Missing dependencies. Run python GameBridge setup", file=sys.stderr)
        return 2
    return main()
