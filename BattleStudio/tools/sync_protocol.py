"""Refresh the two MIT-licensed validators from a local GameBridge checkout."""

import argparse
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TARGET = REPO / "battlestudio/_protocol"


def sync(source, check):
    entries = {
        "plans.py": "gamebridge/plans.py",
        "operations.py": "gamebridge/operations.py",
        "LICENSE": "LICENSE",
    }
    expected = {
        name: (source / path).read_text("utf8") for name, path in entries.items()
    }
    if (
        not expected["LICENSE"].startswith("MIT License")
        or "GameBridge contributors" not in expected["LICENSE"]
    ):
        raise ValueError(
            "Review the upstream license before updating the protocol copy"
        )
    changed = []
    for name, body in expected.items():
        p = TARGET / name
        if not p.is_file() or body != p.read_text("utf8"):
            changed.append(name)
            if not check:
                p.write_bytes(body.encode("utf8"))
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, nargs="?", default=REPO.parent / "GameBridge"
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    diff = sync(args.source, args.check)
    print(", ".join(diff) if diff else "Protocol matches")
    raise SystemExit(bool(diff and args.check))
