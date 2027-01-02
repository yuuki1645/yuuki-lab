"""Aligned UI projection must not mutate control, hide missing values, or clip loads."""
import copy
import unittest

from test_ver002_live_feet import foot, T
from sim_client import live_feet, live_comparison
from ver002_compare import IDS


class LiveComparisonTest(unittest.TestCase):
    def setUp(self):
        self.real = [foot(19, 100), foot(29, 200)]
        self.real[0]["foot_grams"] = [100, 200, 300, 400]   # TL TR BR BL
        self.nodes = [dict(id=id, status="ok", error=0, delta_deg=i, goal_deg=i+1,
                           torque=1, volt=12, amp=.1) for i,id in enumerate(IDS)]
        self.packet = dict(seq=42, revision=3, sync_mode="follow",
                           base=dict(position_m=[0,0,.75],orientation_wxyz=[1,0,0,0]),
                           joints=[dict(id=id, actual_deg=i+.5, goal_deg=i+1) for i,id in enumerate(IDS)],
                           feet={side: dict(normal_n=40., corner_normal_n={
                               "top_left": 40., "top_right": 0., "bottom_left": 0., "bottom_right": 0.})
                               for side in ("left", "right")})
        self.history = [(7, T-50_000_000, self.real, self.nodes),
                        (8, T+1, self.real, self.nodes)]

    def project(self, now=T, mode="follow"):
        f = live_feet(self.history, self.packet, T, now, mode, dict(state="ready"))
        return live_comparison(self.history, self.packet, T, now, f, 1, 2)

    def test_aligned_joint_and_sole(self):
        before = copy.deepcopy((self.history, self.packet))
        x = self.project()
        self.assertEqual((x["real_seq"], x["sim_seq"], x["lag_ms"]), (7,42,50))
        self.assertEqual(x["joints"][5]["real_deg"], 5)
        self.assertEqual(x["joints"][5]["sim_deg"], 5.5)
        self.assertEqual(x["soles"]["right"]["real"]["corners"]["bottom_left"]["force_kg"], .4)
        self.assertEqual(x["soles"]["right"]["real"]["corners"]["bottom_right"]["force_kg"], .3)
        self.assertEqual(x["soles"]["left"]["real"]["force_kg"], .8)
        self.assertAlmostEqual(x["soles"]["left"]["sim"]["force_kg"], 40/9.80665)
        self.assertEqual(before, (self.history, self.packet))

    def test_missing_held_stale_old_peer(self):
        self.nodes[0]["status"] = "timeout"
        self.real[0]["foot_saturated_mask"] = 4
        del self.packet["feet"]["left"]["corner_normal_n"]
        x = self.project()
        self.assertIsNone(x["joints"][0]["real_deg"])
        self.assertIsNone(x["joints"][0]["real_goal_deg"])
        self.assertTrue(x["soles"]["right"]["real"]["corners"]["bottom_right"]["saturated"])
        self.assertIsNone(x["soles"]["left"]["sim"])
        self.assertEqual(self.project(mode="standby")["status"], "reference")
        self.assertIsNone(self.project(T+500_000_001))
        self.packet["pose_held"] = True
        self.assertIsNone(self.project())


if __name__ == "__main__":
    unittest.main()
