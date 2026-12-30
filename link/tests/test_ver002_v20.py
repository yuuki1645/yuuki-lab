"""v20 host tests. No USB device is opened."""
import unittest
from test_ver002_usb import p, Clock, Session, encode_frame, snapshot
import ver002_usb_v20 as v


def sample(seq, req=0, mask=0, age=10, targets=None):
    base = snapshot(seq, connected=12, raw=2048, torque=int(bool(mask)))[5:-2]
    if targets is None:
        targets = [2048]*10
    drive = v.DRIVE_STRUCT.pack(req, int(bool(mask)), mask, 0, 0, 255,
                                *(targets[i] if mask & (1 << i) else 65535 for i in range(10)))
    payload = bytes([20])+base[1:p.DRIVE_OFFSET]+drive+base[p.DRIVE_OFFSET+p.DRIVE_STRUCT.size:]
    timing = v.TIMING_STRUCT.pack(20, 42, seq, 48, 60, 2, 25000, 0xffffffff, 0, *([age]*10))
    return encode_frame(p.SNAPSHOT, payload) + encode_frame(v.TIMING, timing)


def hello20(req, enabled=True):
    caps = v.BASE_CAPS | (v.JOINT_CONTROL | v.UNIFIED_CONTROL if enabled else 0)
    return encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20, caps, 0, 12, 10, 42, req, 123))


class V20(unittest.TestCase):
    def setup_session(self, enabled=True):
        self.clock = Clock()
        self.s = Session("fake", self.clock, control_enabled=True)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        for b in hello20(req, enabled) + sample(1):
            self.s.feed(bytes([b]))
        self.arm = dict(op="arm", mask=513)

    def test_old_firmware_never_arms(self):
        self.setup_session(False)
        self.assertIn("更新", self.s.error)
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        for version in (19, 20):
            self.s.connection(True)
            req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
            if version == 19:
                frame = encode_frame(p.ACK, p.ACK_STRUCT.pack(19,p.HELLO_REQUEST,1,42,req))
            else:
                caps = v.BASE_CAPS | v.JOINT_CONTROL
                frame = encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20,caps,0,12,10,42,req,123))
            self.s.feed(frame + sample(1))
            self.assertIsNone(self.s.tick())
            self.assertIn("更新", self.s.error)
            self.assertFalse(self.s.request_control("a", self.arm)["ok"])

    def test_diagnostics_are_optional(self):
        for data in (sample(2,age=65535), sample(2)[:-60], sample(2)[:-60]+sample(1)[-60:]):
            self.setup_session()
            self.s.feed(data)
            self.clock.now = 0.2
            self.assertTrue(self.s.request_control("a", self.arm)["ok"])
            self.assertEqual(self.s.tick(), v.control_frame(self.s.next_id,42,123,"arm",513))

    def test_feedback_still_required(self):
        self.setup_session()
        for mask in (0, True, 1024, -1):
            self.assertFalse(self.s.request_control("a", dict(op="arm",mask=mask))["ok"])
        self.clock.now = 1
        self.assertFalse(self.s.request_control("a", self.arm)["ok"])
        self.setup_session()
        self.assertTrue(self.s.request_control("a", self.arm)["ok"])
        self.clock.now = 1
        self.assertEqual(self.s.tick(), v.control_frame(self.s.next_id,42,123,"stop"))
        self.assertIsNone(self.s.owner)

    def hold(self):
        self.setup_session()
        self.assertTrue(self.s.request_control("a", self.arm)["ok"])
        frame = self.s.tick()
        self.assertEqual(frame, v.control_frame(self.s.next_id,42,123,"arm",513))
        self.s.feed(sample(2,self.s.next_id,513))
        self.assertFalse(self.s.request_control("b", {"op":"lease"})["ok"])

    def test_drag_replaces_queued_endpoint(self):
        self.hold()
        for deg in (1, 2, 3):
            self.assertTrue(self.s.request_control("a", dict(op="target", ch=9, deg=deg))["ok"])
        frame = self.s.tick()
        self.assertEqual(frame, v.control_frame(self.s.next_id,42,123,"target",512,2082))
        self.assertIsNone(self.s.control_queue)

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
