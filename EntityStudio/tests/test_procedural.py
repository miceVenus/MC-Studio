import base64
import hashlib
import math
import unittest

from entitystudio.motion import Motion, bake, compile_graph
from entitystudio.pose import matrices, sample_deltas
from entitystudio.schema import encode, validate
from entitystudio.workspace import starter

from entitystudio import gecko, imports, java_motion, molang


def animation(rotation):
    return encode(
        {
            "animations": {
                "animation.test.flex": {
                    "animation_length": 1,
                    "bones": {"Neck": {"rotation": rotation}},
                }
            }
        }
    )


def neutral():
    return {
        "length": 20,
        "loop": False,
        "curve": "linear",
        "tracks": {"core": [[0] + [0] * 6, [20] + [0] * 6]},
    }


class Expressions(unittest.TestCase):
    def test_molang_math_and_limits(self):
        code = molang.compile_expr(
            "return q.is_on_ground && v.speed > 1 ? math.clamp(math.sin(query.anim_time * 360)*2, -1, 1) : -3;"
        )
        self.assertEqual(
            molang.evaluate(code, molang.context(5, inputs={"ground_speed": 3})), 1
        )
        self.assertEqual(
            molang.evaluate(code, molang.context(15, inputs={"ground_speed": 3})), -1
        )
        self.assertEqual(molang.evaluate(code, {}), -3)
        for expr in [
            "q.unknown",
            "math.sin(2,3)",
            "variable.x=1;return 1;",
            "1e999",
            "(" * 40 + "1" + ")" * 40,
            "q.health.__class__",
        ]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                molang.compile_expr(expr)

    def test_dynamic_axes_and_fractional_time(self):
        source = animation(
            [10, "math.sin(q.anim_time * 360) * 20 + q.head_y_rotation", 20]
        )
        notes = []
        clips, _, _ = gecko.animations(source, {"Neck": "core"}, {}, notes)
        self.assertEqual(notes, [])
        clip = clips["flex"]
        self.assertEqual(
            sample_deltas(clip, "core", 5, {"head_y_rotation": 12})[3:6], [10, -32, -20]
        )
        self.assertAlmostEqual(sample_deltas(clip, "core", 2.5)[4], -math.sqrt(200))
        self.assertEqual(len(clip["drivers"]["core"][0]["weights"]), 1)
        molang.validate_drivers(clip)
        clip["drivers"]["core"][0]["programs"][0] = ["+"]
        with self.assertRaises(ValueError):
            molang.validate_drivers(clip)

    def test_pre_post(self):
        source = animation(
            {
                "0": [0, 0, 0],
                "0.5": {"pre": ["q.health", 0, 0], "post": [30, 0, 0]},
                "1": [10, 0, 0],
            }
        )
        clip = gecko.animations(source, {"Neck": "core"}, {}, [])[0]["flex"]

        def at(t):
            return sample_deltas(clip, "core", t, {"health": 8})[3]

        self.assertEqual([at(t) for t in (0, 5, 10, 15, 20)], [0, 4, 30, 20, 10])

    def test_clip_time_holds_while_lifetime_advances(self):
        rig = starter("demo")
        source = animation(["q.anim_time * 20", "q.life_time * 20", 0])
        clip = gecko.animations(source, {"Neck": "core"}, {}, [])[0]["flex"]
        rig["clips"]["flex"] = clip
        out, _, _ = bake(rig, Motion("flex", length=30).document())
        self.assertEqual(out["tracks"]["core"][-1][4:6], [20, -30])
        clip["loop"] = True
        out, _, _ = bake(rig, Motion("flex", length=30).document())
        self.assertEqual(out["tracks"]["core"][-1][4:6], [10, -30])

    def test_repair_preserves_manual_edits(self):
        source = animation([10, "q.head_y_rotation", 20])
        rig = starter("demo")
        rig["clips"]["flex"] = neutral()
        rig["imported"] = {
            "kind": "geckolib",
            "files": {
                "animation": {
                    "body": base64.b64encode(source).decode(),
                    "sha256": hashlib.sha256(source).hexdigest(),
                }
            },
            "bones": {"core": "Neck"},
            "clips": {"flex": "animation.test.flex"},
            "warnings": [
                "animation.test.flex.Neck.rotation skipped in preview (dynamic expression)"
            ],
        }
        fixed, notes = imports.recover_molang(rig)
        self.assertEqual(notes["reprocessed"], ["animation.test.flex.Neck.rotation"])
        self.assertEqual(
            sample_deltas(fixed["clips"]["flex"], "core", 5, {"head_y_rotation": 6})[
                3:6
            ],
            [10, -6, -20],
        )
        self.assertNotIn("drivers", rig["clips"]["flex"])
        self.assertEqual(imports.recover_molang(fixed)[1]["reprocessed"], [])
        rig["clips"]["flex"]["tracks"]["core"][0][4] = 8
        copy, notes = imports.recover_molang(rig)
        self.assertTrue(notes["conflicts"])
        self.assertEqual(copy, rig)
        rig["imported"]["files"]["animation"]["sha256"] = "bad"
        with self.assertRaises(ValueError):
            imports.recover_molang(rig)


