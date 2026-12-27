"""Keep the original command while checking the complete MC-Studio Git index."""

from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    run_path(str(Path(__file__).resolve().parents[2] / "tools/check_source.py"), run_name="__main__")
