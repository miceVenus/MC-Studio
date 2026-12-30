"""A small, synchronous interface to the local muser CLI. No shell or resident service."""

import os
import re
import subprocess
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from studio_common.atomic import publish_atomic
from studio_common.mcp import resolve
from studio_common.project import loads, read, readable, revision

RATE = 48000
CONFIG = Path(__file__).resolve().parents[1] / ".local/muser.path"
SUFFIX = ".muser.json"
SETUP = "Set MCSTUDIO_MUSER to the absolute path of muser or put muser on PATH."


def find_muser():
    """Resolve only operator-configured binaries, never search the opened project."""
    try:
        if value := os.environ.get("MCSTUDIO_MUSER"):
            binary = Path(value)
            if not binary.is_absolute():
                return None
        elif CONFIG.is_file():
            binary = CONFIG.parent / CONFIG.read_text(encoding="utf-8-sig").strip()
        else:
            name = "muser.exe" if os.name == "nt" else "muser"
            for folder in os.get_exec_path():
                candidate = Path(folder) / name
                if candidate.is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK):
                    return candidate.resolve()
            return None
        if binary.is_file() and os.access(binary, os.X_OK):
            return binary.resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    return None


def binary():
    exe = find_muser()
    if exe is None:
        raise RuntimeError("muser is unavailable. " + SETUP)
    return exe


def command(exe, *args, timeout=180):
    try:
        result = subprocess.run(
            [exe, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{Path(exe).name} timed out after {timeout}s") from exc
    if result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-2000:]
        raise RuntimeError(f"{Path(exe).name} exited with {result.returncode}: {detail}")
    return result.stdout.strip()


def muser(*args):
    return command(binary(), *args)


def report(action, path, *args):
    result = loads(muser(action, path, *args, "--json"))
    if not isinstance(result, dict):
        raise ValueError(f"Unexpected {action} response from muser")
    return result


def score_path(root, value):
    if re.fullmatch(r"\w[\w-]*", value):
        value = "MusicStudio/" + value + SUFFIX
    path = resolve(root, value)
    if not path.name.endswith(SUFFIX) or path.name == SUFFIX:
        raise ValueError("Use a project ID or a workspace-relative .muser.json file")
    return path


def unused(path):
    if os.path.lexists(path):
        raise FileExistsError(f"Choose a new output. Already exists: {path.name}")


def _audio(root, project, name):
    if (
        not isinstance(name, str)
        or not name
        or name.startswith("~")
        or ":" in name
        or PureWindowsPath(name).anchor
        or "\0" in name
    ):
        raise ValueError("Audio files must use paths relative to the score")
    path = (project.parent / name).resolve()
    if root not in path.parents or path.suffix.lower() not in {
        ".wav",
        ".flac",
        ".ogg",
        ".oga",
        ".opus",
        ".mp3",
        ".aiff",
        ".aif",
        ".m4a",
    }:
        raise ValueError(f"Expected workspace-local audio: {name}")
    if not path.is_file():
        raise ValueError(f"Missing audio: {name}")
    return path.relative_to(root).as_posix()


def _dependencies(root, project, node):
    """Check nested clips, track parts, sends and bus/master effects before running muser."""
    if isinstance(node, list):
        for item in node:
            yield from _dependencies(root, project, item)
    elif isinstance(node, dict):
        if "instrument" in node:
            instrument = node["instrument"]
            if not isinstance(instrument, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", instrument):
                raise ValueError(
                    "Use built-in instruments or audio tracks. External instruments require native muser."
                )
        if node.get("type") == "plugin" or "path" in node:
            raise ValueError("External plugins and path-based effects require native muser")
        if "file" in node:
            yield _audio(root, project, node["file"])
        for child in node.values():
            yield from _dependencies(root, project, child)


def inspect(root, path, doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("tracks"), list):
        raise ValueError("Expected a muser object with tracks")
    tracks = doc["tracks"]
    if not tracks or any(not isinstance(t, dict) or not t.get("instrument") for t in tracks):
        raise ValueError("Each project needs at least one instrument or audio track")
    files = sorted(set(_dependencies(root, path, doc)))
    return {
        "source": path.relative_to(root).as_posix(),
        "name": doc.get("name", path.name.removesuffix(SUFFIX)),
        "revision": revision(doc),
        "tempo": doc.get("tempo"),
        "tracks": [
            {"name": t.get("name"), "instrument": t["instrument"], "clips": len(t.get("clips", []))}
            for t in tracks
        ],
        "buses": [b["name"] for b in doc.get("buses", [])],
        "assets": files,
    }


def load(root, source):
    path = score_path(root, source)
    doc = read(path)
    return path, doc, inspect(root, path, doc)


def starter(title, tempo):
    # One test tone so a fresh project can be used to check the full audio path.
    return {
        "schema_version": 1,
        "name": title,
        "tempo": tempo,
        "tracks": [
            {
                "name": "Sound check",
                "instrument": "synth.fm",
                "gain_db": -9,
                "clips": [
                    {
                        "start": 0,
                        "length": 4,
                        "notes": [{"start": 0, "length": 1, "pitch": 60, "velocity": 0.55}],
                    }
                ],
            }
        ],
    }


def create(root, output, *, document=None, tempo=90):
    path = score_path(root, output)
    unused(path)
    doc = document if document is not None else starter(path.name.removesuffix(SUFFIX), tempo)
    info = inspect(root, path, doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Validate user-authored JSON beside the destination so relative clips resolve the same way.
    with NamedTemporaryFile(dir=path.parent, suffix=SUFFIX, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_bytes(readable(doc))
        if document is not None:
            muser("validate", tmp)
        publish_atomic(tmp, path, replace=False)
    finally:
        tmp.unlink(missing_ok=True)
    return {**info, "output": info["source"]}
