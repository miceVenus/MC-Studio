import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from propstudio import Project
from propstudio.editor import Session, html, make_server
from propstudio.examples import chocolate, cover, furniture
from studio_common.browser import choices, launch


class EditorSession(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "家具.json"
        self.project = furniture()
        self.project.save(self.path)

    def http(self):
        server = make_server(self.path)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 10)
        self.addCleanup(server.shutdown)
        return server

    def test_html_data_tags(self):
        self.project.document["name"] = '</script><img src="https://invalid.example">'
        text = html(self.project)
        self.assertNotIn(self.project.document["name"], text)
        self.assertIn("MIT License", text)
        self.assertIn("data:image/png;base64,", text)
        self.assertNotIn("@SCRIPT@", text)

    def test_stale_save_rejected(self):
        original = self.project.revision
        session = Session(self.path)
        self.project.document["name"] = "Parlour A"
        request = {"action": "save", "source": self.project.document, "expected": original}
        self.assertTrue(session.command(request)["saved"])
        self.project.document["name"] = "Parlour B"
        with self.assertRaisesRegex(ValueError, "conflict"):
            session.command(request)
        self.assertEqual(Project.read(self.path).document["name"], "Parlour A")
        request["source"]["blocks"]["velvet_chair"]["outline"] = []
        with self.assertRaisesRegex(ValueError, "empty outline"):
            session.command(request)

    def test_loopback_contract(self):
        server = self.http()
        with urllib.request.urlopen(server.url, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("no-store", response.headers["Cache-Control"])
        body = json.dumps({"action": "validate", "source": self.project.document}).encode()
        headers = {"Content-Type": "application/json", "Origin": "http://" + server.host}
        for replacements in ({"Host": "invalid.local"}, {"Origin": "null"}):
            req = urllib.request.Request(server.url, body, {**headers, **replacements})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
        with urllib.request.urlopen(urllib.request.Request(server.url, body, headers), timeout=5) as res:
            self.assertTrue(json.load(res)["ok"])

    @unittest.skipUnless(os.environ.get("STUDIO_TEST_BROWSER"), "Set STUDIO_TEST_BROWSER=1 for Chromium")
    def test_edit_and_capture(self):
        from playwright.sync_api import sync_playwright

        server = self.http()
        with sync_playwright() as driver:
            browser = launch(driver, choices(), [])
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(server.url)
            page.evaluate("propstudio.ready()")

            def snapshot():
                page.evaluate("propstudio.ready()")
                return page.evaluate("propstudio.snapshot()")

            page.click('[data-mode="collision"]')
            before = snapshot()
            self.assertEqual(before["key"], "velvet_chair")
            self.assertEqual(len(before["handles"]), 7)
            point = next(p for p in before["handles"] if p["k"] == 4)
            preview = page.locator("#overlay").bounding_box()
            x, y = preview["x"] + point["x"], preview["y"] + point["y"]
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x, y - 28, steps=6)
            page.mouse.up()
            after = snapshot()
            self.assertGreater(after["doc"]["blocks"]["velvet_chair"]["collision"][0][4], 9.5)
            page.click('[data-act="undo"]')
            self.assertEqual(snapshot()["doc"], before["doc"])
            page.click('[data-act="redo"]')
            self.assertEqual(snapshot()["doc"], after["doc"])
            page.click('[data-act="undo"]')
            page.select_option('[data-state="facing"]', "west")
            page.select_option("#editScope", "state")
            page.fill('[aria-label="终点 Y"]', "10.25")
            page.locator('[aria-label="终点 Y"]').blur()
            candidate = snapshot()["doc"]["blocks"]["velvet_chair"]
            self.assertEqual(candidate["variants"][0]["when"], {"facing": "west"})
            self.assertEqual(candidate["variants"][0]["collision"][0][4], 10.25)
            self.assertEqual(candidate["collision"][0][4], 9.5)
            page.click("#save")
            page.wait_for_selector("#dirty:empty", state="attached")
            saved = Project.read(self.path)
            self.assertEqual(saved.document["blocks"]["velvet_chair"], candidate)
            page.reload()
            page.evaluate("propstudio.ready()")
            page.click('[data-mode="collision"]')
            page.select_option('[data-state="facing"]', "west")
            self.assertEqual(page.input_value('[aria-label="终点 Y"]'), "10.25")
            page.click('[data-act="duplicate"]')
            page.click('[data-act="mirror"]')
            page.click("#dialog .primary")
            page.click('[data-act="remove"]')
            page.click('[data-key="carriage_lamp"]')
            page.select_option('[data-state="lit"]', "false")
            self.assertEqual(snapshot()["state"]["lit"], "false")
            page.click('[data-mode="model"]')
            page.click('[data-tab="block"]')
            page.click('[data-act="new"]')
            page.select_option('[name="kind"]', "family")
            page.fill('[name="name"]', "nougat")
            page.click("#dialog .primary")
            self.assertEqual(len(snapshot()["doc"]["families"]["nougat"]["forms"]), 9)
            page.click('[data-act="family"]')
            page.check('input[name="form_button"]')
            page.click("#dialog .primary")
            self.assertEqual(len(snapshot()["doc"]["families"]["nougat"]["forms"]), 10)
            page.click('[data-act="check"]')
            page.wait_for_selector("#dialog .good")
            page.click("#dialog [data-act=cancel]")
            for width, height in [(1440, 900), (1024, 720), (840, 670), (430, 900)]:
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("propstudio.ready()")
                self.assertLessEqual(page.evaluate("document.body.scrollWidth"), width)
            fixture = self.root / "offline.html"
            fixture.write_text(html(chocolate()), encoding="utf8")
            page.goto(fixture.as_uri())
            details = page.evaluate(
                "propstudio.frame({key:'milk_chocolate_door',state:{open:'true'},layers:['model','outline']})"
            )
            self.assertEqual(details["state"]["open"], "true")
            shutter = self.root / "cover.html"
            shutter.write_text(html(cover()), encoding="utf8")
            page.goto(shutter.as_uri())
            for tick, expected in [(7, "true"), (6, "false")]:
                view = page.evaluate(
                    "tick => propstudio.frame({key:'brass_shutter',tick,editor:true,layers:['collision']})",
                    tick,
                )
                self.assertEqual(view["state"]["open"], expected)
            page.select_option('[data-state="open"]', "true")
            self.assertEqual(snapshot()["tick"], 10)
            self.assertFalse(errors)
            browser.close()
