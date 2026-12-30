"""Local file protocol. A client always stays pinned to one test-world session."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from contextlib import suppress
from pathlib import Path

from ._shared import atomic
from .operations import SPEED_FIELDS, check_fields, step_timeout


class BridgeError(RuntimeError):
    pass


def root() -> Path:
    return Path(
        os.getenv("GAMEBRIDGE_HOME", Path(__file__).resolve().parents[1])
    ).resolve()


def check_name(value: str):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", value):
        raise ValueError("Expected a short session name (letters, digits, _ or -)")
    return value


def read(path: Path):
    return json.loads(path.read_bytes())


def publish_atomic(src, dest, *, replace=True):
    atomic.publish_atomic(src, dest, replace=replace)


def write(path: Path, data):
    tmp = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), "utf-8"
        )
        publish_atomic(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def pointer(name):
    return root() / ".local" / "instances" / (check_name(name) + ".json")


def instance(name):
    path = pointer(name)
    if not path.is_file():
        raise BridgeError(f"No instance {name!r}. Run gamebridge start first.")
    meta = read(path)
    run = root() / ".local" / "runs" / check_name(meta["id"])
    if not run.is_dir() or read(run / "instance.json")["id"] != meta["id"]:
        raise BridgeError("Missing or inconsistent isolated test directory")
    return run, meta


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        h = kernel.OpenProcess(0x100000, 0, pid)
        if not h:
            return False
        try:
            return kernel.WaitForSingleObject(wintypes.HANDLE(h), 0) == 258
        finally:
            kernel.CloseHandle(wintypes.HANDLE(h))
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class Bridge:
    def __init__(self, name="lab", timeout=30):
        self.name = name
        self.run, self.meta = instance(name)
        self.io = self.run / ".bridge" / check_name(self.meta["session"])
        self.timeout = timeout
        self.last_receipt = None
        self._recording = None

    def wait_ready(self, timeout=240):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if not alive(self.meta["pid"]):
                raise BridgeError(
                    f"Client exited before ready. Inspect {self.run / 'stdout.log'}"
                )
            if (self.io / "startup-failure.json").exists():
                failure = read(self.io / "startup-failure.json")
                if self.meta.get("autoScreens", True):
                    (self.io / "stop.startup").touch()
                    raise BridgeError(
                        f"Startup blocked: {failure}. Inspect {self.run / 'stdout.log'}"
                    )
            if (self.io / "ready.json").exists():
                return self.call("status")
            time.sleep(0.35)
        stage = (
            read(self.io / "startup.json")
            if (self.io / "startup.json").exists()
            else {}
        )
        raise BridgeError(
            f"Startup timeout at {stage}. Inspect {self.run / 'stdout.log'}"
        )

    def call(self, op: str, /, **args):
        if op == "step":
            args.setdefault("ticks", 1)
            if args.get("background") and getattr(self, "_recording", None) is not None:
                raise BridgeError("Recording requires synchronous steps")
        check_fields(op, args)
        if read(self.run / "instance.json").get("session") != self.meta["session"]:
            raise BridgeError("Session changed. Reconnect before issuing commands")
        if not alive(self.meta["pid"]):
            raise BridgeError(f"{self.name} stopped. Inspect {self.run / 'stdout.log'}")
        if not (self.io / "ready.json").is_file():
            raise BridgeError(f"{self.name} starting. See {self.run / 'stdout.log'}")
        token = uuid.uuid4().hex
        path = self.io / (token + ".req")
        out = path.with_suffix(".reply")
        timeout = self.timeout
        if op == "profile_frames":
            timeout = max(
                timeout,
                (args.get("warmupMs", 2000) + args.get("durationMs", 8000)) / 1000 + 20,
            )
        if op == "input":
            timeout = max(timeout, args.get("ticks", 1) * 0.08 + 5)
        if op in ("dimension", "teleport"):
            timeout = max(timeout, 90)
        if op == "step":
            if (
                SPEED_FIELDS & args.keys()
                or args.get("background")
                or (
                    "until" in args
                    and not (
                        isinstance(args["until"], list)
                        and all(isinstance(item, str) for item in args["until"])
                    )
                )
            ):
                ready = read(self.io / "ready.json")
                if not ready.get("capabilities", {}).get("speed", {}).get("installed"):
                    raise BridgeError("Rebuild and restart GameBridge for time control")
            if not args.get("background"):
                timeout = max(timeout, step_timeout(args))
        try:
            write(
                path,
                {
                    "id": token,
                    "op": op,
                    "args": args,
                    "expires": int((time.time() + timeout) * 1000),
                },
            )
            return self._wait_reply(op, args, token, out, timeout)
        except (KeyboardInterrupt, TimeoutError) as exc:
            with suppress(OSError):
                path.unlink(missing_ok=True)
            if op == "step":
                # Only cancel this exact request if the server already took it.
                with suppress(BridgeError, OSError, ValueError):
                    self.cancel_step(token)
            if isinstance(exc, KeyboardInterrupt):
                raise
            raise BridgeError(
                f"{op} timed out, re-check state before retrying. Log: {self.run / 'stdout.log'}"
            ) from exc

    def _wait_reply(self, op, args, token, out, timeout):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if out.exists():
                # A Windows scanner can briefly hold the atomic reply. Never re-issue a command
                # that has already mutated the server just because reading/cleanup was delayed.
                try:
                    response = read(out)
                except PermissionError:
                    time.sleep(0.025)
                    continue
                try:
                    out.unlink(missing_ok=True)
                except PermissionError:
                    pass  # A unique reply filename is never consumed by another request.
                if response.get("id") != token:
                    raise BridgeError("Mismatched reply")
                if not response.get("ok"):
                    raise BridgeError(f"{op}: {response.get('error', 'unknown error')}")
                self.last_receipt = response.get("context", response["result"].get("context"))
                if getattr(self, "_recording", None) is not None and op in (
                    "input",
                    "step",
                ):
                    self._recording.append({"op": op, **json.loads(json.dumps(args))})
                return response["result"]
            if not alive(self.meta["pid"]):
                raise BridgeError(f"Game exited during {op}. See {self.run / 'stdout.log'}")
            time.sleep(0.015)
        raise TimeoutError(op)

    def take(self, plan, *, mode, variant="A", out=None):
        """Record an explicit, disposable benchmark scene and verify the evidence."""
        from .takes import run

        return run(self, plan, mode=mode, variant=variant, out=out)

    def step(
        self,
        ticks=1,
        *,
        until=None,
        continuous=False,
        inputs=None,
        speed=None,
        mode=None,
        tps=None,
        timeout=None,
        background=False,
        scope="server",
    ):
        """Advance a frozen lab. speed is a multiplier or 'max', timeout is wall seconds."""
        options = {
            k: v
            for k, v in dict(
                until=until, inputs=inputs, speed=speed, mode=mode, tps=tps, timeout=timeout
            ).items()
            if v is not None
        }
        if continuous is not False:
            options["continuous"] = continuous
        if background is not False:
            options["background"] = background
        if scope != "server":
            options["scope"] = scope
        return self.call("step", ticks=ticks, **options)

    def start_step(self, ticks, **options):
        """Run a bounded step in the background. Defaults to native sprint."""
        if not {"mode", "tps", "speed"} & options.keys():
            options["speed"] = "max"
        return self.step(ticks, background=True, **options)

    def speed_status(self, job_id=None):
        args = {"jobId": job_id} if job_id is not None else {}
        return self.call("speed", action="status", **args)

    def cancel_step(self, job_id=None):
        args = {"jobId": job_id} if job_id is not None else {}
        return self.call("speed", action="cancel", **args)

    def wait_until(
        self,
        field,
        value=True,
        *,
        timeout=200,
        interval=1,
        op="observe",
        args=None,
        compare="eq",
    ):
        from .experiment import wait_until

        return wait_until(
            self, field, value, timeout, interval, op, args or {}, compare
        )

    def act_until(self, until, **options):
        from .conditions import perform

        return perform(self, dict(options, until=until))

    def record_inputs(self, path):
        from .experiment import recording

        return recording(self, path)

    def replay_inputs(self, path):
        from .experiment import replay

        return replay(self, path)

    def experiment(self, plan, out):
        from .experiment import execute

        return execute(self, plan, Path(out))

    def paste(self, template, pos, markers=None, **options):
        """Place a trusted local Java structure template, with optional BlockStudio marker translation."""
        from .placements import paste

        return paste(self, template, pos, markers, **options)

    def sample_grid(self, **options):
        """Poll one isolated world job. A progress callback may return False to cancel."""
        from .grid import sample_grid

        return sample_grid(self, **options)

    def place_layout(self, layout, **options):
        from .layout import place_layout

        return place_layout(self, layout, **options)

    def check_blocks(self, cells, *, dimension, seed):
        """Read absolute positions from loaded chunks, including after layout reset."""
        return self.call(
            "layout",
            action="check",
            session=self.meta["session"],
            dimension=dimension,
            seed=str(seed),
            cells=cells,
        )

    def review_world(self, review, out, **options):
        from .world_review import execute

        return execute(self, review, out, **options)

    def reset_layout(self, receipt, **options):
        from .layout import reset_layout

        return reset_layout(self, receipt, **options)

    def stop(self, timeout=180):
        if (self.io / "ready.json").is_file():
            self.call("stop")
        elif alive(self.meta["pid"]):
            (self.io / "stop.startup").touch()
        until = time.monotonic() + timeout
        while alive(self.meta["pid"]):
            if time.monotonic() > until:
                raise BridgeError(
                    f"Shutdown not yet complete. Check {self.run / 'stdout.log'}"
                )
            time.sleep(0.25)
        return {"stopped": True, "directory": str(self.run)}
