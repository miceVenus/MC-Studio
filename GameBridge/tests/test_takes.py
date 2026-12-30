"""Offline unit contracts, no world, screenshots from a user or external adapters needed."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from gamebridge import cli, mcp
from gamebridge.client import read, write
from gamebridge.operations import check_fields
from gamebridge.take_combat import attacks, visibility
from gamebridge.take_evidence import _trace, inspect_run, stats
from gamebridge.take_frames import _action, checked, local, project
from gamebridge.take_live import _photo, record
from gamebridge.take_pair import compare, mismatch
from gamebridge.take_plan import TakeError, checksum, digest, load, scenarios, scene_names, timeline
from gamebridge.takes import dispatch, replay

PLAN = Path(__file__).resolve().parents[1] / "examples/take.yaml"


class PlanTests(unittest.TestCase):
    def test_offline_native_and_mcp(self):
        with patch("gamebridge.takes.Bridge", side_effect=AssertionError("connected")):
            result = cli.run(["take", "check", str(PLAN)])
        self.assertFalse(result["live"])
        self.assertEqual(result["timeline"]["stop"], 119)
        self.assertEqual(result["combat"]["T4"]["wallAt"], 85)
        server = mcp.Server("takecheck")
        self.assertEqual(
            server.invoke("lab_take_check", {"plan": load(PLAN)})["planHash"], result["planHash"]
        )
        self.assertIsNone(server.bridge)
        self.assertNotIn("take_probe", mcp.LAB)
        with self.assertRaises(ValueError):
            server.invoke("lab_take_replay", {"run": "../other"})
        for action in ("stop", "status"):
            check_fields("take_probe", dict(action=action, cast="cast_1"))
        with self.assertRaises(ValueError):
            check_fields("take_probe", dict(action="toggle", cast="x", enabled=1))

    def test_retime_and_invalid_input(self):
        p = load(PLAN)
        h = digest(p)
        p["timeline"]["fire"] += 2
        self.assertNotEqual(h, digest(load(p)))
        self.assertEqual(timeline(p)["reset"], 111)
        self.assertEqual(scenarios(p)["T5-before"]["moves"][-1]["at"], 110)
        p["timeline"]["resetOffset"] = True
        report = dispatch("run", dict(plan=p, mode="combat"), Mock(side_effect=AssertionError("connected")))
        self.assertEqual(report["firstFailure"]["path"], "/timeline/resetOffset")

    def test_host_alignment(self):
        p = load(PLAN)
        p.update(
            driver="host",
            plugin="lab",
            subject="lab:actor",
            clips=dict(first="prism", second="stunned", marker="open", localTick=12),
        )
        load(p)
        v = dict(
            cast="cast_1",
            clip="stunned",
            localTick=12,
            markers=["open"],
            frame=12,
            renderedFrame=12,
            skillTick=150,
            bridgeFrame=221,
            lod=1,
            packedLight=33,
            partialTick=0.5,
        )
        shot = dict(entities={"subject": {"visual": v}}, frame=221)
        args = (p, dict(cast="cast_1"), 150, shot, {}, None)
        self.assertEqual(_action(*args)["clip"], "stunned")
        for k, value in dict(
            cast="other", localTick=11, markers=[], renderedFrame=13, bridgeFrame=219, lod=None
        ).items():
            with self.subTest(key=k), patch.dict(v, {k: value}), self.assertRaises(TakeError):
                _action(*args)

    def test_wrong_world_has_no_side_effects(self):
        b = Mock()
        b.call.return_value = dict(worldSettings=dict(effective={}), preset="survival")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(TakeError, "wrong_world"):
                record(b, PLAN, Path(d) / "out", mode="combat")
            b.call.assert_called_once_with("status")
            self.assertFalse((Path(d) / "out").exists())

    def test_retry_and_exhaustion(self):
        b = Mock()
        b.call.side_effect = TimeoutError("dropped")
        frame = _photo(b, load(PLAN), {}, 19, None)
        self.assertTrue(frame["missing"])
        self.assertEqual(len(frame["attempts"]), 3)
        self.assertEqual(frame["tick"], 19)


def material(path, variant="A"):
    path.mkdir()
    p = load(PLAN)
    p["timeline"] = dict(lock=0, warning=1, fire=3, resetOffset=3, duration=5, tail=0, transition=8, last=9)
    p["combat"] = dict(distance=14, wallZ=7, wallTick=2)
    p["camera"]["controlTicks"] = 2
    env = dict(
        session="session",
        origin=[0.5, 208, 0.5],
        seedText="771",
        minecraft="1",
        loader="n",
        worldSettings={},
        profile="minimal",
        mods={},
        dimension="world",
    )
    run = dict(
        format="gamebridge.record/1",
        mode="material",
        variant=variant,
        complete=True,
        environment=env,
        planHash=digest(p),
        scenes={},
        cleanup=[],
        errors=[],
    )
    write(path / "plan.json", p)
    for name in scene_names(p, "material", variant):
        control = name.startswith("control")
        n = 15 if control else int(name[1:])
        base = dict(traceId="trace_" + name, session=env["session"], dimension="world")
        ticks = list(range(p["camera"]["controlTicks"] if control else p["timeline"]["last"] + 1))
        m = dict(
            **base,
            kind="material",
            variant=variant,
            errors=[],
            observer="player",
            actor="actor",
            scene=name,
            cast="cast_" + name,
            startGameTime=300,
            startSceneTick=25,
            subjectFeet=env["origin"],
            eye=[0.5, 209.1, 0.5 + n],
            distance=n,
            ticks=ticks,
            frames=[],
        )
        folder = path / name
        (folder / "raw").mkdir(parents=True)
        rows = [dict(**base, event="begin", data={}, tick=0, gameTime=300, seq=1)]
        for t in ticks:
            payload = dict(
                subjectAge=25 + t,
                cast=m["cast"],
                skillTick=t,
                fixture=True,
                mode="spectator",
                subjectFeet=env["origin"],
                observer="player",
            )
            rows.append(
                dict(
                    **base,
                    event="take.sample",
                    data=payload,
                    seq=t + 2,
                    tick=t,
                    gameTime=300 + t,
                    uuid="actor",
                )
            )
            image = f"raw/{t:04}.png"
            Image.new("RGB", (160, 90), "red" if variant == "A" else "blue").save(folder / image)
            model = [int(i % 5 == 0) for i in range(16)]
            proj = model.copy()
            proj[11] = -1
            proj[15] = 0
            matrices = dict(order="column_major", space="camera_relative", modelView=model, projection=proj)
            draw = dict(
                frame=t,
                uuid="actor",
                age=t + 25,
                partialTick=1,
                wool="red" if variant == "A" else "blue",
                bodyYaw=t,
                headYaw=t,
                packedLight=1,
                model="test",
                box=[0, 208, 0, 1, 209, 1],
            )
            shot = dict(
                frame=t,
                renderFrame=t,
                observer="player",
                dimension="world",
                tick=t + 25,
                boxes=False,
                entities=dict(subject=dict(uuid="actor", draw=draw)),
                captureMs=3,
                clientTime=300 + t,
                width=160,
                height=90,
                worldEye=m["eye"],
                yaw=180,
                pitch=0,
                fov=50,
                worldFov=50,
                matrices=matrices,
                cameraMode="free",
                gameMode="spectator",
                dayTime=5500,
                rain=False,
                thunder=False,
                particles="all",
                renderSettings=dict(clouds="off", shader="none"),
                context=dict(**base, tick=25 + t, caseTick=t, gameTime=300 + t),
            )
            m["frames"].append(
                dict(tick=t, shot=shot, attempts=[], sha256=checksum(folder / image), image=image)
            )
        tr = folder / "trace.jsonl"
        tr.write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
        m.update(
            probe=dict(samples=len(ticks), actor=m["actor"], cast=m["cast"]),
            trace=dict(traceId=m["traceId"], sha256=checksum(tr), shots={}),
        )
        write(folder / "record.json", m)
        run["scenes"][name] = checksum(folder / "record.json")
    write(path / "run.json", run)


class RecordingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.a = self.root / "take-a"
        material(self.a)

    def test_pair_and_loss(self):
        b = self.root / "take-b"
        material(b, "B")
        r = compare(self.a, b, self.root / "pair")
        self.assertTrue(r["ok"])
        self.assertEqual(r["paired"], 40)
        self.assertEqual(r["control"]["meanMAE"], 0)
        (b / "d15/raw/0003.png").unlink()
        loss = compare(self.a, b, self.root / "missing")
        self.assertFalse(loss["ok"])
        self.assertEqual(loss["missing"], 1)
        self.assertEqual(loss["firstFailure"]["tick"], 3)

    def test_offline_index_replay_and_mismatch(self):
        report, tables = inspect_run(self.a, publish=True)
        self.assertTrue(report["ok"], report["firstFailure"])
        self.assertTrue(read(self.a / "d15/capture.json")["synthetic"])
        f = tables["d15"][2]
        self.assertEqual(project(f["camera"], [0.5, 209.1, 0.5]), [80, 45])
        self.assertIsNone(project(f["camera"], [0.5, 209.1, 22]))
        self.assertNotEqual(checksum(self.a / "d15" / f["overlay"]), f["sha256"])
        other = deepcopy(f)
        other["camera"]["matrices"]["projection"][0] += 0.01
        self.assertEqual(mismatch(f, other), "camera_drift")
        other["action"]["partialTick"] = 0.5
        self.assertEqual(mismatch(f, other), "action_mismatch")
        self.assertEqual(replay(self.a, scene="d15", tick=2)["frame"]["gameTime"], 302)
        with self.assertRaisesRegex(TakeError, "stale_revision"):
            replay(self.a, expect="old")
        bad = self.a / "d15/raw/0002.png"
        bad.write_bytes(b"bad")
        self.assertEqual(replay(self.a)["firstFailure"]["code"], "modified_file")

    def test_derived_image_cannot_be_substituted(self):
        report, _ = inspect_run(self.a, publish=True)
        self.assertTrue(report["ok"])
        folder = self.a / "d5"
        (folder / "overlay/0000.png").write_bytes((folder / "raw/0000.png").read_bytes())
        report = replay(self.a, scene="d5", tick=0)
        self.assertFalse(report["ok"])
        self.assertEqual(report["firstFailure"]["code"], "modified_file")
        self.assertNotIn("frame", report)

    def test_trace_identity_and_paths(self):
        folder = self.a / "d5"
        m = read(folder / "record.json")
        path = folder / "trace.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for key, value, code in (("cast", "wrong", "mixed_cast"), ("skillTick", 33, "clock_drift")):
            with self.subTest(key=key), patch.dict(rows[1]["data"], {key: value}):
                path.write_text("\n".join(map(json.dumps, rows)))
                m["trace"]["sha256"] = checksum(path)
                with self.assertRaisesRegex(TakeError, code):
                    _trace(folder, m)
        with self.assertRaisesRegex(TakeError, "nonlocal_file"):
            local(folder, "../run.json")
        with self.assertRaisesRegex(TakeError, "modified_file"):
            checked(folder, "record.json", "stale")

    def test_ambiguous_damage_is_not_attributed(self):
        meta = dict(observer="p", actor="caster", startGameTime=100)
        rows = [
            dict(seq=1, event="take.attempt.begin", tick=96, data=dict(targetUuid="p")),
            dict(
                seq=2,
                event="attack.begin",
                tick=96,
                uuid="p",
                gameTime=196,
                data=dict(kind="mob", sourceUUID="caster", attackId=1, hp=20, amount=2, invulnerableTicks=0),
            ),
            dict(
                seq=3,
                event="attack.end",
                tick=96,
                uuid="p",
                gameTime=196,
                data=dict(attackId=1, hp=18, netLost=2, accepted=True),
            ),
            dict(seq=4, event="take.attempt.end", tick=96, data=dict(targetUuid="p")),
            dict(
                seq=5,
                event="attack.begin",
                tick=96,
                uuid="p",
                gameTime=196,
                data=dict(kind="arrow", sourceUUID="caster", attackId=2),
            ),
        ]
        rays = {96: dict(attempt=True)}
        hits, other = attacks(rows, meta, rays)
        self.assertEqual(hits[0]["netLost"], 2)
        self.assertEqual(other[0]["attackId"], 2)
        rays[96].update(afterSeq=1, throughSeq=5)
        with self.assertRaisesRegex(TakeError, "unlinked_damage"):
            attacks(rows, meta, rays)

    def test_receipt_is_not_a_visible_frame(self):
        clock = dict(warning=1, fire=2, stop=3, fade=3)
        meta = dict(cast="k", actor="s", observer="p", dimension="world", traceId="tr")
        rays = {1: dict(phase="warning", blocked=False), 2: dict(phase="active", blocked=False)}
        errors = []
        rows = [
            dict(
                event="vfx.received",
                tick=1,
                seq=1,
                data=dict(
                    cast="k",
                    entityUUID="s",
                    observer="p",
                    clientDimension="world",
                    traceId="tr",
                    skillTick=1,
                    phase="warning",
                    bridgeFrame=21,
                    clientNs="30",
                ),
            )
        ]
        v = visibility(rows, meta, rays, clock, errors, [], 50)
        self.assertIsNone(v["phases"]["warning"]["firstVisible"])
        self.assertEqual(errors[0]["code"], "missing_layer")
        self.assertEqual(stats([])["status"], "unmeasured")
        self.assertEqual(stats(range(1, 101))["p95Ms"], 95)
