"""Placement, camera and independent clip regressions for the frozen range protocol."""

import math
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from gamebridge.client import read
from gamebridge.operations import check_fields
from gamebridge.range_cast import TIMES, confirm_initial, frame_table
from gamebridge.range_review import read_cells, restore_case, slot
from gamebridge.take_plan import DISTANCES, TakeError, confirm_material_camera, digest, load, material_camera

PLAN = Path(__file__).resolve().parents[1] / "examples/take.yaml"


def flat():
    plan = load(PLAN)
    base, target = [2, 80, 5], [2, 83.52, 5]
    views = []
    for d in DISTANCES:
        eye = [2, 81.62, 5 + d]
        cam = dict(
            mode="free", worldPos=eye, yaw=-180, pitch=-math.degrees(math.atan2(1.9, d)), fov=65, hud=False
        )
        views.append(
            dict(
                distance=d,
                id=f"camera.{d}",
                eye=eye,
                target=target,
                camera=cam,
                observer=dict(pos=[2, 80, 5 + d], anchor=False),
            )
        )
    scene = dict(
        format="world-arena-placement/1",
        case="flat",
        group="control",
        weather="clear",
        dimension="minecraft:overworld",
        seed=str(plan["seed"]),
        anchors=dict(boss=base, focus=target),
        cameras=views,
        rays={},
    )
    scene["anchorRevision"] = digest([scene["anchors"], views, {}])
    scene["revision"] = digest(scene)
    plan["camera"].update(arena=dict(placement=scene, layout="a" * 64), height=1.62, fov=65)
    return plan


class MaterialViews(unittest.TestCase):
    def test_worldstudio_angles_and_wrong_horizontal(self):
        p = load(flat())
        for distance in DISTANCES:
            with self.subTest(distance=distance):
                cam = material_camera(p, [2, 80, 5], distance)
                shot = dict(
                    cameraMode="free",
                    gameMode="spectator",
                    worldEye=cam["worldPos"],
                    pitch=cam["pitch"],
                    yaw=180,
                    fov=65,
                    worldFov=65.00001,
                )
                confirm_material_camera(shot, cam)
                for change in (
                    dict(pitch=0),
                    dict(pitch=cam["pitch"] + 0.02),
                    dict(yaw=0),
                    dict(worldFov=62),
                    dict(worldEye=[2, 81.62, 15]),
                ):
                    with self.assertRaisesRegex(TakeError, "camera_drift"):
                        confirm_material_camera({**shot, **change}, cam)

    def test_reject_wrong_focus_even_if_rehashed(self):
        p = flat()
        scene = p["camera"]["arena"]["placement"]
        scene["cameras"][1]["camera"]["pitch"] = 0
        scene.pop("revision")
        scene["anchorRevision"] = digest([scene["anchors"], scene["cameras"], scene["rays"]])
        scene["revision"] = digest(scene)
        with self.assertRaisesRegex(TakeError, "camera_drift"):
            load(p)

    def test_replay_pins_flat_and_revision(self):
        for field in (dict(case="steps"), dict(cover={}), dict(seed="2"), dict(revision="other")):
            p = flat()
            p["camera"]["arena"]["placement"].update(field)
            with self.assertRaisesRegex(TakeError, "stale_revision"):
                load(p)

    def test_default_material_is_still_level(self):
        v = material_camera(load(PLAN), [0.5, 208, 0.5], 60)
        self.assertEqual([0.5, 209.1, 60.5], v["worldPos"])
        self.assertEqual((180, 0), (v["yaw"], v["pitch"]))


