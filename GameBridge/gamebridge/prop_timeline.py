"""Position-scoped prop events. Offline playback reads recorded snapshots and never reissues actions."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from .client import Bridge, publish_atomic


def replay(data, *, seq=None):
    if not isinstance(data, dict) or data.get("format") != "propstudio.timeline/1":
        raise ValueError("Expected a propstudio.timeline/1 recording")
    rows = data.get("events")
    lost = data.get("dropped")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64 or type(lost) is not int or lost < 0:
        raise ValueError("Expected 1..64 events and a nonnegative dropped count")
    for index, row in enumerate(rows, lost + 1):
        if (
            not isinstance(row, dict)
            or type(row.get("seq")) is not int
            or row["seq"] != index
            or type(row.get("tick")) is not int
            or type(row.get("full")) is not bool
            or not isinstance(row.get("event"), str)
        ):
            raise ValueError(f"Invalid or missing event at sequence {index}")
    if seq is None:
        return data
    if not lost < seq <= lost + len(rows):
        raise ValueError(f"Retained sequence range is {lost + 1}..{lost + len(rows)}")
    return {
        "namespace": data["namespace"],
        "dimension": data["dimension"],
        "worldPos": data["worldPos"],
        "dropped": lost,
        "event": rows[seq - lost - 1],
    }


def capture(client, fields, output=None):
    if output is not None:
        output = Path(output).absolute()
        if output.suffix.lower() != ".json" or output.exists() or output.is_symlink():
            raise ValueError("Choose a new .json timeline file")
        output.parent.mkdir(parents=True, exist_ok=True)
    result = replay(client.call("prop_timeline", **fields))
    if output is None:
        return result
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "events.json"
        staged.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish_atomic(staged, output, replace=False)
    return {
        "file": str(output),
        "events": len(result["events"]),
        "dropped": result["dropped"],
        "active": result["active"],
    }


def command(argv, name, timeout):
    parser = argparse.ArgumentParser(prog="gamebridge prop-timeline")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("start", "read", "stop"):
        live = sub.add_parser(action)
        live.add_argument("--plugin", required=True, help="Instrumented mod namespace")
        if action == "start":
            where = live.add_mutually_exclusive_group(required=True)
            where.add_argument("--pos", nargs=3, type=int, help="Relative arena block")
            where.add_argument("--world-pos", dest="worldPos", nargs=3, type=int, help="Absolute block")
        live.add_argument("-o", "--output", type=Path)
    offline = sub.add_parser("replay", help="Read all events or one retained snapshot offline")
    offline.add_argument("file", type=Path)
    offline.add_argument("--seq", type=int)
    args = parser.parse_args(argv)
    if args.action == "replay":
        if args.file.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Timeline file exceeds 8 MiB")
        return replay(json.loads(args.file.read_bytes()), seq=args.seq)
    fields = {k: v for k, v in vars(args).items() if v is not None and k != "output"}
    return capture(Bridge(name, timeout), fields, args.output)
