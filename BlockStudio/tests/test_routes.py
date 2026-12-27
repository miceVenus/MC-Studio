"""Offline regression. All navigation fixtures are hand-sized and independent of sibling projects."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Scene,
    StudioError,
    analyze,
    audit_routes,
    export_template,
    open_map,
    request,
    route_summary,
)
from blockstudio.common import load
from blockstudio.mcp import Workspace
from blockstudio.route_view import page

STONE = "minecraft:stone"
SUITE = {"from": "@arrival", "engine": "tiles", "routes": [{"id": "cross", "to": "@goal"}]}
CLOSE = [(6, 1, 2, 6, 1, 2)]


def detour(*, gate=True, length=12, origin=(-11, 65, -8)):
    # The crossing at Z=2 is optional, and the far passage at Z=14 is always open.
    s = Scene("test:detour", (13, 6, 3 + length), origin=origin)
    s.box((0, 0, 0), (12, 0, length + 2), STONE, uid="road")
    wall = s.group("wall", uid="wall")
    wall.box((6, 1, 0), (6, 3, length + 1), STONE, uid="barrier")
    if gate:
        wall.clear((6, 1, 2), (6, 2, 2))
    s.marker("start", "spawn", (4, 1, 2), uid="arrival")
    s.marker("end", "point", (8, 1, 2), uid="goal")
    return s


class Routes(unittest.TestCase):
    def test_detour_and_automatic_shortcut(self):
        c = detour().compile()
        result = audit_routes(c, SUITE, closed=CLOSE)
        row = result["routes"][0]
        self.assertTrue(result["passed"])
        self.assertEqual(row["steps"], 28)
        self.assertEqual((row["horizontal"], row["extra"], row["ratio"]), (4, 24, 7))
        self.assertEqual(row["alerts"][0]["code"], "detour")
        self.assertFalse(row["shortcut"]["verified"])
        self.assertEqual(row["shortcut"]["potential_saving"], 24)
        self.assertEqual(row["path"][0], [-7, 66, -6])
        self.assertEqual(row["path"][-1], [-3, 66, -6])
        self.assertNotIn("path", route_summary(result)["routes"][0])
        self.assertEqual(route_summary(result, full=True)["routes"][0], row)
        self.assertEqual(audit_routes(c, SUITE)["routes"][0]["steps"], 4)

    def test_changes_compare_real_geometry_and_scenario(self):
        a, b = detour().compile(), detour(gate=False).compile()
        policy = {"max_increase": 0, "max_growth_pct": 10, "max_steps": 10, "max_ratio": 1.5}
        spec = {**SUITE, "policy": policy}
        baseline = audit_routes(a, spec)
        self.assertEqual(baseline["pending_comparisons"], ["cross"])
        r = audit_routes(b, spec, baseline=baseline)
        self.assertFalse(r["passed"])
        row = r["routes"][0]
        self.assertEqual(
            {e["code"] for e in row["alerts"]},
            {"longer", "max_increase", "max_growth_pct", "max_steps", "max_ratio", "detour"},
        )
        change = row["change"]
        self.assertEqual((change["state"], change["delta"], change["percent"]), ("longer", 24, 600.0))
        self.assertEqual(change["first_break"]["world"], [-5, 66, -6])
        self.assertEqual(change["first_break"]["node"], "wall/@barrier")
        self.assertIsNotNone(change["diverge"])
        self.assertIsNotNone(change["rejoin"])
        down = audit_routes(a, spec, before=b)
        self.assertEqual(down["changes"], {"shorter": 1})
        self.assertTrue(down["passed"])
        self.assertEqual(down["routes"][0]["change"]["delta"], -24)
        sim = audit_routes(a, spec, before_closed=CLOSE)
        self.assertEqual(sim["routes"][0]["change"], down["routes"][0]["change"])
        back = audit_routes(a, spec, closed=CLOSE, baseline=baseline)
        hit = back["routes"][0]["change"]["first_break"]
        self.assertEqual(hit["reason"], "closed")
        self.assertEqual(hit["support"]["node"], "@road")

    def test_corridor_detection_lost_restored_budget_and_anchor_motion(self):
        c = detour().compile()
        spec = {**SUITE, "bounds": [0, 1, 0, 12, 2, 6]}
        old = audit_routes(c, spec)
        now = audit_routes(c, spec, baseline=old, closed=CLOSE)
        self.assertEqual(now["routes"][0]["reason"], "disconnected")
        self.assertEqual(now["changes"], {"lost": 1})
        self.assertEqual(audit_routes(c, spec, baseline=now)["changes"], {"restored": 1})
        self.assertEqual(audit_routes(c, spec, closed=CLOSE, baseline=now)["changes"], {"unreachable": 1})
        self.assertEqual(audit_routes(c, spec, baseline=old)["changes"], {"same": 1})
        short = audit_routes(c, {**spec, "limit": 1})
        self.assertEqual(short["routes"][0]["reason"], "budget")
        repeat = audit_routes(c, spec, baseline=short)
        self.assertEqual(repeat["changes"], {"inconclusive": 1})
        self.assertFalse(repeat["passed"])
        moved = audit_routes(detour(origin=(-20, 65, 9)).compile(), spec, baseline=old)
        self.assertEqual(moved["changes"], {"rerouted": 1})
        self.assertTrue(moved["routes"][0]["change"]["anchors_moved"])
        self.assertFalse(moved["routes"][0]["change"]["first_break"] is None)

    def test_rejects_mixing_profiles_and_bad_input(self):
        s = detour().compile()
        old = audit_routes(s, SUITE)
        for arg in (
            {"engine": "collision"},
            {"movement": "jump"},
            {"bounds": [0, 0, 0, 10, 1, 10]},
            {"entity": {"height": 2.7}},
            {"snap": 1},
            {"approach": "ordered"},
        ):
            with self.assertRaises(StudioError) as failure:
                audit_routes(s, {**SUITE, **arg}, baseline=old)
            self.assertEqual(failure.exception.code, "route_baseline")
        for arg in (
            {"engine": "bad"},
            {"policy": {"min_steps": 15, "max_steps": 8}},
            {"snap": 4},
            {"entity": {"width": 3}},
            {"from": "missing"},
            {"bounds": [0, 1, 0, 100, 100, 100]},
            {"routes": SUITE["routes"] * 2},
        ):
            with self.assertRaises(StudioError):
                audit_routes(s, {**SUITE, **arg})
        with self.assertRaises(StudioError):
            audit_routes(s, SUITE, before=s, baseline=old)
        old["routes"][0]["steps"] = 10
        with self.assertRaisesRegex(StudioError, "edited or truncated"):
            audit_routes(s, SUITE, baseline=old)

    def test_shared_search_order_does_not_change_result(self):
        scene = detour().compile()
        rows = [{"id": str(i), "to": [i, 1, 2]} for i in range(13)]
        rows += [
            {"id": "back", "to": [0, 1, 2], "reach": 1, "approach": "ordered"},
            {"id": "direct", "to": [0, 1, 2], "reach": 1},
        ]
        for limit in (1, 16, 10000):

            def audit(t, limit=limit):
                r = audit_routes(scene, {**SUITE, "limit": limit, "routes": t})
                return {i["id"]: i for i in r["routes"]}

            a = audit(rows)
            self.assertEqual(a, audit(rows[::-1]))
            for row in rows:
                self.assertEqual(a[row["id"]], audit([row])[row["id"]])
        self.assertEqual(a["back"]["path"][-1], [-11, 66, -7])
        self.assertEqual(a["back"]["steps"], 5)
        self.assertEqual(a["direct"]["steps"], 3)
        self.assertEqual(a["4"]["steps"], 0)

    def test_barriers_and_custom_foot_approach(self):
        s = Scene("test:shelf", (5, 4, 1))
        s.box((0, 0, 0), (4, 0, 0), STONE).block((2, 1, 0), "test:plant")
        s.block((4, 1, 0), "minecraft:chest")
        req = {"from": [0, 1, 0], "engine": "tiles", "routes": [{"id": "visit", "to": [4, 1, 0]}]}
        c = s.compile()
        self.assertEqual(audit_routes(c, req)["routes"][0]["reason"], "invalid_goal")
        self.assertFalse(audit_routes(c, {**req, "reach": 1})["passed"])
        r = audit_routes(c, {**req, "reach": 1, "tiles": {"passable": ["test:plant"]}})
        self.assertEqual(r["routes"][0]["path"][-1], [3, 1, 0])
        self.assertEqual(r["routes"][0]["steps"], 3)
        self.assertFalse(
            audit_routes(
                c, {**req, "reach": 1, "tiles": {"passable": ["test:plant"], "unsupported": [STONE]}}
            )["passed"]
        )

    def test_directional_stairs_headroom_and_jump(self):
        def match(block, roof=False, down=False, engine="tiles", movement="walk"):
            s = Scene("test:stair", (4, 6, 1))
            s.box((0, 0, 0), (3, 0, 0), STONE).box((2, 1, 0), (3, 1, 0), STONE).block((1, 1, 0), block)
            if roof:
                s.block((0, 3, 0), STONE)
            a, b = [0, 1, 0], [3, 2, 0]
            if down:
                a, b = b, a
            return audit_routes(
                s.compile(),
                {"from": a, "engine": engine, "movement": movement, "routes": [{"id": "s", "to": b}]},
            )

        for engine in ("tiles", "collision"):
            for down in (False, True):
                good = "minecraft:stone_stairs[facing=east,half=bottom]"
                args = {"engine": engine, "down": down}
                self.assertTrue(match(good, **args)["passed"])
                self.assertFalse(match("minecraft:stone_stairs[facing=west]", **args)["passed"])
                self.assertFalse(match(good, roof=True, **args)["passed"])
                self.assertFalse(match(STONE, **args)["passed"])
                self.assertTrue(match(STONE, movement="jump", **args)["passed"])

    def test_body_size_and_slab_collision(self):
        scene = detour().compile()
        req = {**SUITE, "engine": "collision"}
        row = audit_routes(scene, req)["routes"][0]
        self.assertEqual(row["steps"], 4)
        self.assertFalse(audit_routes(scene, {**req, "entity": {"width": 2.1, "support": "full"}})["passed"])
        s = Scene("test:slab", (5, 3, 1))
        s.box((0, 0, 0), (4, 0, 0), "minecraft:stone_slab[type=bottom]")
        goals = {"routes": [{"id": "stairs", "from": [0, 0.5, 0], "to": [4, 0.5, 0]}]}
        r = audit_routes(s.compile(), goals)
        self.assertEqual(r["routes"][0]["path"][-1], [4, 0.5, 0])
        self.assertEqual(audit_routes(s.compile(), goals, baseline=r)["changes"], {"same": 1})

    def test_embedded_routes_and_analysis_keep_reachability(self):
        s = detour().route("to", "@arrival", "@goal", policy={"max_steps": 3})
        c = s.compile()
        row = c.checks[-1]
        self.assertEqual(row["kind"], "route")
        self.assertFalse(row["passed"])
        self.assertTrue(row["reachable"])
        self.assertIn("route", [w["code"] for w in c.warnings])
        r = analyze(c, {"checks": [{"kind": "path", "from": "start", "to": "end", "max_steps": 3}]})[
            "checks"
        ][0]
        self.assertTrue(r["reachable"])
        self.assertFalse(r["pass"])
        self.assertEqual(r["steps"], 4)
        self.assertEqual(r["reason"], "route_budget")

    def test_json_cli_mcp_persistence_and_html_escape(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "source.json"
            detour().save(p)
            out = root / "review"
            suite = {
                **SUITE,
                "routes": [{"id": "danger", "title": "</script><script>boom()</script>", "to": "@goal"}],
            }
            cmd = {
                "command": "routes",
                "args": [str(p), "-"],
                "stdin": suite,
                "options": {"before_closed": [CLOSE[0]], "out": str(out)},
            }
            r = request(cmd)
            self.assertEqual(r["changes"], {"shorter": 1})
            self.assertTrue((out / "baseline.json").is_file())
            html = (out / "index.html").read_text(encoding="utf8")
            self.assertNotIn("</script><script>boom", html)
            self.assertNotIn("@@ROUTE", html)
            self.assertNotIn('src="http', html)
            self.assertIn("route-report/1", html)
            self.assertEqual(audit_routes(open_map(p), suite, baseline=out)["changes"], {"same": 1})
            self.assertEqual(r["revision"], load(out / "routes.json")["revision"])
            with self.assertRaises(StudioError):
                request(cmd)
            report = Workspace(root).call(
                "audit_routes",
                {
                    "file": p.name,
                    "request": suite,
                    "closed": [list(CLOSE[0])],
                    "baseline": "review",
                    "tag": "slow",
                },
            )
            self.assertEqual(report["changes"], {"longer": 1})
            check = request(
                {
                    "command": "routes",
                    "args": [str(p)],
                    "options": {"start": "start", "targets": ["end"], "engine": "tiles"},
                }
            )
            self.assertEqual(check["routes"][0]["steps"], 4)
            for option, code in (("--max-steps", "route_failed"), ("--max-increase", "route_baseline")):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "blockstudio",
                        "routes",
                        str(p),
                        "--from",
                        "start",
                        "--to",
                        "end",
                        option,
                        "2",
                        "--enforce",
                    ],
                    capture_output=True,
                    timeout=20,
                )
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(json.loads(proc.stdout)["error"]["code"], code)
            for bad in (
                {"file": "../other.json"},
                {"file": p.name, "tag": "../outside"},
                {"file": p.name, "before_markers": "fake.json"},
            ):
                with self.assertRaises(StudioError):
                    Workspace(root).call("audit_routes", {**bad, "request": suite})

    def test_native_import_and_no_path_viewer(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "s.nbt"
            p.write_bytes(export_template(detour().compile()))
            scene = open_map(p)
            spec = {"from": [4, 1, 2], "routes": [{"id": "bad", "to": [6, 1, 3]}]}
            r = audit_routes(scene, spec)
            self.assertEqual(r["routes"][0]["reason"], "invalid_goal")
            self.assertIn("route-report/1", page(scene, r))

    def test_viewer_interactions_with_lost_and_recovered_routes(self):
        from blockstudio.render import _render, browser_binary

        try:
            browser_binary()
        except StudioError:
            self.skipTest("Chrome, Edge or Chromium not installed")
        scene = detour().compile()
        spec = {
            **SUITE,
            "routes": [
                {"id": "open", "to": "@goal"},
                {"id": "lost", "to": "@goal", "bounds": [0, 0, 0, 10, 2, 5]},
                {"id": "bad", "to": [6, 1, 7]},
                {"id": "zero", "to": "@arrival"},
            ],
        }
        result = audit_routes(scene, spec, before=scene, closed=CLOSE)
        self.assertEqual(result["changes"], {"longer": 1, "lost": 1, "same": 1, "unreachable": 1})
        script = """<script>
        const el=id=>document.getElementById(id);
        const status=[document.documentElement.dataset.ready,el("total").textContent];
        el("iso").click();
        const mode=el("iso").getAttribute("aria-pressed");
        el("slice").value=1;el("slice").dispatchEvent(new Event("change"));
        el("plus").click();el("minus").click();
        el("map").dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight"}));
        const tooltip=el("tip").textContent;
        const section=el("context").textContent;
        el("keys").firstElementChild.click();
        el("old").click();el("now").click();
        el("fit").click();
        for(const target of ["lost","bad","zero","open"]){
          history.replaceState(null,"","#route="+target);window.dispatchEvent(new Event("hashchange"));
          status.push(el("total").textContent);
        }
        const dumped=document.createElement("pre");
        dumped.id="report";dumped.textContent=JSON.stringify({status,mode,tooltip,
          section,info:el("context").textContent,heights:el("distance").textContent,items:el("routes").options.length,loaded:el("map").toDataURL().length});
        document.body.append(dumped);
        </script>"""
        rendered = _render(page(scene, result).replace("</body>", script + "</body>"), {})
        # The viewer opens on the highest priority failure, before the longer but still passable route.
        self.assertEqual(rendered["status"], ["true", "不可达", "不可达", "不可达", "0", "28"])
        self.assertIn("第 0 步", rendered["tooltip"])
        self.assertIn("剖面", rendered["section"])
        self.assertIn("当前地表", rendered["info"])
        self.assertIn("上升 0 格", rendered["heights"])
        self.assertEqual(rendered["mode"], "true")
        self.assertEqual(rendered["items"], 4)
        self.assertGreater(rendered["loaded"], 2000)
