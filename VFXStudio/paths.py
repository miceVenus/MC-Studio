"""Compile verified web-placement/1 instances and authored vfx-flow/1 into stand-alone streams."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from studio_common.exchange import (
    ExchangeError,
    checked_document,
    document,
    expect,
    local,
    record,
    verify_inputs,
)
from studio_common.project import StudioError, read, revision, save
from WorldStudio.placement import open_placement


def compile_line(placement, effect, gates):
    spec = checked_document(effect, "vfx-flow/1")
    data, result = open_placement(placement)
    matches = [p for p in result["projections"] if p["instanceId"] == spec["instanceId"]]
    if len(matches) != 1:
        raise ExchangeError(effect, "instanceId", "一个已验证的放置实例", spec["instanceId"])
    current = matches[0]
    for k in ["structureId", "structureRevision"]:
        expect(effect, k, spec[k], current[k])
    paths = (data["structure"]["geometry"] or {}).get("paths", [])
    lines = [v for v in paths if v["uid"] == spec["pathUid"]]
    if len(lines) != 1:
        raise ExchangeError(effect, "pathUid", "一个局部路径 UID", spec["pathUid"])
    controls = spec["style"]
    ranges = {"speed": (0.001, 4), "count": (1, 64), "trail": (0.01, 64), "glow": (0, 4)}
    expect(effect, "style.keys", sorted(controls), sorted([*ranges, "base", "tip"]))
    for k, (low, high) in ranges.items():
        v = controls[k]
        if type(v) not in (int, float) or not low <= v <= high or k == "count" and type(v) is not int:
            raise ExchangeError(effect, "style." + k, [low, high], v)
    for k in ("base", "tip"):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", controls[k]):
            raise ExchangeError(effect, "style." + k, "#rrggbb", controls[k])
    if not re.fullmatch(r"[a-z][a-z0-9_.-]*:[a-z0-9_./-]+", spec["id"]):
        raise ExchangeError(effect, "id", "namespace:path", spec["id"])
    if not isinstance(gates, list) or not 1 <= len(gates) <= 8:
        raise ExchangeError(effect, "activation", "1 到 8 个局部标识方块", gates)
    seen = set()
    for i, gate in enumerate(gates):
        at = gate["at"]
        if (
            not isinstance(at, list)
            or len(at) != 3
            or any(type(n) is not int or not 0 <= n < limit for n, limit in zip(at, current["size"]))
            or tuple(at) in seen
        ):
            raise ExchangeError(effect, f"activation[{i}].at", "结构内部不重复的局部整数坐标", at)
        seen.add(tuple(at))
        if not re.fullmatch(r"[a-z][a-z0-9_.-]*:[a-z0-9_./-]+", gate["block"]) or gate["block"].split(":")[
            -1
        ] in {"air", "cave_air", "void_air"}:
            raise ExchangeError(effect, f"activation[{i}].block", "非空气方块 ID", gate["block"])
    return {
        "format": "vfx-line/1",
        "id": spec["id"],
        "dimension": current["dimension"],
        "origin": current["origin"],
        "structureId": current["structureId"],
        "structureRevision": current["structureRevision"],
        "instanceId": current["instanceId"],
        "placementRevision": read(placement)["revision"],
        "path": lines[0],
        "activation": gates,
        "style": controls,
    }


def build(records, output):
    out = Path(output).resolve()
    if out.exists():
        raise FileExistsError(out)
    if not 1 <= len(records) <= 512:
        raise StudioError("Pack needs 1–512 local streams")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "result"
        deps = []
        index = set()
        for i, (placement, effect, gates) in enumerate(records):
            line = compile_line(placement, effect, gates)
            key = (line["dimension"], line["instanceId"], line["path"]["uid"])
            if key in index:
                raise ExchangeError(effect, "instanceId/pathUid", "唯一实例路径", key)
            index.add(key)
            name = f"lines/{i:04d}.json"
            file = folder / name
            save(file, line)
            if file.stat().st_size > 8 * 1024**2:
                raise StudioError("Stream data exceeds 8 MiB")
            deps.append(record(file, line["id"], revision(line), name))
        manifest = document("vfx-streams/1", "vfxstudio_flow:currents", deps)
        save(folder / "streams.json", manifest)
        verify_inputs(folder / "streams.json", manifest)
        folder.rename(out)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "index", type=Path, help="vfx-flow-project/1 with relative placement and effect paths"
    )
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    index = checked_document(args.index, "vfx-flow-project/1")
    root = args.index.parent
    rows = [
        (local(root, v["placement"]), local(root, v["effect"]), v["activation"]) for v in index["streams"]
    ]
    result = build(rows, args.output)
    return {"ok": True, "revision": result["revision"], "lines": len(result["dependencies"])}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        raise SystemExit(2) from e
