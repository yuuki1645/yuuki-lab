"""v20 host tests. No USB device is opened."""
import unittest
from test_ver002_usb import p, Clock, Session, encode_frame, snapshot
import ver002_usb_v20 as v


def sample(seq, req=0, mask=0, verified=v.ALL, age=10, targets=None):
    base = snapshot(seq, connected=12, raw=2048, torque=int(bool(mask)))[5:-2]
    if targets is None:
        targets = [2048]*10
    drive = v.DRIVE_STRUCT.pack(req, int(bool(mask)), mask, 0, 0, 255,
                                *(targets[i] if mask & (1 << i) else 65535 for i in range(10)))
    payload = bytes([20])+base[1:p.DRIVE_OFFSET]+drive+base[p.DRIVE_OFFSET+p.DRIVE_STRUCT.size:]
    timing = v.TIMING_STRUCT.pack(20, 42, seq, 48, 60, 2, 25000, 0xffffffff, verified, *([age]*10))
    return encode_frame(p.SNAPSHOT, payload) + encode_frame(v.TIMING, timing)


def hello20(req, enabled=False):
    caps = v.BASE_CAPS | (v.JOINT_CONTROL if enabled else 0)
    return encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20, caps, 0, 12, 10, 42, req, 123))


class V20(unittest.TestCase):
    def setup_session(self, enabled=True):
        self.clock = Clock()
        self.s = Session("fake", self.clock, control_enabled=True, use_v20=True)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        for b in hello20(req, enabled) + sample(1):
            self.s.feed(bytes([b]))
        self.arm = dict(op="arm", mask=513, confirmed=True)

    def test_monitor_and_permissions(self):
        self.setup_session(False)
        state = self.s.snapshot()
        self.assertEqual((state["protocol"], state["mode"], state["found"]), (20,"read_only",12))
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        self.assertIsNone(self.s.tick())
        self.setup_session()
        self.s.feed(sample(2,verified=31))
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        self.s.feed(sample(3,age=126))
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        self.s.feed(sample(4)[:-60])
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        self.assertIsNone(self.s.snapshot()["timing"])

    def test_delayed_arm_is_cancelled(self):
        self.setup_session()
        self.assertTrue(self.s.request_control("a", self.arm)["ok"])
        self.clock.now = 0.125
        self.assertEqual(self.s.tick(), v.control_frame(self.s.next_id,42,123,"stop"))
        self.assertIsNone(self.s.owner)

    def hold(self):
        self.setup_session()
        self.assertTrue(self.s.request_control("a", self.arm)["ok"])
        frame = self.s.tick()
        self.assertEqual(frame, v.control_frame(self.s.next_id,42,123,"arm",513))
        self.s.feed(sample(2,self.s.next_id,513))
        self.assertFalse(self.s.request_control("b", {"op":"lease"})["ok"])

    def test_batch_and_stop(self):
        self.hold()
        for op in ("plus","minus"):
            self.assertFalse(self.s.request_control("a",dict(op=op))["ok"])
        for item in (dict(ch=9,deg=90),dict(ch=1,deg=0),dict(ch=0,deg=5),dict(ch=9,deg=float("nan"))):
            self.assertFalse(self.s.request_control("a",dict(op="targets",joints=[dict(ch=0,deg=0),item]))["ok"])
            self.assertIsNone(self.s.control_queue)
        batch = dict(op="targets",joints=[dict(ch=0,deg=0),dict(ch=9,deg=-10)])
        self.assertTrue(self.s.request_control("a",batch)["ok"])
        self.assertEqual(self.s.tick()[2],v.TARGETS)
        self.assertTrue(self.s.request_control("a",dict(op="target",ch=9,deg=2))["ok"])
        self.s.release("a")
        stop = self.s.tick()
        self.assertEqual(stop,v.control_frame(self.s.next_id,42,123,"stop"))
        self.assertIsNone(self.s.tick())

    def test_lease_crc_and_disconnect(self):
        self.hold()
        bad = bytearray(sample(3))
        bad[15] ^= 1
        self.s.feed(bad)
        self.assertEqual(self.s.parser.crc_errors,1)
        self.clock.now = 0.65
        stop = self.s.tick()
        self.assertEqual(stop,v.control_frame(self.s.next_id,42,123,"stop"))
        self.s.connection(False)
        self.s.connection(True)
        self.assertIsNone(self.s.owner)
        self.assertIsNone(self.s.timing)
        self.assertEqual(self.s.tick()[2],p.HELLO_REQUEST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
