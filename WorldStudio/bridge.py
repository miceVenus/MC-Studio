"""Import validated GameBridge samples or request a new grid from a named, running lab."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from studio_common.exchange import ExchangeError, checked_document, digest, expect, signed_seed, verify_inputs
from studio_common.project import StudioError, read, sha

from . import Project


def verify(source, *, dimension=None, seed=None, bounds=None):
    file = Path(source)
    if file.is_dir():
        file = file / "source.json"
    doc = checked_document(file, "web-grid-source/1")
    expect(file, "source", doc.get("source"), "external")
    expect(file, "order", doc.get("order"), "x-fast")
    for k in ("id", "revision", "session", "dimension", "minecraft", "loader", "state", "policy"):
        if not isinstance(doc.get(k), str) or not doc[k]:
            raise ExchangeError(file, k, "已声明的值", doc.get(k))
    expect(file, "seed", doc.get("seed"), signed_seed(doc.get("seed")))
    if seed is not None:
        expect(file, "seed", doc["seed"], signed_seed(seed), "拒绝跨种子合并，请选择匹配样本")
    if dimension is not None:
        expect(file, "dimension", doc["dimension"], dimension, "拒绝跨维度合并，请重新选择工程")
    for k, v in (bounds or {}).items():
        expect(file, k, doc.get(k), v)
    if doc["id"].startswith("gamebridge:sample/"):
        # GameBridge v1 writes Gson's insertion-ordered object before adding revision.
        unsigned = {k: v for k, v in doc.items() if k != "revision"}
        payload = json.dumps(unsigned, ensure_ascii=False, separators=(",", ":"))
        for c in ("\u2028", "\u2029"):
            payload = payload.replace(c, f"\\u{ord(c):04x}")
        accepted = {sha(payload.encode())}
        for c in "<>&='":
            payload = payload.replace(c, f"\\u{ord(c):04x}")
        accepted.add(sha(payload.encode()))
        if doc["revision"] not in accepted:
            raise ExchangeError(
                file,
                "revision",
                sorted(accepted),
                doc["revision"],
                "与 GameBridge 的原始来源摘要不符，请重新采样",
            )
    for k in ("columns", "remaining", "missingColumns", "size", "step"):
        if type(doc.get(k)) is not int or doc[k] < int(k in ("size", "step")):
            raise ExchangeError(file, k, "有效列数或尺寸", doc.get(k))
    expect(
        file,
        "columns + missingColumns + remaining",
        doc["columns"] + doc["missingColumns"] + doc["remaining"],
        doc["size"] ** 2,
    )
    if doc.get("missing") is not None:
        last = total = 0
        for i, row in enumerate(doc["missing"]):
            a, n = row["first"], row["count"]
            if (
                type(a) is not int
                or type(n) is not int
                or a < last
                or n < 1
                or a + n > doc["size"] ** 2 - doc["remaining"]
            ):
                raise ExchangeError(file, f"missing[{i}]", "不重叠且位于已探测范围内", row)
            last = a + n
            total += n
        expect(file, "missingColumns", doc["missingColumns"], total)
    inputs = verify_inputs(file, doc)
    complete = doc["state"] == "complete"
    expect(file, "complete", doc.get("complete"), complete)
    meta = {
        "source": str(file),
        "dimension": doc["dimension"],
        "seed": doc["seed"],
        "state": doc["state"],
        "resolution": doc["step"],
        "complete": complete,
        "missing": doc.get("missing", []),
        "missingColumns": doc.get("missingColumns"),
        "remaining": doc.get("remaining"),
        "revision": doc["revision"],
        "collision": "block-state" if doc.get("blockStates") else "material-only",
        "precision": "unknown" if not complete else "block" if doc["step"] == 1 else "coarse",
    }
    if not complete:
        if inputs or (file.parent / "grid.json").exists():
            raise ExchangeError(file, "dependencies", "缺列时不提交网格", list(inputs))
        return {**meta, "grid": None, "message": "采样不完整，禁止用空气填充。请补采缺失列。"}
    expect(file, "missingColumns", doc.get("missingColumns"), 0)
    expect(file, "remaining", doc.get("remaining"), 0)
    expect(file, "dependencies", sorted(inputs), ["grid.json"])
    path = inputs["grid.json"]
    expect(file, "gridSha256", digest(path), doc.get("gridSha256"))
    if doc["id"].startswith("gamebridge:sample/"):
        expect(file, "dependencies[0].revision", doc["dependencies"][0]["revision"], doc["gridSha256"])
    project = Project(path)
    project.validate()
    grid = project.doc
    for k in ("source", "dimension", "seed", "size", "step", "x0", "z0", "minY", "maxY", "sea", "noiseY"):
        expect(path, k, grid[k], doc.get(k))
    expect(file, "columns", doc["columns"], len(grid["columns"]))
    return {**meta, "grid": str(path), "gridSha256": doc["gridSha256"], "columns": len(grid["columns"])}


def sample(
    bridge,
    output,
    *,
    dimension,
    seed,
    x0,
    z0,
    size,
    step=1,
    noise_y=64,
    batch=64,
    generate=False,
    retries=0,
    progress=None,
    timeout=300,
):
    """Progress receives a snapshot and can return False to cancel. Retries preserve incomplete attempts."""
    seed = signed_seed(seed)
    status = bridge.call("status")
    cap = status.get("capabilities", {}).get("grid", {})
    if not cap.get("installed") or "start" not in cap.get("actions", []):
        raise StudioError("当前 GameBridge 不提供 grid.start，请使用离线 source.json")
    if generate and status.get("profile") != "minimal":
        raise StudioError("仅可显式请求隔离的 minimal 测试实例生成新区块")
    if type(retries) is not int or not 0 <= retries <= 5:
        raise StudioError("重试次数需为 0 至 5")
    request = {"x0": x0, "z0": z0, "size": size, "step": step, "noiseY": noise_y}
    out = Path(output).resolve()
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    history = []
    for attempt in range(1, retries + 2):
        with tempfile.TemporaryDirectory(dir=out.parent) as temp:
            work = Path(temp) / "checked"
            bridge.sample_grid(
                out=work,
                dimension=dimension,
                expectedSeed=seed,
                **request,
                policy="generate" if generate else "loaded",
                batch=batch,
                progress=progress,
                timeout=timeout,
            )
            info = verify(work, dimension=dimension, seed=seed, bounds=request)
            expect(
                work / "source.json", "session", read(work / "source.json")["session"], bridge.meta["session"]
            )
            done = info["complete"] or info["state"] == "cancelled" or attempt > retries
            target = out if done else out.with_name(f"{out.name}.attempt-{attempt}")
            if target.exists():
                raise FileExistsError(target)
            work.rename(target)
        history.append(
            {"folder": str(target), "state": info["state"], "missingColumns": info["missingColumns"]}
        )
        if done:
            return {
                **info,
                "source": str(target / "source.json"),
                "grid": str(target / "grid.json") if info["complete"] else None,
                "attempts": history,
            }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest="action", required=True)
    val = cmd.add_parser("verify")
    val.add_argument("source", type=Path)
    take = cmd.add_parser("sample")
    take.add_argument("--instance", required=True)
    take.add_argument("-o", "--output", required=True, type=Path)
    for p in (val, take):
        p.add_argument("--seed", required=p is take)
        p.add_argument("--dimension", required=p is take)
    for k in ("x0", "z0", "size"):
        take.add_argument("--" + k, type=int, required=True)
    take.add_argument("--noise-y", type=int, default=64)
    take.add_argument("--step", type=int, default=1)
    take.add_argument("--batch", type=int, default=64)
    take.add_argument(
        "--generate",
        action="store_true",
        help="explicit isolated lab generation. Default is loaded chunks only",
    )
    take.add_argument("--retries", type=int, default=0)
    take.add_argument("--cancel-file", type=Path)
    data = vars(cli.parse_args())
    if data.pop("action") == "verify":
        return verify(**data)
    try:
        from gamebridge.client import Bridge
    except ImportError as error:
        raise StudioError("Live sampling requires the optional GameBridge Python client.") from error
    cancel = data.pop("cancel_file")

    def progress(state):
        print(f"{state['processed']}/{state['total']} · {state['state']}", file=sys.stderr)
        return not (cancel and cancel.exists())

    return sample(Bridge(data.pop("instance")), progress=progress, **data)


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, "result": main()}, ensure_ascii=False))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(
            json.dumps(
                {"ok": False, "error": str(exc), "details": getattr(exc, "details", None)}, ensure_ascii=False
            )
        )
        raise SystemExit(2) from exc
