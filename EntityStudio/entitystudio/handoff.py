"""Portable handoff for effect and combat teams. Contains no effect implementation or game assets."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

from .compiler import contract, home, save_atomic
from .geometry import sample
from .schema import encode, validate


def export(data, out=None, *, bake=True):
    info = validate(data)
    key = data["id"].split(":")[1]
    folder = Path(out or home() / "out" / key / "handoff").resolve()
    manifest = contract(data)
    files = {}
    rig = {
        "format": "entitystudio.rig/1",
        "revision": info["revision"],
        "entity": data["id"],
        "interpolation": "smoothstep",
        "bones": [
            {k: b[k] for k in ("name", "parent", "pivot", "rotate")}
            for b in data["bones"]
        ],
        "clips": data["clips"],
    }
    files["rig.json"] = encode(rig)
    events = []
    examples = []
    poses = 0
    contacts = []
    for name, clip in manifest["clips"].items():
        for event in clip["events"]:
            if event["track"] != "combat":
                events.append({"clip": name, **event})
    jobs = [*manifest["clips"].values()]
    if "stage2" in manifest:
        jobs.append(manifest["stage2"])
    for item in jobs:
        rows = []
        if item["hit"] is not None:
            cue = next(
                e
                for e in item["events"]
                if e["track"] == "combat" and e["action"] == "damage"
            )
            warning = next(
                e
                for e in item["events"]
                if e["track"] == "combat" and e["action"] == "warning"
            )
            impact = sample(
                data, item["clip"], item["hit"], stage=item["stage"], _clock=item
            )
            region = impact["volumes"][cue["volume"]] if "volume" in cue else None
            contacts.append(
                {
                    "clip": item["clip"],
                    "stage": item["stage"],
                    "cueId": cue["id"],
                    "warningTick": warning["tick"],
                    "tick": item["hit"],
                    "sourceTick": item["poseHit"],
                    "volume": cue.get("volume"),
                    "region": region,
                    "policy": "volume"
                    if region
                    else "locked_horizontal_circle_with_vertical_limit",
                    "aim": impact["sockets"]["$aim"]["pos"],
                    "radius": (
                        data["boss"]["rage"] if item["stage"] == 2 else data["attack"]
                    )["radius"]
                    if not region
                    else region.get("radius"),
                    "vertical": data["attack"]["vertical"] if not region else None,
                }
            )
        times = (
            range(item["length"] + 1)
            if bake
            else sorted({e["tick"] for e in item["events"]})
        )
        for t in times:
            p = sample(
                data, item["clip"], t, stage=item["stage"], volumes=False, _clock=item
            )
            for cue in p["events"]:
                socket = cue.get("socket", "$root")
                examples.append(
                    {
                        "clip": p["clip"],
                        "tick": t,
                        "stage": p["stage"],
                        "id": cue["id"],
                        "action": cue["action"],
                        "track": cue["track"],
                        "socket": socket,
                        "anchor": p["sockets"][socket],
                    }
                )
            if bake:
                rows.append(
                    encode(
                        {"tick": t, "poseTick": p["poseTick"], "sockets": p["sockets"]}
                    )
                )
        if bake:
            poses += len(rows)
            files[f"poses/{item['clip']}.{item['stage']}.jsonl"] = b"".join(rows)
    files["examples.json"] = encode(
        {
            "format": "entitystudio.cues/1",
            "entity": data["id"],
            "revision": info["revision"],
            "events": examples,
        }
    )
    files["signals.json"] = encode(
        {
            "format": "entitystudio.signals/1",
            "entity": data["id"],
            "revision": info["revision"],
            "signals": events,
        }
    )
    files["timeline.json"] = (
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    ).encode()
    files["contacts.json"] = encode(
        {
            "format": "entitystudio.contacts/1",
            "id": data["id"],
            "revision": info["revision"],
            "dependencies": [
                {
                    "id": data["id"],
                    "revision": info["revision"],
                    "path": path,
                    "sha256": hashlib.sha256(files[path]).hexdigest(),
                }
                for path in ("timeline.json", "rig.json")
            ],
            "space": "entity",
            "units": "block",
            "aimMode": "sample_max_reach",
            "baked": bake,
            "contacts": contacts,
        }
    )
    guide = Path(__file__).with_name("handoff.md")
    hint = (
        "已烘焙全部逐刻姿态，包含动作起止。"
        if bake
        else "本包未烘焙。请从 rig.json 求值，或执行下方命令重新导出带姿态的包。"
    )
    rows = [
        f"| {i['clip']} | {i['stage']} | {i['length']} | {i['hit'] if i['hit'] is not None else '—'} |"
        for i in jobs
    ]
    header = "\n".join(
        [
            "# " + data["id"],
            "",
            "修订号 `" + info["revision"] + "`",
            "",
            hint,
            "",
            "在 game 目录执行 `python EntityStudio handoff "
            + key
            + "` 即可导出带逐刻姿态的包。",
            "",
            "| 动作 | 阶段 | 结束刻 | 命中刻 |",
            "| --- | ---: | ---: | ---: |",
            *rows,
            "",
            "表中仅列本修订支持的组合。下文的水晶螃蟹数值仅为读表示例。",
            "",
            "",
        ]
    )
    files["README.md"] = (header + guide.read_text(encoding="utf-8")).encode()
    files["hashes.json"] = encode(
        {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    )
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as arc:
        for name, body in sorted(files.items()):
            arc.writestr(
                zipfile.ZipInfo(name), body, compress_type=zipfile.ZIP_DEFLATED
            )
    dest = folder / "interface.zip"
    blob = stream.getvalue()
    from .exchange import inspect_package

    report = inspect_package(
        io.BytesIO(blob), expected=info["revision"], require_baked=bake
    )
    for name, body in files.items():
        save_atomic(folder / name, body)
    save_atomic(dest, blob)
    return {
        "entity": info["id"],
        "revision": info["revision"],
        "zip": str(dest),
        "timeline": str(folder / "timeline.json"),
        "poses": poses,
        "signals": len(events),
        "baked": bake,
        "hint": hint,
        "sha256": hashlib.sha256(blob).hexdigest(),
        "stages": report["stages"],
        "contacts": len(contacts),
    }
