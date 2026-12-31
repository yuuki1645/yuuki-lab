"""Run from the repo root with the bridge dependencies and NumPy."""
import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SIM), str(SIM.parent / "robot_description")]

import json
import math
import unittest
from xml.etree import ElementTree as ET

import numpy as np

from centered_model import CLEARANCE, SOURCE, transform
from hub_link import LIMITS, MODEL, joint_names
from isaac_hub_bridge import Bridge
from isaac_hub_play import _configure, _dof_index


class CenteredTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.bridge = Bridge()
        self.bridge.set_emitters(None, self.sent.append)
        self.frame = dict(op="joints", model=MODEL, rad=[0.0] * 10)
        self.bridge.on_isaac_line(json.dumps(self.frame))

    def test_all_joints(self):
        for ch, (lo, hi) in enumerate(LIMITS):
            for deg in (lo, hi):
                self.bridge.on_hub_cmd(dict(op="joint", model=MODEL, ch=ch, deg=deg))
                rad = self.sent[-1]["rad"]
                self.assertEqual(rad, [math.radians(deg) if i == ch else 0 for i in range(10)])
                self.bridge.on_isaac_line(json.dumps(dict(self.frame, rad=rad)))
                self.assertAlmostEqual(self.bridge.snapshot()["frame"]["corr"][ch], deg)
                self.bridge.on_hub_cmd(dict(op="home", model=MODEL))
                self.assertEqual(self.sent[-1]["rad"], [0] * 10)

    def test_reject(self):
        for ch, (lo, hi) in enumerate(LIMITS):
            for deg in (lo - 1, hi + 1, math.nan, math.inf, None, "0"):
                self.bridge.on_hub_cmd(dict(op="joint", model=MODEL, ch=ch, deg=deg))
        for ch in (-1, 10, True, "0"):
            self.bridge.on_hub_cmd(dict(op="joint", model=MODEL, ch=ch, deg=0))
        self.bridge.on_hub_cmd(dict(op="joint", ch=0, deg=5))
        self.bridge.on_hub_cmd(dict(op="joint", model="stale_model", ch=0, deg=5))
        for extra in [dict(model=None), dict(model="stale_model"), dict(drive="heel"), dict(drive="walk")]:
            self.bridge.on_isaac_line(json.dumps(dict(self.frame, **extra)))
            self.bridge.on_hub_cmd(dict(op="home", model=MODEL))
        self.bridge.mark_isaac(False)
        self.bridge.on_hub_cmd(dict(op="home", model=MODEL))
        self.assertFalse(self.sent)

    def test_urdf(self):
        model = _configure()
        self.assertAlmostEqual(model.spawn_z_m - CLEARANCE, 0.7684, places=4)
        self.assertEqual(len(ET.parse(model.urdf).findall("link/visual/geometry/mesh")), 11)
        names = joint_names()[::-1]
        self.assertEqual(list(_dof_index(names).values()), list(range(9, -1, -1)))
        with self.assertRaises(ValueError):
            _dof_index(names[:-1])

    def test_axes_in_pelvis_frame(self):
        frames = {"base_link": np.eye(4)}
        for j in ET.parse(SOURCE).findall("joint"):
            pose = frames[j.find("parent").get("link")] @ transform(j)
            frames[j.find("child").get("link")] = pose
            axis = pose[:3, :3] @ np.fromstring(j.find("axis").get("xyz"), sep=" ")
            name = j.get("name")
            expected = [0, 1, 0] if name.endswith("pitch") else [1 if name.startswith("left") else -1, 0, 0]
            np.testing.assert_allclose(axis, expected, atol=2e-6)


if __name__ == "__main__":
    unittest.main()
