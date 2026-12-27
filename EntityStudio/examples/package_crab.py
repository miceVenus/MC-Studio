"""Assemble a portable demo from reviewed local outputs and matching clean-lab reports."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from hashlib import sha256
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio import compiler, workspace
from entitystudio.exchange import inspect_package
from entitystudio.schema import require, revision
from entitystudio.timeline import schedule

PROJECT = Path(__file__).resolve().parents[1]

README = """# 水晶螃蟹 · EntityStudio

解压到一个新目录。用桌面浏览器打开 index.html，点击时间轴上的事件或模型表面。所有预览资源都已内嵌。实际游戏的 40 刻重击见 tidal_crush.mp4。

- game 文件夹内的 JAR 适用 Minecraft Java 1.21.1 和 NeoForge 21.1.268。请装入测试实例的 mods 目录。多人环境的客户端与服务端应使用同一版本。不要把整个 ZIP 放进 mods。
- 召唤指令为 /summon entitystudio:crystal_crab ~ ~ ~ 。普通螃蟹受击后反击，使用 slam。潮汐重击 tidal_crush 的演示来自服务端显式触发，宿主可调用 mob.tryCast("tidal_crush", target, false)。
- handoff/interface.zip 给战斗和特效开发者，解压后先看 README.md。里面包含动作绑定、事件名和挂点数据。效果素材与播放逻辑由接入方实现。
- review 文件夹含六视角、关键帧、运动判定、循环 GIF 与玩家尺寸参照图。保留 PNG、同名 .ids.png 和 .frame.json 可用 EntityStudio 的 pick 命令反查组件。
- source 内含当前实体的编辑源、可复用的右钳及一份追加非战斗动作的示例。示例不会自动启用。
- verification.json 是实机验收摘要，hashes.json 用于核对其余文件的 SHA-256。
- 录像和战斗检查只加载了实体运行时与 GameBridge。独立 VFX 播放状态另列，未安装时写作 unverified。实机挂点探针的模组清单单独记录。不要将不同版本的同一实体模组同时安装。
"""


def audit(paths, signature, runtime_hash):
    rows = []
    recording = None
    for directory in paths:
        info = json.loads((directory / "results.json").read_bytes())
        env = json.loads((directory / "environment.json").read_bytes())
        require(
            env["session"] == info["session"], f"{directory.name}: session mismatch"
        )
        require(
            env["mods"].get("entitystudio-0.1.0.jar") == runtime_hash,
            f"{directory.name} environment.json.mods expected EntityStudio SHA-256 {runtime_hash}, "
            f"got {env['mods'].get('entitystudio-0.1.0.jar')}. Re-run with the packaged JAR.",
        )
        require(
            info["ok"]
            and info["profile"] == env["profile"] == "minimal"
            and info["jars"] == len(env["mods"]) == 2
            and "gamebridge-0.1.0.jar" in env["mods"]
            and env["minecraft"] == "1.21.1"
            and env["loader"].removeprefix("neoforge-") == "21.1.268"
            and len(info["cases"]) == info["expected"],
            f"{directory.name}: expected a complete passing clean lab on 1.21.1, NeoForge 21.1.268",
        )
        for case in info["cases"]:
            folder = (directory / case["folder"]).resolve()
            require(folder.parent == directory.resolve(), "Invalid case folder")
            state = json.loads((folder / "state.json").read_bytes())
            actors = state["final"] if "final" in state else state["recovery"]["server"]
            if case["id"] == "CRAB-14" and "crab" not in actors:
                # Spawn eligibility checks query the registry before any mob exists.
                require(
                    {"day", "night"} <= state["result"].keys(), "Missing spawn checks"
                )
            else:
                require(
                    actors["crab"]["state"]["revision"] == signature, "Stale report"
                )
            require(
                case["ok"]
                and case["checks"]
                and all(test["ok"] for test in case["checks"]),
                "Failed case",
            )
            if case["id"] == "TIDE-01":
                recording = folder
            row = {
                "id": case["id"],
                "name": case["title"],
                "checks": len(case["checks"]),
                "ok": True,
                "run": info["run"],
                "presentation": case.get("presentation", {}).get(
                    "state", "not_applicable"
                ),
            }
            if case["id"] == "CRAB-SAVE":
                row["saveTick"] = state["before"]["server"]["crab"]["state"]["frame"]
            rows.append(row)
    require(
        recording and (recording / "combat.mp4").is_file(),
        "Include the recorded TIDE-01 scenario",
    )
    require(
        len({(v["id"], v.get("saveTick")) for v in rows}) == len(rows),
        "Duplicate cases",
    )
    return rows, recording


def package(reports, pose_report=None):
    data = workspace.source("crystal_crab")
    signature = revision(data)
    root = PROJECT / "out/crystal_crab"
    files = {"README.md": README.encode("utf8")}
    jar = "entitystudio-crystal-crab-1.21.1.jar"
    files["game/" + jar] = (root / jar).read_bytes()
    runtime_hash = sha256(files["game/" + jar]).hexdigest()
    cases, recording = audit(reports, signature, runtime_hash)
    with zipfile.ZipFile(BytesIO(files["game/" + jar])) as z:
        require(
            json.loads(z.read("entitystudio/creatures.json")) == ["crystal_crab"],
            "Expected the single-entity build",
        )
        for key, value in compiler.compile_one(data)[2].items():
            require(z.read(key) == value, "Mismatch in " + key)
    for name in (
        "index.html",
        "handoff/interface.zip",
        "review/tidal_crush.gif",
    ):
        files[name] = (root / name).read_bytes()
    require(signature.encode() in files["index.html"], "Stale preview")
    files["tidal_crush.mp4"] = (recording / "combat.mp4").read_bytes()
    files["tidal_crush.png"] = (recording / "t0024.png").read_bytes()
    files["source/crystal_crab.json"] = workspace.path_for("crystal_crab").read_bytes()
    files["source/add_claw_action.json"] = (
        PROJECT / "examples/add_claw_action.json"
    ).read_bytes()
    files["source/claw_right.part.json"] = (
        root / "parts/claw_right.part.json"
    ).read_bytes()
    require(
        json.loads(files["source/claw_right.part.json"])["revision"] == signature,
        "Stale component",
    )
    inspect_package(
        BytesIO(files["handoff/interface.zip"]),
        expected=signature,
        entity=data["id"],
        require_baked=True,
    )
    with zipfile.ZipFile(BytesIO(files["handoff/interface.zip"])) as handoff:
        require(
            json.loads(handoff.read("timeline.json")) == compiler.contract(data),
            "Stale interface",
        )
    for name in (
        "views",
        "regions",
        "tidal_crush-24-angle",
        "tidal_crush-sheet",
        "tidal_crush-compare",
    ):
        for suffix in (".png", ".ids.png", ".frame.json"):
            key = "review/" + name + suffix
            files[key] = (root / key).read_bytes()
        table = json.loads(files["review/" + name + ".frame.json"])
        require(
            all(v["revision"] == signature for v in table["frames"]),
            "Stale review image " + name,
        )
        for suffix, k in ((".png", "imageHash"), (".ids.png", "idHash")):
            require(
                sha256(files["review/" + name + suffix]).hexdigest() == table[k],
                "Stale image buffer",
            )
    probe = json.loads((pose_report or root / "validation/poses-all.json").read_bytes())
    require(
        isinstance(probe, dict)
        and probe["ok"]
        and probe["mods"].get("entitystudio-0.1.0.jar") == runtime_hash,
        "Use --pose-report with a successful probe from the packaged EntityStudio JAR including its mods.",
    )
    checks = probe["tests"]
    require(
        checks and all(item["ok"] and item["revision"] == signature for item in checks),
        "Stale JVM checks",
    )
    required = [(clip, 1) for clip in data["clips"]]
    if data.get("boss"):
        required.append((data["attack"]["clip"], 2))
    require(
        sorted((item["clip"], item.get("stage", 1), item["frames"]) for item in checks)
        == sorted(
            (clip, stage, schedule(data, clip, stage=stage)["length"] + 1)
            for clip, stage in required
        ),
        "Incomplete JVM pose check. Run verify --all-clips for the current entity.",
    )
    proof = {
        "id": data["id"],
        "revision": signature,
        "game": "1.21.1",
        "neoforge": "21.1.268",
        "profile": "minimal",
        "runtimeSha256": runtime_hash,
        "interfaceSha256": sha256(files["handoff/interface.zip"]).hexdigest(),
        "scope": "combat",
        "presentationUnverified": sum(c["presentation"] == "unverified" for c in cases),
        "probeMods": probe["mods"],
        "probeSession": probe["session"],
        "poseFrames": sum(item["frames"] for item in checks),
        "cases": cases,
        "assertions": sum(v["checks"] for v in cases),
        "poseChecks": checks,
    }
    files["verification.json"] = json.dumps(proof, ensure_ascii=False, indent=2).encode(
        "utf8"
    )
    files["hashes.json"] = json.dumps(
        {name: sha256(blob).hexdigest() for name, blob in files.items()}, indent=2
    ).encode()
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, blob in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED)
    stream.seek(0)
    with zipfile.ZipFile(stream) as z:
        require(z.testzip() is None, "Package checksum failed")
        require(all(z.read(k) == v for k, v in files.items()), "Unexpected member data")
    path = PROJECT / "out/crystal_crab-1.21.1.zip"
    compiler.save_atomic(path, stream.getvalue())
    compiler.save_atomic(
        root / "validation/verification.json", files["verification.json"]
    )
    for name in ("tidal_crush.mp4", "tidal_crush.png"):
        compiler.save_atomic(root / name, files[name])
    return {
        "zip": str(path),
        "files": len(files),
        "checks": proof["assertions"],
        "size": path.stat().st_size,
    }


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("reports", nargs="+", type=Path)
    options.add_argument(
        "--pose-report",
        type=Path,
        help="JVM pose check JSON including the tested mod digests",
    )
    args = options.parse_args()
    print(json.dumps(package(args.reports, args.pose_report)))
