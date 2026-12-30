"""Run each existing suite in a separate process to preserve its module paths."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = {
    "BlockStudio": "tests",
    "PropStudio": "tests",
    "EntityStudio": "tests",
    "BattleStudio": "tests",
    "GameBridge": "tests",
    "studio_common": "studio_common/tests",
    "mcstudio": "tests",
}


def main():
    failed = []
    for name, tests in SUITES.items():
        print(f"\n== {name} ==", flush=True)
        cwd = ROOT if name in ("mcstudio", "studio_common") else ROOT / name
        run = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", tests, *sys.argv[1:]],
            cwd=cwd,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        if run.returncode:
            failed.append(name)
    if failed:
        print("Failed suites:", ", ".join(failed), file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
