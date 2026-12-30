"""Portable capture/1 paths, image identity and attribution. No game or workspace imports."""

import hashlib
from pathlib import Path

ROLES = ("player", "overlay")


def capture_root(doc, filename, workspace):
    # GameBridge and historical Battle takes are scene-relative. Never try another base on miss.
    base = doc.get("pathBase", "capture")
    if base == "workspace":
        return Path(workspace).resolve()
    if base != "capture":
        raise ValueError("/capture/pathBase must be capture or workspace")
    return Path(filename).resolve().parent


def capture_view(entry):
    return dict(
        camera=entry["camera"],
        player=entry["player"],
        overlay=entry["overlay"],
        sha256={"player": entry["sha256"], "overlay": entry["overlaySha256"]},
    )


def read_pair(base, view, resolve):
    """Use the host's confined path resolver, then check both files and their camera."""
    from PIL import Image

    camera = view.get("camera")
    if not isinstance(camera, dict) or not camera:
        raise ValueError("Expected a shared camera for the player and overlay")
    hashes = view.get("sha256")
    if "sha256" in view and (not isinstance(hashes, dict) or set(hashes) != set(ROLES)):
        raise ValueError("Expected both image digests")
    paths = {}
    dimensions = None
    for k in ROLES:
        path = resolve(base, view[k])
        if path.suffix.lower() != ".png" or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Expected a local PNG up to 32 MiB")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if hashes and digest != hashes[k]:
                raise ValueError(f"Capture {k} digest mismatch")
            stream.seek(0)
            with Image.open(stream) as image:
                if image.format != "PNG" or image.is_animated:
                    raise ValueError("Expected a static PNG")
                if dimensions is not None and image.size != dimensions:
                    raise ValueError("The two views must use the same resolution")
                dimensions = image.size
                for field, n in zip(("width", "height"), dimensions, strict=True):
                    if camera.get(field, n) != n:
                        raise ValueError(f"Image and camera {field} mismatch")
                image.verify()
        paths[k] = (path, digest)
    return paths, dimensions


def status(doc, revision):
    if doc["revision"] != revision:
        return "stale"
    if not doc.get("frames") and not doc.get("trace"):
        return "unobserved"
    return "synthetic" if doc["synthetic"] else "recorded"
