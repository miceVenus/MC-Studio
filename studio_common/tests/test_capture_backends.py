"""Backend selection must not change scene errors or frame interpretation."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio_common import browser, project


class CaptureBackends(unittest.TestCase):
    def test_fallback_only_for_launch(self):
        with (
            patch.dict(os.environ, MCSTUDIO_CAPTURE="auto"),
            patch.object(project, "choices", return_value=[{}]),
            patch.object(project, "node_request") as node,
            patch.object(project, "_python_capture", return_value="frame") as python,
        ):
            node.side_effect = project._BrowserUnavailable("missing npm package")
            self.assertEqual(project.run_js("world", "capture", {}), "frame")
            self.assertEqual(python.call_args.args[0]["browsers"], [{}])
            node.side_effect = project.StudioError("broken scene")
            with self.assertRaisesRegex(project.StudioError, "broken scene"):
                project.run_js("world", "capture", {})
            python.assert_called_once()
            os.environ["MCSTUDIO_CAPTURE"] = "node"
            node.side_effect = project._BrowserUnavailable("cannot launch")
            with self.assertRaisesRegex(project.StudioError, "cannot launch"):
                project.run_js("vfx", "capture", {})
            python.assert_called_once()
            os.environ["MCSTUDIO_CAPTURE"] = "python"
            node.reset_mock()
            self.assertEqual(project.run_js("vfx", "capture", {}), "frame")
            node.assert_not_called()

    def test_override_and_bundled_runtime(self):
        with patch.dict(os.environ, MCSTUDIO_BROWSER="no-such-browser", ENTITYSTUDIO_BROWSER=__file__):
            self.assertEqual(
                browser.choices(entity=True), [{"executable_path": str(Path(__file__).resolve())}]
            )
            with self.assertRaisesRegex(ValueError, "MCSTUDIO_BROWSER"):
                browser.choices()
        with (
            patch.object(project.shutil, "which", return_value=None),
            patch.object(project, "find_spec", return_value=None),
        ):
            self.assertIsNone(project.node_binary())

    @unittest.skipUnless(os.getenv("STUDIO_TEST_BROWSER") == "1", "optional browser test")
    def test_python_only_comparison_and_probe(self):
        from VFXStudio import Project as Effects
        from WorldStudio import Project as Terrain

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, MCSTUDIO_CAPTURE="python"),
            patch.object(project.shutil, "which", return_value=None),
        ):
            self.assertTrue(Path(project.node_binary()).is_file())
            for cls, kwargs in ((Effects, {"ticks": [1, 2]}), (Terrain, {})):
                scene = cls.example()
                image = Path(tmp) / (scene.studio + ".png")
                report = scene.render(image, reference=scene, width=320, height=220, **kwargs)
                self.assertEqual(report["pixels"]["change"]["changedPixels"], 0)
                single = image.with_name("single-" + image.name)
                scene.render(single, width=320, height=220)
                self.assertTrue(scene.probe(single, [113, 83]))
