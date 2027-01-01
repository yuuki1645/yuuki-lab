import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_ver002_v20 import Clock, Session, hello20, sample, p, encode_frame
from private_storage import PRIVATE, Roots
import ver002_imu as imu
from ver002_archive import publish, verify
from ver002_take import Take
from ver002_usb_v20 import decode_snapshot, SNAP_SIZE


def batch(n, acc=(0, 0, 8192), gyro=(0, 0, 0), mask=15, boot=42, start=0):
    items = []
    for i in range(4):
        items.extend(((start + (4*n+i)*10000) & 0xffffffff, *acc, *gyro))
    return imu.BATCH.pack(boot, n, 0, *items, 20, mask, 1, 0)


class WaistTest(unittest.TestCase):
    def setUp(self):
        self.w = imu.Waist()

    def test_tether_start_roll_and_pitch(self):
        for axis, angle in (("pitch_deg", 55), ("roll_deg", -28)):
            x = round(8192*math.sin(math.radians(angle)))
            z = round(8192*math.cos(math.radians(angle)))
            acc = (-x, 0, z) if axis == "pitch_deg" else (0, x, z)
            row = imu.Waist().ingest(batch(0, acc), 42, 0)[-1]
            self.assertAlmostEqual(row[axis], angle, places=2)
            self.assertAlmostEqual(math.hypot(*row["orientation_wxyz"]), 1)
            self.assertAlmostEqual(row["projected_gravity"][2], -z/8192, places=3)

    def test_mount_static_bias_and_persistence(self):
        w = self.w
        def hold(start, a):
            for n in range(start, start+25):
                w.ingest(batch(n, a, (20, -20, 10)), 42, n*.04)
        hold(0, (8192, 0, 0))
        w.apply("gyro", w.prepare("gyro", 1))
        hold(25, (8192, 0, 0))
        w.apply("level", w.prepare("level", 2))
        hold(50, (7094, -4096, 0))
        cal = w.prepare("forward", 3)
        with TemporaryDirectory() as d:
            f = Path(d)/"imu.json"
            f.write_text(json.dumps(cal))
            loaded, err = imu.load(f)
            self.assertIsNone(err)
            f.write_text('{"matrix":[]}')
            self.assertTrue(imu.load(f)[1])
        w.apply("forward", loaded)
        hold(75, (7094, -4096, 0))
        self.assertAlmostEqual(w.last["pitch_deg"], 30, places=2)
        self.assertAlmostEqual(w.last["roll_deg"], 0)
        self.assertLess(math.hypot(*w.last["gyro_rad_s"]), 1e-6)
        self.assertEqual(w.prepare("clear", 4), imu.defaults())

    def test_relative_yaw_wrap_and_motion(self):
        for n in range(26):
            self.w.ingest(batch(n, gyro=(0, 0, 1475), start=0xffff0000), 42, n*.04)
        self.assertAlmostEqual(self.w.last["yaw_deg"], 92.73, delta=.1)
        with self.assertRaises(ValueError):
            self.w.prepare("gyro", 1.04)
        self.w.apply("yaw", self.w.prepare("yaw", 1.04))
        self.w.ingest(batch(26, start=0xffff0000), 42, 1.04)
        self.assertAlmostEqual(self.w.last["yaw_deg"], 0)
        with self.assertRaises(ValueError):
            self.w.prepare("level", 1.5)

    def test_usb_isolation_and_recovery(self):
        clock = Clock()
        s = Session("fake", clock, control_enabled=True)
        s.connection(True)
        req = p.REQUEST_STRUCT.unpack(s.tick()[5:-2])[1]
        s.feed(hello20(req, protective=True)+sample(1))
        def frame(*args, **kwargs):
            return encode_frame(imu.FRAME, batch(*args, **kwargs))
        bad = bytearray(frame(1))
        bad[-1] ^= 1
        s.feed(bad+frame(2, boot=31))
        self.assertIsNone(s.snapshot()["imu"])
        for b in frame(2)+frame(2)+frame(1)+sample(2):
            s.feed(bytes([b]))
        self.assertEqual(len(s.waist.history), 4)
        self.assertTrue(s.snapshot()["imu"]["valid"])
        s.feed(frame(4, mask=0))
        self.assertFalse(s.snapshot()["imu"]["valid"])
        self.assertEqual(s.waist.gaps, 1)
        self.assertEqual(s.sample["seq"], 2)
        self.assertTrue(s.request_control("owner", dict(op="arm", mask=1))["ok"])
        s.feed(frame(5))
        clock.now += .26
        self.assertEqual(s.snapshot()["imu"]["issue"], "stale")
        s.connection(False)
        self.assertIsNone(s.snapshot()["imu"])

    def test_optional_archive(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            (base/"Dropbox").mkdir()
            roots = Roots(base/"SSD", base/"Dropbox"/PRIVATE)
            t = Take(roots, boot_id=42, git_commit=None, firmware=None, controls={})
            t.snapshot(decode_snapshot(sample(1)[5:5+SNAP_SIZE]))
            for row in self.w.ingest(batch(1), 42, 0):
                t.append("imu", row)
            folder = t.finish("USB_DISCONNECT")
            self.assertEqual(publish(roots, folder), "copied_to_folder")
            copied = roots.dropbox / folder.relative_to(roots.local)
            self.assertEqual(verify(copied), verify(folder))
            self.assertEqual(len((copied/"imu.jsonl").read_text().splitlines()), 4)
            (copied/"imu.jsonl").write_text("broken")
            with self.assertRaises(ValueError):
                verify(copied)
