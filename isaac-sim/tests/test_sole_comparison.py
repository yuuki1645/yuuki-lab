"""Pure geometry/PhysX sample projection tests, no Kit or web dependencies."""
import math
from pathlib import Path
import sys
import unittest

import numpy as np

SIM = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SIM), str(SIM.parent / "robot_description")]
from compare_sample import contact_summary, sole_loads
from ver002_compare import valid_corner_loads
from workbench import Geometry


class SoleComparisonTest(unittest.TestCase):
    def test_center_and_unclipped_corner(self):
        sole = np.eye(4)
        center = sole_loads(40., [0, 0, 0], sole)
        self.assertEqual(set(center.values()), {10.})
        corner = sole_loads(40., [.15, .085, 0], sole)
        self.assertAlmostEqual(corner["top_left"], 40.)
        self.assertAlmostEqual(sum(corner.values()), 40.)
        self.assertGreater(corner["top_left"] / 9.80665, 2.)

    def test_moments(self):
        for x in np.linspace(-.15, .15, 11):
            for y in np.linspace(-.085, .085, 11):
                forces = sole_loads(50., [x, y, 0.], np.eye(4))
                self.assertIsNotNone(forces, (x,y))
                self.assertAlmostEqual(sum(forces.values()), 50., places=5)
                self.assertAlmostEqual(sum((1 if k.startswith("top") else -1)*.15*v for k,v in forces.items()), x*50, places=5)
                self.assertAlmostEqual(sum((1 if k.endswith("left") else -1)*.085*v for k,v in forces.items()), y*50, places=5)

    def test_tilt_and_mirrored_urdf(self):
        g = Geometry()
        neutral, _ = g.frames([0.] * 10)
        for sole in g.sole_frames(neutral):
            np.testing.assert_allclose(sole[:3,:3], np.eye(3), atol=1e-6)
        frames, _ = g.frames([.03]*10, xyz=[.2,.1,.7], wxyz=[math.cos(.3), 0, 0, math.sin(.3)])
        for sole in g.sole_frames(frames):
            cop = (sole @ np.array([.15,-.085,0,1]))[:3]
            f = sole_loads(20., cop, sole)
            self.assertAlmostEqual(f["top_right"], 20., places=5)
            self.assertAlmostEqual(sum(f.values()), 20., places=5)

    def test_missing_outside_and_zero(self):
        self.assertIsNone(sole_loads(5., [.17,0,0], np.eye(4)))
        self.assertIsNone(sole_loads(5., None, np.eye(4)))
        self.assertEqual(sum(sole_loads(0., None, np.eye(4)).values()), 0)
        self.assertIsNone(contact_summary(None)["left"]["normal_n"])
        feet = contact_summary([(0., [], []), (10., [[.05,0,0]], [10.])], [np.eye(4)]*2)
        self.assertEqual(sum(valid_corner_loads(feet["left"]).values()), 0)
        self.assertAlmostEqual(sum(valid_corner_loads(feet["right"]).values()), 10)
        self.assertIsNone(valid_corner_loads({"normal_n": 10}))
        feet["right"]["corner_normal_n"]["top_left"] = -1
        self.assertIsNone(valid_corner_loads(feet["right"]))


if __name__ == "__main__":
    unittest.main()
