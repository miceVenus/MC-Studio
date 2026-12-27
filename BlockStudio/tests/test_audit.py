import tempfile
import unittest
from pathlib import Path

from blockstudio import StudioError, request
from blockstudio.common import load
from blockstudio.mcp import Workspace
from blockstudio.render import _render, browser_binary
from examples.audit_lab import run


class Integrated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "lab"
        run(self.root)

    def test_json_commands_mcp_and_enforcement(self):
        scene = str(self.root / "map.json")
        spec = load(self.root / "integrity.json")
        states = load(self.root / "states.json")
        results = request(
            [
                {
                    "command": "integrity",
                    "args": [scene, "-"],
                    "stdin": spec,
                    "options": {"limit": 2, "offset": 1, "enforce": True},
                },
                {"command": "states", "args": [scene, "-"], "stdin": states, "options": {"enforce": True}},
            ]
        )
        self.assertFalse(results["ok"])
        i, s = results["results"]
        self.assertEqual(i["error"]["code"], "integrity_failed")
        self.assertEqual(len(i["issues"]), 2)
        self.assertEqual(s["checks"], 6)
        self.assertTrue(s["ok"])
        self.assertNotIn("path", s["routes"][0])
        w = Workspace(self.root)
        m = w.call("audit_integrity", {"file": "map.json", "request": spec, "tag": "details"})
        self.assertEqual(m["failures"], 4)
        self.assertTrue(Path(m["files"]["viewer"]).is_file())
        self.assertEqual(
            w.call("audit_states", {"file": "map.json", "request": states})["revision"], s["revision"]
        )
        with self.assertRaises(StudioError):
            w.call("audit_integrity", {"file": "map.json", "tag": "details"})
        with self.assertRaises(StudioError):
            w.call("audit_states", {"file": "../map.json", "request": states})

    def test_interactive_pages(self):
        try:
            browser_binary()
        except StudioError:
            self.skipTest("No browser")

        def interaction(path, action):
            page = (self.root / path).read_text(encoding="utf8")
            code = (
                """<script>window.addEventListener("load",()=>{
            const node=id=>document.getElementById(id);
            const result=(()=>{"""
                + action
                + """})();
            const pre=document.createElement("pre");pre.id="report";pre.textContent=JSON.stringify(result);document.body.append(pre);
            })</script>"""
            )
            return _render(page.replace("</html>", code + "</html>"), {})

        got = interaction(
            "integrity/index.html",
            """
            node("kind").value="unsupported";node("kind").dispatchEvent(new Event("change"));
            node("search").value="fern";node("search").dispatchEvent(new Event("input"));
            node("canvas").click();
            return [node("list").children.length,node("details").textContent.includes("deck/@fern"),node("canvas").width];""",
        )
        self.assertEqual(got[:2], [1, True])
        self.assertGreaterEqual(got[2], 900)
        self.assertTrue(
            interaction(
                "structure/index.html",
                """
            node("left").lastChild.click();node("kind").value="spawner";node("kind").dispatchEvent(new Event("change"));
            return node("details").textContent.includes("lab:keeper");""",
            )
        )
        self.assertEqual(
            interaction("states/index.html", "return document.querySelectorAll('td.pass').length;"), 6
        )
        self.assertTrue(
            interaction("states/state-2.html", 'return document.documentElement.dataset.ready==="true";')
        )