class RangeTests(unittest.TestCase):
    def setUp(self):
        self.job = dict(session="s", instanceId="x", layoutSha256="r", revision="r")

    def test_fixture_requires_complete_layout_identity(self):
        args = dict(action="fixture", id="subject", worldPos=[1, 2, 3], type="minecraft:sheep", **self.job)
        check_fields("layout", args)
        for k in self.job:
            with self.assertRaises(ValueError):
                check_fields("layout", {key: v for key, v in args.items() if key != k})

    def test_protect_foreign_layout(self):
        b = Mock()
        b.call.return_value = dict(self.job, state="complete", instanceId="other")
        with (
            patch("gamebridge.range_review.move_center"),
            self.assertRaisesRegex(TakeError, "foreign_layout"),
        ):
            restore_case(b, {}, [self.job], Path("."))
        b.reset_layout.assert_not_called()

    def test_still_rolls_back_if_camera_reset_fails(self):
        b = Mock()
        b.call.return_value = dict(self.job, state="failed")
        b.reset_layout.return_value = dict(self.job, state="restored")
        with tempfile.TemporaryDirectory() as d:
            with (
                patch("gamebridge.range_review.move_center", side_effect=ValueError("preload")),
                self.assertRaisesRegex(ValueError, "preload"),
            ):
                restore_case(b, {}, [self.job], Path(d))
            self.assertEqual(read(Path(d) / "restore.json")["state"], "restored")
        b.reset_layout.assert_called_once_with(self.job)

    def test_wrong_block_response(self):
        b = Mock()
        b.check_blocks.return_value = dict(ok=True, cells=[dict(at=[1, 1, 2])])
        with self.assertRaisesRegex(TakeError, "block_conflict"):
            read_cells(b, dict(seed="771", dimension="minecraft:overworld"), [dict(at=[1, 1, 1])])

    def test_initial_geometry_is_not_a_dynamic_verdict(self):
        scene = dict(case="dynamic", revision="r")
        result = dict(
            scope="initial_geometry",
            source="worldprobe",
            placementRevision="r",
            initial_matches=True,
            requires_cast=True,
            passed=False,
            outcome="unverified",
            issues=[],
        )
        confirm_initial(scene, result)
        for edits in (
            dict(initial_matches=False),
            dict(requires_cast=False),
            dict(source="synthetic"),
            dict(issues=["wrong block"]),
            dict(placementRevision="stale"),
        ):
            with self.assertRaises(TakeError):
                confirm_initial(scene, {**result, **edits})

    def test_cross_check_uses_cells_clock_target_and_endpoint(self):
        s = dict(
            cover=dict(
                anchors=dict(slot=dict(min=[127, 80, -150], maxInclusive=[129, 83, -150])),
                placedCase=dict(ticks=[84, 85, 86]),
            ),
            anchors=dict(player=[0, 1, 0], boss=[0, 1, -20], beamOrigin=[0, 4, -17]),
        )
        self.assertEqual(len(slot(s)), 12)
        meta = dict(layout=self.job, startGameTime=1136, observer="p", checks=[])
        events = []
        for t in range(TIMES["last"] + 1):
            cells = [dict(cell=v, state="minecraft:air" if t < 85 else "minecraft:stone") for v in slot(s)]
            sample = dict(
                instanceId="x",
                observer="p",
                mode="survival",
                invulnerable=False,
                fixture=True,
                anchored=True,
                subjectFeet=[0, 1, -20],
                feet=[0, 1, 0],
                slot=cells,
                skillTick=t,
            )
            ray = dict(
                skillTick=t, targetUuid="p", origin=[0, 4, -17], endpoint=[0, 2, -10], block=[0, 2, -10]
            )
            events.extend([dict(event="take.sample", data=sample), dict(event="take.ray", data=ray)])
            if t in (84, 85, 86):
                rays = dict(beam=dict(at=ray["block"], end=ray["endpoint"]), center=dict(status="clear"))
                meta["checks"].append(dict(tick=t, gameTime=t + 1136, slot=cells, probe=dict(rays=rays)))
        frames, _, _ = frame_table(s, meta, events)
        self.assertEqual(frames[85]["gameTime"], 1221)
        for issue in ("tick", "state", "slot", "ray", "target", "gap"):
            with self.subTest(issue=issue), self.assertRaises(TakeError):
                m = deepcopy(meta)
                rows = deepcopy(events)
                if issue == "tick":
                    m["checks"][1]["gameTime"] -= 1
                elif issue == "state":
                    m["checks"][1]["slot"][0]["state"] = "minecraft:air"
                elif issue == "slot":
                    rows[170]["data"]["slot"][0] = rows[170]["data"]["slot"][1]
                elif issue == "ray":
                    m["checks"][1]["probe"]["rays"]["beam"]["end"] = [0, 3, -10]
                elif issue == "target":
                    rows[171]["data"]["targetUuid"] = "unrelated"
                else:
                    rows.pop()
                frame_table(s, m, rows)
