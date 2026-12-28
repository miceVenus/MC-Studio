"""Exercise real server ticks in a fresh, disposable minimal GameBridge instance."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gamebridge.cli import run
from gamebridge.client import Bridge, BridgeError, alive, read, root, write
from gamebridge.launcher import create
from gamebridge.mcp import Server


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def check_client_clock(b, expected_rate):
    deadline = time.monotonic() + 5
    while True:
        clock = b.call("observe", limit=1)["clientClock"]
        if clock["frozen"] and clock["pendingSteps"] == 0 and not clock["running"]:
            check(clock["simulationRate"] == expected_rate, clock)
            return clock
        check(time.monotonic() < deadline, clock)
        time.sleep(0.05)


def exercise(b, out):
    status = b.call("status")
    check(status["profile"] == "minimal" and status["preset"] == "benchmark", status)
    out.mkdir(parents=True, exist_ok=False)
    report = {
        "ok": False,
        "environment": {
            k: status[k] for k in ("minecraft", "loader", "seed", "profile", "preset", "worldSettings")
        },
        "checks": {},
        "medianSeconds": {},
    }
    file = out / "results.json"

    def record(label, r, reason="completed", expected=None):
        # Cross-check against the next server command, after the world has frozen.
        state = b.speed_status()
        now = b.call("status")
        delta = now["gameTime"] - r["startGameTime"]
        report["checks"][label] = {"observedDelta": delta, **r}
        write(file, report)
        check(r["reason"] == reason, r)
        check(r["ok"] == (reason in ("completed", "event", "condition")), r)
        check(r["restored"] and now["frozen"] and r["frozen"], r)
        check(now["simulationRate"] == r["restoredTPS"] == r["originalTPS"] == status["simulationRate"], r)
        check(state["state"] == "idle" and not state["sprinting"], state)
        check(delta == r["executedTicks"] == r["gameTime"] - r["startGameTime"], r)
        check(r == read(b.io / r["report"]), r)
        report["checks"][label]["clientClock"] = check_client_clock(b, r["originalTPS"])
        if expected is not None:
            check(delta == expected, r)
        if reason == "completed":
            check(delta == r["requestedTicks"], r)
        return r

    b.call("reset", style="flat")
    check(b.step(2)["ticks"] == 2 and b.step(3, continuous=True)["ticks"] == 3, "Legacy step")
    record("one", run(["--name", b.name, "step", "1", "speed=max"]))
    record("normal", b.step(20, mode="normal"))
    record("slow", b.step(6, mode="slow", tps=5))
    record("rate", b.step(100, mode="rate", tps=100))
    record("multiplier", b.step(100, speed=10, until={"field": "elapsedTicks", "value": 37}), "condition", 37)
    record(
        "already",
        b.step(
            100,
            speed="max",
            until={
                "field": "block",
                "pos": [2, 207, 3],
                "value": "minecraft:smooth_stone",
            },
        ),
        "condition",
        0,
    )
    record("missing", b.step(33, speed="max", until=["boss.spawn"]), "tick_limit", 33)
    record("deadline", b.step(6500, speed=2, timeout=0.25), "timeout")
    check(b.speed_status(report["checks"]["one"]["jobId"])["executedTicks"] == 1, "Archived receipt")

    tools = Server(b.name)
    job = tools.invoke("lab_step", {"ticks": 2_400_000, "speed": "max", "background": True})
    time.sleep(0.25)
    progress = tools.invoke("lab_speed", {"action": "status", "jobId": job["jobId"]})
    check(progress["state"] == "running" and progress["executedTicks"] > 0, progress)
    check(b.call("status")["activeStep"]["jobId"] == job["jobId"], progress)
    try:
        b.cancel_step("0" * 32)
    except BridgeError as exc:
        check("Different step" in str(exc), exc)
    else:
        raise AssertionError("Cancelled the wrong job")
    stopped = tools.invoke("lab_speed", {"action": "cancel", "jobId": job["jobId"]})
    cancelled = record("cancel", stopped["result"], "cancelled")
    check(progress["executedTicks"] <= cancelled["executedTicks"] < job["requestedTicks"], cancelled)
    check(b.speed_status(job["jobId"]) == cancelled, cancelled)

    # Deliberately place an earlier death in the same trace.
    b.call("spawn", id="other", type="minecraft:cow", pos=[-3, 10, 3])
    b.call("modify", id="other", hp=1)
    falling = b.call("spawn", id="falling", type="minecraft:cow", pos=[3, 15, 3])
    event = {
        "event": "entity.death",
        "actor": "falling",
        "uuid": falling["uuid"],
        "dimension": "minecraft:overworld",
        "type": "minecraft:cow",
        "data": {"source": ""},
    }
    found = record("death", b.step(200, speed="max", until=["boss.spawn", event]), "event")
    check(
        found["match"]["gameTime"] == found["gameTime"] and found["match"]["uuid"] == falling["uuid"], found
    )
    rows = [json.loads(line) for line in (b.io / found["trace"]).read_text("utf8").splitlines()]
    deaths = [row for row in rows if row["event"] == "death"]
    check([d["actor"] for d in deaths] == ["other", "falling"], deaths)
    report["deaths"] = deaths
    # Query an impossible value until the watched actor unloads mid-step.
    failure = record(
        "exception",
        b.step(
            100,
            speed=10,
            until={
                "field": "health",
                "actor": "falling",
                "value": -1,
            },
        ),
        "error",
    )
    check("Unknown actor" in failure["error"], failure)
    check(b.step(1)["ticks"] == 1, "World must remain usable after errors")

    b.call("reset", style="flat")
    b.call("spawn", id="clock", type="minecraft:cow", pos=[3, 0, 3], ai=False)
    record("warmup", b.step(500, speed="max"))
    for ticks in (6500, 24000):
        times = []
        for i in range(3):
            age = b.call("inspect", id="clock")["age"]
            r = record(f"sprint-{ticks}-{i + 1}", b.step(ticks, speed="max", timeout=300))
            observed = b.call("inspect", id="clock")["age"] - age
            check(observed == ticks, f"Entity age advanced {observed} instead of {ticks}")
            report["checks"][f"sprint-{ticks}-{i + 1}"]["entityAgeDelta"] = observed
            times.append(r["elapsedSeconds"])
        report["medianSeconds"][str(ticks)] = statistics.median(times)
        write(file, report)
    result = b.experiment(Path(__file__).with_name("sprint.yaml"), out / "experiment")
    check(result["ok"], result)
    report["experimentChecks"] = result["checks"]
    report["ok"] = True
    write(file, report)
    return report


def exercise_survival(b, out):
    """Check sunrise in survival and advance natural rules with a protected observer."""
    status = b.call("status")
    settings = status["worldSettings"]["effective"]
    check(
        settings["rules"]["doDaylightCycle"]
        and settings["rules"]["doMobSpawning"]
        and settings["generateStructures"],
        settings,
    )
    out.mkdir(parents=True, exist_ok=False)
    report = {
        "ok": False,
        "worldSettings": status["worldSettings"],
        "seed": status["seed"],
        "minecraft": status["minecraft"],
        "loader": status["loader"],
        "results": {},
    }

    def measure(label, ticks, expected, **options):
        before = b.call("status")
        result = b.step(ticks, speed="max", timeout=300, **options)
        after = b.call("status")
        delta = after["gameTime"] - before["gameTime"]
        report["results"][label] = {
            **result,
            "beforeDayTime": before["dayTime"],
            "afterDayTime": after["dayTime"],
            "observedTicks": delta,
            "modeAtStart": before["worldSettings"]["effective"]["gameMode"],
        }
        write(out / "results.json", report)
        check(result["ok"] and result["restored"] and after["frozen"], result)
        report["results"][label]["clientClock"] = check_client_clock(b, result["originalTPS"])
        check(delta == after["dayTime"] - before["dayTime"] == result["executedTicks"] == expected, result)

    b.call("time", value=23990)
    measure("sunrise", 500, 10, until={"field": "dayTime", "value": 0})
    b.call("control", action="mode", mode="creative")
    measure("ritualDuration", 6500, 6500)
    measure("day", 24000, 24000)
    job = b.start_step(6500, mode="rate", tps=100)
    b.call("freeze")
    stopped = b.speed_status(job["jobId"])
    check(stopped["restored"] and stopped["reason"] == "cancelled", stopped)
    report.update(freezeAbort=stopped, ok=True)
    write(out / "results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--survival", action="store_true", help="Run natural generation and day cycle checks")
    args = parser.parse_args()
    name = "ticks" + uuid.uuid4().hex[:12]
    out = root() / "out" / name
    preset = "survival" if args.survival else "benchmark"
    create(name, preset=preset, seed=771, size=(960, 540), wait=False)
    b = Bridge(name)
    try:
        b.wait_ready(320)
        data = (exercise_survival if args.survival else exercise)(b, out)
        print(json.dumps({"ok": data["ok"], "results": str(out / "results.json")}))
    finally:
        if alive(b.meta["pid"]):
            b.stop()


if __name__ == "__main__":
    main()
