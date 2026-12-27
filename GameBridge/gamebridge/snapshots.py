"""Cold copies of isolated instances. A branch is always a new run, never a hard link."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .client import (
    Bridge,
    BridgeError,
    alive,
    check_name,
    instance,
    pointer,
    publish_atomic,
    read,
    root,
    write,
)

FORMAT = "gamebridge.world/1"


@contextmanager
def locked(name):
    ref = pointer(name)
    ref.parent.mkdir(parents=True, exist_ok=True)
    with ref.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield ref


def location(label):
    return root() / ".local/snapshots" / check_name(label)


def world(meta):
    wid = meta.get("worldId", meta["id"])
    if not re.fullmatch("[a-f0-9]{16}", wid):
        raise BridgeError("Bad world identity")
    return "GB_" + wid


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(base, rel=Path(".")):
    p = base / rel
    if (
        p.is_symlink()
        or getattr(p, "is_junction", lambda: False)()
        or p.resolve() != p.absolute()
    ):
        raise BridgeError(f"Linked path in isolated data: {rel}")
    if p.is_dir():
        for entry in sorted(p.iterdir()):
            yield from files(base, rel / entry.name)
    elif p.is_file():
        yield rel
    else:
        raise BridgeError(f"Unexpected entry {rel}")


def copy_file(src, dest, rel):
    target = dest / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src / rel, target)
    result = digest(target)
    if result != digest(src / rel):
        raise BridgeError(f"File changed during copy: {rel}")
    return result


def verify(label):
    src = location(label)
    info = read(src / "snapshot.json")
    if info.get("format") != FORMAT or info["snapshot"] != label:
        raise BridgeError("Unknown or renamed snapshot")
    folder = src / "data"
    manifest = info["files"]
    actual = {p.as_posix(): digest(folder / p) for p in files(folder)}
    if (
        actual != manifest
        or f"saves/{world(info['instance'])}/level.dat" not in manifest
    ):
        raise BridgeError("Incomplete or modified snapshot")
    return info


def capture(name, label, reopen=True):
    dest = location(label)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise BridgeError(f"Snapshot {label} already exists")
    with locked(name):
        run, meta = instance(name)
        if (
            meta.get("extended")
            or meta != read(run / "instance.json")
            or run.resolve() != run
        ):
            raise BridgeError("Only normal isolated instances support snapshots")
        was_running = alive(meta["pid"])
        checkpoint = None
        if was_running:
            b = Bridge(name, timeout=120)
            b.call("freeze")
            b.call("input", action="clear")
            checkpoint = b.call("checkpoint")
            b.call("save")
            b.stop()
        if alive(meta["pid"]) or meta != read(pointer(name)):
            raise BridgeError("Instance must be closed and unchanged")
        save = Path("saves") / world(meta)
        if not (run / save / "level.dat").is_file():
            raise BridgeError("Missing saved level")
        temp = dest.with_name(".partial-" + uuid.uuid4().hex)
        temp.mkdir()
        manifest = {}
        for entry in (
            save,
            "mods",
            "config",
            "defaultconfigs",
            "options.txt",
            "resourcepacks",
            "kubejs",
            "scripts",
            ".bridge/origins.json",
        ):
            if not (run / entry).exists():
                continue
            for rel in files(run, Path(entry)):
                if rel == save / "session.lock":
                    continue
                manifest[rel.as_posix()] = copy_file(run, temp / "data", rel)
        meta["mods"] = {
            k[5:]: v
            for k, v in manifest.items()
            if k.startswith("mods/") and k.endswith(".jar")
        }
        info = {
            "format": FORMAT,
            "snapshot": label,
            "source": name,
            "created": int(time.time()),
            "instance": meta,
            "files": manifest,
            "checkpoint": checkpoint,
        }
        write(temp / "snapshot.json", info)
        publish_atomic(temp, dest, replace=False)
    result = {
        "snapshot": label,
        "folder": str(dest),
        "files": len(manifest),
        "observed": checkpoint is not None,
    }
    if was_running and reopen:
        from .launcher import create

        result["reopen"] = create(name, reopen=True)
    return result


def fork(label, name, reset=False):
    with locked(name) as ref:
        old = None
        if ref.exists():
            old = read(ref)
            if not reset or old.get("branchOf") != label or alive(old["pid"]):
                raise BridgeError(
                    "Choose a new name or stop and reset an existing branch of this snapshot"
                )
        elif reset:
            raise BridgeError("No branch to reset")
        info = verify(label)
        base = info["instance"]
        from .launcher import GAME, NEO

        if (base["minecraft"], base["loader"]) != (GAME, NEO):
            raise BridgeError("Snapshot runtime mismatch")
        run_id = uuid.uuid4().hex[:16]
        run = root() / ".local/runs" / run_id
        run.mkdir(parents=True)
        src = location(label) / "data"
        for p in files(src):
            if copy_file(src, run, p) != info["files"][p.as_posix()]:
                raise BridgeError("Snapshot changed during restore")
        meta = dict(
            base,
            id=run_id,
            worldId=world(base)[3:],
            pid=0,
            session=uuid.uuid4().hex,
            branchOf=label,
            reopen=True,
        )
        write(run / "instance.json", meta)
        write(ref, meta)
        return {
            "name": name,
            "snapshot": label,
            "run": str(run),
            "previousRun": old["id"] if old else None,
        }


def compare(before, after):
    if before is None:
        return {"state": "unknown", "reason": "snapshot_taken_offline"}
    changed = []

    def diff(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                if path == "player" and key in {
                    "age",
                    "network",
                    "box",
                    "pos",
                    "velocity",
                    "invulnerableTicks",
                }:
                    continue
                diff(a.get(key), b.get(key), f"{path}.{key}" if path else key)
        elif a != b:
            changed.append({"path": path, "before": a, "after": b})

    diff(before, after, "")
    return {"state": "different" if changed else "matched", "differences": changed}


def start(name):
    from .launcher import create

    run, meta = instance(name)
    if not meta.get("branchOf"):
        raise BridgeError("Not a snapshot branch")
    info = verify(meta["branchOf"])
    mods = {p.name: digest(p) for p in (run / "mods").glob("*.jar")}
    if mods != meta["mods"]:
        raise BridgeError("Branch jars differ from snapshot")
    res = create(name, reopen=True)
    current = Bridge(name).call("checkpoint")
    res["baseline"] = compare(info["checkpoint"], current)
    return res


def command(group, argv, name):
    parser = argparse.ArgumentParser(prog="gamebridge " + group)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")

    def add(action):
        p = sub.add_parser(action)
        p.add_argument("label", type=check_name)
        return p

    if group == "snapshot":
        add("create").add_argument("--no-reopen", action="store_true")
        add("verify")
        add("inspect")
    else:
        add("create").add_argument("--from", dest="source", required=True)
        add("reset")
        add("start")
        add("compare")
    args = parser.parse_args(argv)
    if args.action == "list":
        if group == "snapshot":
            return [
                p.parent.name
                for p in location("x").parent.glob("*/snapshot.json")
                if not p.parent.name.startswith(".")
            ]
        return {
            p.stem: m["branchOf"]
            for p in pointer(name).parent.glob("*.json")
            if (m := read(p)).get("branchOf")
        }
    key = args.label
    if group == "snapshot":
        if args.action == "create":
            return capture(name, key, not args.no_reopen)
        info = verify(key)
        if args.action == "inspect":
            return info
        return {"ok": True, "snapshot": key, "files": len(info["files"])}
    if args.action == "create":
        return fork(args.source, key)
    if args.action == "start":
        return start(key)
    label = instance(key)[1]["branchOf"]
    if args.action == "compare":
        return compare(verify(label)["checkpoint"], Bridge(key).call("checkpoint"))
    return fork(label, key, reset=True)
