"""Sim comparison is read-only and works without an active recording."""
import threading
import unittest
from unittest.mock import patch

from test_ver002_v20 import Session, Clock, hello20, p, sample
from sim_client import Mirror, live_feet

T = 5_000_000_000


def foot(node, grams):
    return dict(id=node, status="ok", error=0, foot_grams=[grams]*4, foot_saturated_mask=0)


class LiveFeetTest(unittest.TestCase):
    def setUp(self):
        self.feet = [foot(19, 750), foot(29, 500)]
        self.history = [(3, T-150_000_000, self.feet), (4, T+1, [foot(19, 0), foot(29, 0)])]
        self.packet = dict(sync_mode="follow", base=dict(position_m=[0,0,.75], orientation_wxyz=[1,0,0,0]),
                           feet={side: dict(normal_n=2.5*9.80665) for side in ("left", "right")})

    def read(self, now=T, mode="follow", state="ready"):
        return live_feet(self.history, self.packet, T, now, mode, dict(state=state))

    def test_previous_sweep_and_units(self):
        row = self.read()
        self.assertEqual((row["real_seq"], row["lag_ms"]), (3, 150))
        self.assertEqual((row["left"], row["right"], row["total"]), (2, 3, 5))
        self.assertAlmostEqual(row["sim_total"], 5)
        self.assertAlmostEqual(row["left_diff"], -.5)
        self.assertAlmostEqual(row["left_pct_diff"], -10)

    def test_expiration_and_missing(self):
        self.assertEqual(self.read(T-1), dict(status="outside_window"))
        self.assertEqual(self.read(T+500_000_001), dict(status="stale_sim"))
        self.history[0] = (3, T-150_000_001, self.feet)
        self.assertEqual(self.read(), dict(status="no_recent_usb"))

    def test_saturation_missing_and_zero(self):
        self.feet[0]["foot_saturated_mask"] = 1
        self.packet["feet"]["left"]["normal_n"] = None
        row = self.read()
        self.assertEqual(row["left"], 2)
        for key in ("right", "sim_left", "total", "sim_total", "total_diff", "left_pct_diff"):
            self.assertIsNone(row[key])
        self.feet[:] = [foot(19, 0), foot(29, 0)]
        self.assertEqual(self.read()["total"], 0)
        self.assertIsNone(self.read()["left_pct"])

    def test_only_follow_is_comparable(self):
        for row in (self.read(mode="standby"), self.read(state="no_sample")):
            self.assertEqual(row["status"], "reference")
            self.assertIsNone(row["right_diff"])
        self.packet["pose_held"] = True
        self.assertEqual(self.read(), dict(status="held"))
        self.packet["pose_held"] = False
        self.packet["base"]["position_m"][2] = .2
        self.assertEqual(self.read(), dict(status="fallen"))

    def test_usb_and_mirror_isolation(self):
        s = Session("fake", Clock(), control_enabled=True)
        s.connection(True)
        req = p.REQUEST_STRUCT.unpack(s.tick()[5:-2])[1]
        s.feed(hello20(req))
        with patch("time.monotonic_ns", return_value=T):
            s.feed(sample(1))
            m = Mirror("local", True, None, threading.Event())
            m.info = dict(state="ready")
            m.latest, m.live_epoch, m.aligned_ns = self.packet, s.epoch, T
            data = m.status(s.epoch, s.live_feet)["feet"]
            self.assertEqual(data["left"], .306)
            self.assertIsNone(data["right"])
            self.assertEqual(m.status(s.epoch+1, s.live_feet)["feet"], dict(status="waiting"))
            m.select("off")
            self.assertNotIn("feet", m.status(s.epoch, s.live_feet))
            s.connection(False)
            self.assertFalse(s.live_feet)
