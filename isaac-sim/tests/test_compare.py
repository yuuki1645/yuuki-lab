"""Comparison contract and local bridge checks without Kit or hardware."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

SIM = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SIM), str(SIM.parent / "robot_description")]

from compare_sample import PhysicsClock, contact_summary, read_speeds, sample
from hub_link import MODEL, SOURCE
from isaac_hub_bridge import Bridge
from isaac_hub_play import comparison_config
from ver002_compare import EVENT, IDS, from_take, valid_sim
from workbench import Geometry


def real():
    joints = [dict(id=node, ch=i, status="ok", error=0, torque=1,
                   actual_deg=i-5, goal_deg=3., target_deg=7.) for i, node in enumerate(IDS)]
    feet = [dict(id=node, status="ok", error=0, foot_grams=[g]*4, foot_saturated_mask=0)
            for node, g in [(19, 250), (29, 750)]]
    return dict(seq=12, uptime_ms=150, joints=joints, feet=feet)


def simulated():
    v = np.zeros(3)
    clock = PhysicsClock()
    clock.step(1/60)
    return sample(clock, 51, [math.radians(i-5) for i in range(10)], [3.]*10,
                  [None]*10, [None]*10, None, v, np.array([1., 0., 0., 0.]), v, v, v,
                  {"base": "free"})


class ComparisonTest(unittest.TestCase):
    def test_same_pose(self):
        a = from_take(real(), 203, model=MODEL)
        b = simulated()
        self.assertTrue(valid_sim(b, 51))
        self.assertEqual(a["measured_ns"], 150000000)
        self.assertEqual(b["measured_ns"], 16666667)
        for x, y in zip(a["joints"], b["joints"], strict=True):
            for key in ("name", "id", "ch", "goal_deg"):
                self.assertEqual(x[key], y[key])
            self.assertAlmostEqual(x["actual_deg"], y["actual_deg"])
            self.assertEqual(x["target_deg"], 7.)
        self.assertEqual(a["feet"]["right"]["normal_n"], 9.80665)
        self.assertAlmostEqual(a["left_fraction"], .75)
        self.assertIsNone(b["total_normal_n"])

    def test_missing_not_zero(self):
        data = real()
        data["joints"][0]["torque"] = 0
        data["joints"][1]["status"] = "timeout"
        data["feet"][0]["foot_saturated_mask"] = 2
        a = from_take(data, 0, model=MODEL)
        self.assertIsNone(a["joints"][0]["goal_deg"])
        self.assertIsNone(a["joints"][1]["actual_deg"])
        self.assertIsNone(a["total_normal_n"])
        self.assertIsNone(a["left_fraction"])

    def test_layout(self):
        with self.assertRaises(ValueError):
            from_take(real(), 0, model="old")
        data = real()
        data["joints"].reverse()
        with self.assertRaises(ValueError):
            from_take(data, 0, model=MODEL)

    def test_contacts(self):
        pts = np.array([[1., 2., 0.], [3., 4., 0.]])
        feet = contact_summary([(4., pts, [1., 3.]), (0., [], [])])
        self.assertEqual(feet["left"]["cop_world_m"], [2.5, 3.5, 0.])
        self.assertIs(feet["right"]["contact"], False)
        self.assertIsNone(feet["right"]["cop_world_m"])
        self.assertIsNone(contact_summary(None)["right"]["contact"])

    def test_reset_and_pause(self):
        with patch("compare_sample.time.monotonic_ns", side_effect=[0, 10**9, 10**10, 11*10**9, 12*10**9, 13*10**9]):
            clock = PhysicsClock()
            clock.step(1.)
            self.assertEqual(clock.sample()[-1], 1.)
            clock.resume()
            clock.step(.5)
            self.assertEqual(clock.sample()[-1], .5)
            clock.reset()
            self.assertEqual(clock.sample()[:2], (1, 0))

    def test_config_and_dof_order(self):
        cfg = comparison_config(Mock(urdf=SOURCE, allow_self_collision=False), Geometry())
        self.assertEqual(cfg["urdf_effort_nm"], [4.9]*10)
        self.assertEqual(cfg["urdf_velocity_rad_s"], [6.3]*10)
        self.assertEqual((cfg["stiffness"], cfg["damping"]), (80., 2.))
        robot = Mock()
        robot.get_dof_velocities.return_value.numpy.return_value = np.array([[math.pi]*9+[0.]])
        self.assertEqual(read_speeds(robot, dict(enumerate(reversed(range(10))))), [0.]+[180.]*9)

    def test_bridge_only_for_valid_comparison(self):
        bridge = Bridge()
        send = Mock()
        socket = Mock()
        bridge.set_emitters(socket, send)
        msg = dict(op="joints", model=MODEL, revision=51, rad=[0.]*10, manual_deg=[3.]*10)
        bridge.on_isaac_line(json.dumps(msg))
        data = simulated()
        for invalid in (dict(data, revision=1), dict(data, model="old"), dict(data, joints=[]),
                        dict(data, real_time_factor=math.nan)):
            bridge.on_isaac_line(json.dumps(dict(msg, comparison=invalid)))
        bridge.on_isaac_line(json.dumps(dict(msg, comparison=data)))
        packets = [c.args[1] for c in socket.emit.call_args_list if c.args[0] == EVENT]
        self.assertEqual(len(packets), 1)
        self.assertIn("bridge_received_ns", packets[0])
        self.assertEqual(packets[0]["seq"], 1)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