class Procedures(unittest.TestCase):
    def setUp(self):
        self.rig = starter("demo")
        self.rig["clips"]["still"] = neutral()
        self.legs = []
        for side, x in (("left", 4), ("right", -4)):
            leg = [side + s for s in ("_hip", "_knee", "_foot")]
            self.legs.append(leg)
            for name, parent, pivot in zip(
                leg, ["core", *leg[:2]], [[x, 2, 0], [0, -8, 4], [0, -7, -4]]
            ):
                self.rig["bones"].append(
                    {
                        "name": name,
                        "parent": parent,
                        "pivot": pivot,
                        "rotate": [0, 0, 0],
                        "boxes": [],
                    }
                )

    def pose(self, graph):
        clip, _, _ = bake(self.rig, graph.document())
        return clip["tracks"]

    def test_ground_contact_and_airborne(self):
        m = (
            Motion("still", length=4)
            .foot_ik(self.legs)
            .sample(0, ground={"left_foot": 4}, is_on_ground=1)
            .sample(4, is_on_ground=0)
        )
        clip, _, _ = bake(self.rig, m.document())
        self.rig["clips"]["pose"] = clip
        world = matrices(self.rig, "pose", 0)
        self.assertAlmostEqual(world["core"][0][1], 16, places=4)
        self.assertAlmostEqual(world["left_foot"][0][1], 5, places=4)
        self.assertAlmostEqual(world["right_foot"][0][1], 1, places=4)
        self.assertAlmostEqual(world["left_foot"][0][2], 0, places=4)
        self.assertEqual(matrices(self.rig, "pose", 4), matrices(self.rig))

    def test_idle_walk_and_gaze_limits(self):
        m = Motion("still", length=10).breathe(["core"], period=20).gait(self.legs)
        m.look_at(["core", "visor"], weights=[0.25, 0.75]).sample(
            0, ground_speed=0, head_y_rotation=110
        ).sample(10, ground_speed=4)
        tracks = self.pose(m)
        self.assertEqual(tracks["core"][5][2], 0.6)
        self.assertEqual(tracks["visor"][0][5], 65 * 0.75)
        self.assertEqual(tracks["left_knee"][0][4], 0)
        self.assertNotEqual(tracks["left_hip"][5][4], tracks["right_hip"][5][4])

    def test_delayed_turn_and_invalid_chains(self):
        m = Motion("still", length=6).tail(["core", "visor"], amplitude=0, delay=2)
        m.sample(0, yaw_speed=0).sample(2, yaw_speed=10)
        tracks = self.pose(m)
        self.assertEqual(tracks["core"][2][5], 15)
        self.assertEqual(tracks["visor"][2][5], 0)
        self.assertEqual(tracks["visor"][4][5], 15)
        for bad in (
            Motion().tail(["visor", "core"]),
            Motion().foot_ik(["core"]),
            Motion().gait([self.legs[0]] * 2),
        ):
            with self.assertRaises(ValueError):
                compile_graph(self.rig, bad.document())

    def test_java_helpers_are_suggestions(self):
        source = """
        float speed=0.5F;
        Part[] chain = {this.body, visor};
        // bob(garbage);
        this.walk(this.body,speed,0.4F,false,0F,0F,limbSwing,limbSwingAmount);
        chainSwing(chain, 0.1F, 0.25F, -1, ageInTicks, 1);
        flap(tip,unknown,0.2F,false,0F,0F,ageInTicks,1);
        """
        graph, summary = java_motion.translate(
            self.rig, source, mapping={"body": "core"}
        )
        self.assertEqual(
            [x["helper"] for x in summary["converted"]], ["walk", "chainSwing"]
        )
        self.assertEqual(summary["unresolved"][0]["line"], 7)
        self.assertEqual(graph["procedures"][0]["clock"], "walk")
        self.assertAlmostEqual(graph["procedures"][0]["amplitude"], math.degrees(0.4))
        with self.assertRaises(ValueError):
            java_motion.translate(
                self.rig, source, mapping={"body": "core"}, strict=True
            )

    def test_capture_axes_and_units(self):
        rest = {"core": [1, 2, 3, 0, 0, 0, 1, 2, 1]}
        doc = {
            "format": "entitystudio.capture/1",
            "rest": rest,
            "frames": [
                {"tick": 0, "parts": rest},
                {"tick": 5, "parts": {"core": [2, 6, 5, 0, math.pi / 2, 0, 1, 3, 1]}},
            ],
        }
        clip = java_motion.captured_clip(self.rig, doc)
        self.assertEqual(
            clip["tracks"]["core"][-1], [5, 1, -4, -2, 0, -90, 0, 1, 1.5, 1]
        )
        self.rig["clips"]["recording"] = clip
        validate(self.rig)
        doc["frames"][1]["parts"] = {}
        with self.assertRaises(ValueError):
            java_motion.captured_clip(self.rig, doc)
