"""Exercise animated props with just PropStudio and the shared layer on the import path."""

import subprocess
import sys
import unittest
from pathlib import Path

from studio_common import rig


class SharedRigTests(unittest.TestCase):
    def test_chain_scale_and_interpolation(self):
        bones = [
            dict(name="base", parent=None, pivot=[1, 0, 0], rotate=[0, 90, 0]),
            dict(name="socket", parent="base", pivot=[0, 0, 1], rotate=[0, 0, 0]),
        ]
        frames = [[0, 0, 0, 0, 0, 0, 0], [4, 0, 0, 4, 0, 0, 0]]

        def sample(name):
            if name == "base":
                return [0] * 6 + [1, 1, 2]
            return rig.interpolate(frames, 1, "linear")

        world = rig.forward(bones, sample)
        self.assertAlmostEqual(world["socket"][0][0], 5)
        self.assertEqual(rig.forward(bones, sample, only="socket"), world)
        self.assertAlmostEqual(rig.interpolate(frames, 1)[2], 0.625)

    def test_prop_does_not_import_other_studios_for_local_authoring(self):
        # Use a fresh interpreter so earlier tests cannot leave imported dependencies behind.
        root = Path(__file__).resolve().parents[2]
        code = """
import sys
sys.path.insert(0, 'PropStudio')
for name in ('blockstudio','entitystudio','mcstudio'):
    sys.modules[name]=None
from propstudio.cli import run, parser
from propstudio.validation import PropError
from tempfile import TemporaryDirectory
from pathlib import Path
with TemporaryDirectory() as tmp:
    source=str(Path(tmp)/'drawer.json')
    for args in [['init',source,'--preset','drawer'], ['validate',source,'--strict'],
                 ['probe',source,'--block','walnut_drawer','--ticks','0','3','8']]:
        assert run(parser().parse_args(args))['ok']
    try:
        run(parser().parse_args(['catalog',source,'-o',str(Path(tmp)/'catalog.json')]))
    except PropError as exc:
        assert 'BlockStudio' in str(exc)
    else:
        raise AssertionError('Expected missing catalog dependency')
"""
        subprocess.run([sys.executable, "-B", "-c", code], cwd=root, check=True, timeout=30)
