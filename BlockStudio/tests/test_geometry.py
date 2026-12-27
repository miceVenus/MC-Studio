import unittest

from blockstudio import Group, Project, Scene, StudioError, compile_scene, export_template
from blockstudio.checks import components
from blockstudio.state import Pose, parse

S = "minecraft:stone"
D = "minecraft:dirt"
M = "minecraft:moss_block"
T = "minecraft:terracotta"


class Generation(unittest.TestCase):
    def test_sparse_shells_and_omit(self):
        from blockstudio.geometry import points

        large = {"op": "box", "from": [0, 0, 0], "to": [255, 255, 255], "block": S, "hollow": True}
        self.assertEqual(sum(1 for _ in points(large)), 256**3 - 254**3)
        self.assertTrue(190000 < sum(1 for _ in points({**large, "op": "ellipsoid"})) < 220000)
        with self.assertRaisesRegex(StudioError, "budget"):
            next(points({**large, "hollow": False}))
        s = Scene("test:omit", (256, 256, 256), origin=(-256, -127, -256))
        s.block((60, 1, 100), S).block((255, 254, 0), S).block((0, 0, 0), D)
        s.select((0, 0, 0), (255, 255, 255)).paint(D, T)
        self.assertEqual(s.compile().grid[0, 0, 0].state.id, T)
        s.group("remove", (255, 0, 0), rotate=90).omit((0, 1, 0), (255, 255, 255))
        self.assertEqual(list(s.compile().grid), [(0, 0, 0)])

    def test_scanlines_match_brute_force(self):
        from blockstudio.geometry import points

        for w, h, d in ((5, 4, 7), (6, 6, 5), (5, 1, 5), (1, 9, 7), (3, 2, 1), (8, 13, 12)):
            for kind, axis in (("ellipsoid", ""), ("cylinder", "x"), ("cylinder", "y"), ("cylinder", "z")):
                for hollow in (False, True):
                    a = (-4, 0, -7)
                    width = [w, h, d]
                    b = [v + n - 1 for v, n in zip(a, width)]
                    shape = {"op": kind, "from": b, "to": a, "block": S, "hollow": hollow}
                    if axis:
                        shape["axis"] = axis
                    axes = [i for i in range(3) if "xyz"[i] != axis]
                    mid = [(low_value + r) / 2 for low_value, r in zip(a, b)]

                    def inside(p, trim, axes=axes, width=width, mid=mid):
                        return (
                            all(width[i] > trim for i in axes)
                            and sum(((p[i] - mid[i]) * 2 / (width[i] - trim)) ** 2 for i in axes) <= 1
                        )

                    brute = [
                        (x, y, z)
                        for y in range(h)
                        for z in range(-7, d - 7)
                        for x in range(-4, w - 4)
                        if inside((x, y, z), 0) and not (hollow and inside((x, y, z), 2))
                    ]
                    self.assertEqual(list(points(shape)), brute)

    def test_boolean_cut_and_modes(self):
        left = Group().box([0, 0, 0], [2, 2, 2], S)
        right = Group().box([1, 0, 0], [3, 2, 2], D)
        expected = {"union": 36, "intersection": 18, "difference": 9, "xor": 18}
        for op, n in expected.items():
            c = Scene("test:solid", [4, 4, 4]).boolean(op, left, right, prefer="right").compile()
            self.assertEqual(len(c.grid), n)
            if op in ("union", "intersection"):
                self.assertEqual(c.grid[1, 0, 0].state.id, D)
        c = Scene("test:cut", [5, 5, 5]).box([1, 1, 1], [3, 3, 3], S).carve(right).compile()
        self.assertEqual(sum(c.state.air for c in c.grid.values()), 12)
        self.assertNotIn((1, 0, 0), c.grid)
        s = Scene("test:modes", [5, 5, 5]).clear([0, 0, 0], [1, 1, 1])
        s.block((0, 0, 0), S, mode="keep").block((1, 1, 1), D, mode="if_air")
        c = s.compile()
        self.assertTrue(c.grid[0, 0, 0].state.air)
        self.assertEqual(c.grid[1, 1, 1].state.id, D)
        with self.assertRaisesRegex(StudioError, "Occupied"):
            s.block((1, 1, 1), T, mode="error").compile()

    def test_taper_thickness_and_transformed_sweep(self):
        s = Scene("test:loft", [24, 18, 24])
        rails = [[(3, 7, z), (10, 7, z), (18, 7, z)] for z in (3, 8, 13)]
        s.loft(rails, S, thickness=[1, [3, 5, 1], 1], uid="rail")
        c = s.compile()

        def count(x, z):
            return sum((x, y, z) in c.grid for y in range(18))

        self.assertGreater(count(10, 8), count(10, 3))
        self.assertGreater(count(10, 8), count(18, 8))
        s.curve([(3, 12, 18), (6, 14, 18), (20, 13, 18)], M, kind="bezier", radius=[2, 1, 0])
        c = s.compile()
        self.assertEqual(c.grid[20, 13, 18].state.id, M)
        self.assertEqual(c.grid[3, 14, 18].state.id, M)
        self.assertNotIn((20, 15, 18), c.grid)
        tunnel = Scene("test:sweep", [34, 24, 25])
        tunnel.sweep(
            [(4, 10, 12), (26, 10, 12)],
            [[-3, -3], [-3, 3], [3, 3], [3, -3]],
            T,
            scale=[1, 0.75],
            kind="polyline",
            twist=90,
            hollow=True,
        )
        p = tunnel.compile()
        self.assertNotIn((15, 10, 12), p.grid)
        self.assertEqual(components(p)["count"], 1)
        with self.assertRaises(StudioError):
            s.loft(rails, M, thickness=[2, 0, 1]).compile()

    def test_radial_cache_and_surface(self):
        s = Scene("test:array", [60, 32, 60], params={"reach": 18})
        group = s.radial("rays", 7, (30, 5, 30))
        group.loft(
            [[(1, 0, z), (10, 3, 2 * z), ({"$expr": "reach"}, 6, z)] for z in (-1, 0, 1)],
            T,
            thickness=[1, 3, 1],
            bend=[0, 2, 0],
            twist=12,
            uid="blade",
        )
        s.group("independent").surface([[(2, 0, 2), (2, 0, 8)], [(8, 0, 2), (8, 0, 8)]], S, uid="floor")
        p = Project(s.data)
        delta = p.patch({"target": "$scene", "set": {"params.reach": 24}})
        self.assertEqual(delta["incremental"]["regenerated"], 7)
        self.assertEqual(delta["incremental"]["reused"], 1)
        self.assertEqual(p.scene.grid, compile_scene(p.source).grid)
        self.assertEqual(len(p.scene.groups), 8)
        self.assertEqual(p.scene.grid[54, 11, 30].state.id, T)
        self.assertEqual(p.scene.grid[6, 0, 6].state.id, S)

    def test_terrain_and_noise_are_local(self):
        s = Scene("test:terrain", [16, 16, 16], seed=400)
        mat = s.material("mix", [(S, 2), (D, 2)], scale=3, detail=0.28)
        s.terrain((0, 0, 0), (15, 8, 15), mat, octaves=4, island=True, scale=5, top=M)
        first = s.compile()
        self.assertEqual(export_template(first), export_template(s.compile()))
        s.block((4, 15, 4), T)
        other = s.compile()
        self.assertTrue(all(other.grid[p] == v for p, v in first.grid.items()))
        s.data["seed"] = 10
        self.assertNotEqual(first.grid, s.compile().grid)
        field = Scene("test:heights", [4, 6, 4])
        field.terrain((0, 0, 0), (1, 4, 1), S, heights=[[3, -1], [1, 2]], top=M, soil=D, depth=1)
        c = field.compile()
        self.assertEqual(c.grid[0, 3, 0].state.id, M)
        self.assertEqual(c.grid[0, 2, 0].state.id, D)
        self.assertEqual(c.grid[0, 1, 0].state.id, S)
        self.assertNotIn((1, 0, 0), c.grid)

    def test_masks_and_weather(self):
        s = Scene("test:material", [20, 10, 20], seed=146)
        s.group("core").box((2, 1, 2), (10, 5, 10), S, uid="box")
        s.block((1, 1, 5), "minecraft:water")
        s.marker("protected", "boss", (2, 1, 6))
        s.dress(
            (1, 1, 1),
            (11, 6, 11),
            [
                {"match": S, "near": {"block": "minecraft:water", "distance": 2}, "block": M},
                {"match": S, "corner": True, "block": T},
                {"match": S, "gradient": {"from": 1, "to": 2}, "block": D},
            ],
            uid="coat",
        )
        c = s.compile()
        self.assertEqual(c.grid[2, 1, 5].state.id, M)
        self.assertEqual(c.grid[2, 1, 6].state.id, S)
        self.assertEqual(c.grid[2, 1, 2].state.id, T)
        self.assertEqual(c.grid[5, 1, 2].state.id, D)
        self.assertEqual(c.grid[5, 2, 2].state.id, S)
        self.assertEqual(c.inspect((2, 1, 5))["generated_by"]["uid"], "core/@box")
        self.assertEqual(c.inspect((2, 1, 5))["node"]["uid"], "@coat")
        s.scatter((2, 5, 2), (10, 5, 10), "minecraft:poppy", faces=["up"], spacing=3, sky=True)
        s.weather((1, 1, 1), (11, 6, 11), {S: M}, intensity=1, erosion=0)
        c = s.compile()
        plants = [p for p, v in c.grid.items() if v.state.id == "minecraft:poppy"]
        self.assertTrue(plants)
        self.assertTrue(all(p[1] == 6 for p in plants))
        self.assertEqual(c.grid[4, 3, 4].state.id, S)
        self.assertEqual(c.grid[2, 1, 6].state.id, S)
        self.assertEqual(c.grid[2, 4, 4].state.id, M)
        self.assertEqual(export_template(c), export_template(s.compile()))

    def test_orientation_copy_mirror(self):
        for mirror in ("none", "x", "z"):
            for turns in range(4):
                pose = Pose().child((7, 6, 5), turns * 90, mirror)
                p = (-2, 3, 5)
                self.assertEqual(pose.inverse().point(pose.point(p)), p)
                state = parse("test:block[axis=x,east=true,facing=north,shape=inner_left]")
                self.assertEqual(pose.inverse().state(pose.state(state)), state)
        s = Scene("test:select", [14, 14, 14])
        s.block((2, 1, 2), "test:steps[facing=east,shape=outer_right]", uid="step")
        s.marker("patrol", "npc", (2, 1, 2), facing="east", path=[(2, 1, 2), (3, 1, 2)])
        s.select((2, 1, 2), (3, 3, 3)).copy("other", offset=(4, 0, 2), mirror="x")
        c = s.compile()
        self.assertEqual(str(c.grid[6, 1, 4].state), "test:steps[facing=west,shape=outer_left]")
        self.assertEqual(c.markers["other/patrol"]["world_path"][-1], (5, 1, 4))
        self.assertEqual(c.inspect((6, 1, 4))["generated_by"]["uid"], "@step")
