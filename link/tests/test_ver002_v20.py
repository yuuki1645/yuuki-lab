"""v20 host tests. No USB device is opened."""
import unittest
from test_ver002_usb import p, Clock, Session, encode_frame, snapshot
import ver002_usb_v20 as v


def sample(seq, req=0, mask=0, age=10, targets=None, positions=None, fault=0, detail=0, mode=None):
    base = bytearray(snapshot(seq, connected=12, raw=2048, torque=0)[5:-2])
    if targets is None:
        targets = [2048]*10
    for i in range(10):
        offset = p.SNAP_HEADER.size + i*p.NODE_STRUCT.size
        fields = list(p.NODE_STRUCT.unpack_from(base, offset))
        fields[3] = (positions or {}).get(i, 2048)
        fields[4] = targets[i]
        fields[7] = 0
        fields[10] = int(bool(mask & (1 << i)) and not fault)
        p.NODE_STRUCT.pack_into(base, offset, *fields)
    drive = v.DRIVE_STRUCT.pack(req, 3 if fault else (int(bool(mask)) if mode is None else mode), mask, 0, fault, 2 if fault else 255,
                                *(targets[i] if not fault and mask & (1 << i) else 65535 for i in range(10)))
    payload = bytes([20])+base[1:p.DRIVE_OFFSET]+drive+base[p.DRIVE_OFFSET+p.DRIVE_STRUCT.size:]
    timing = v.TIMING_STRUCT.pack(20, 42, seq, 48, 60, 2, 25000, 0xffffffff, detail, *([age]*10))
    return encode_frame(p.SNAPSHOT, payload) + encode_frame(v.TIMING, timing)


def hello20(req, enabled=True, protective=False):
    caps = v.BASE_CAPS | (v.JOINT_CONTROL | v.UNIFIED_CONTROL | v.SPLIT_LIMITS | v.LIMIT_MARGINS if enabled else 0)
    if protective: caps |= v.PROTECTIVE_HOLD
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
        for version in (19, 20, 58, 122):
            self.s.connection(True)
            req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
            if version == 19:
                frame = encode_frame(p.ACK, p.ACK_STRUCT.pack(19,p.HELLO_REQUEST,1,42,req))
            else:
                caps = version if version in (58, 122) else v.BASE_CAPS | v.JOINT_CONTROL
                frame = encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20,caps,0,12,10,42,req,123))
            self.s.feed(frame + sample(1))
            self.assertIsNone(self.s.tick())
            self.assertIn("更新", self.s.error)
            self.assertFalse(self.s.request_control("a", self.arm)["ok"])

    def test_all_axis_margins(self):
        for ch, ((cmin, cmax), (hmin, hmax)) in enumerate(zip(v.LIMITS, v.HOLD)):
            for raw in (hmin - 1, hmin, hmax, hmax + 1):
                self.setup_session()
                self.s.feed(sample(2, positions={ch: raw}))
                self.assertEqual(self.s.request_control("a", dict(op="arm", mask=1 << ch))["ok"],
                                 hmin <= raw <= hmax)
            for raw in (cmin, cmax):
                self.assertTrue(v.targets_frame(1,42,123,{ch:raw}))
                self.assertTrue(v.control_frame(1,42,123,"target",1<<ch,raw))
            for raw in (cmin-1, cmax+1):
                with self.assertRaises(ValueError):
                    v.targets_frame(1,42,123,{ch:raw})
                with self.assertRaises(ValueError):
                    v.control_frame(1,42,123,"target",1<<ch,raw)

    def test_previous_split_firmware_monitoring_preserves_old_hold(self):
        self.s = Session("fake", Clock(), control_enabled=True)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        frame = encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20,122,0,12,10,42,req,123))
        targets = [2048]*10
        targets[3] = v.PREVIOUS_HOLD[3][0]
        self.s.feed(frame + sample(1,123,8,targets=targets,positions={3:targets[3]}))
        self.assertFalse(self.s.can_drive)
        self.assertEqual(self.s.snapshot()["drive"]["targets"][3], targets[3])
        self.assertFalse(self.s.request_control("a", dict(op="arm", mask=8))["ok"])

    def test_split_knee_limits(self):
        for ch in (2,7):
            for raw in (1535,1536,1944,1974,2026,2037,2047,2048,3310,3311):
                self.setup_session()
                self.s.feed(sample(2, positions={ch:raw}))
                result = self.s.request_control("a",dict(op="arm",mask=v.ALL))
                self.assertEqual(result["ok"], 1536 <= raw <= 3310)
            self.setup_session()
            self.s.feed(sample(2, positions={ch:2037}))
            self.assertTrue(self.s.request_control("a",dict(op="arm",mask=1<<ch))["ok"])
            self.s.tick()
            targets = [2048]*10
            targets[ch] = 2037
            self.s.feed(sample(3,self.s.next_id,1<<ch,targets=targets,positions={ch:2037})[:-60])
            self.assertEqual(self.s.snapshot()["drive"]["targets"][ch],2037)
            for deg in (-0.001,-1,110.001,130):
                self.assertFalse(self.s.request_control("a",dict(op="target",ch=ch,deg=deg))["ok"])
            for val in (2037,3300):
                with self.assertRaises(ValueError):
                    v.targets_frame(1,42,123,{ch:val})
            self.assertFalse(self.s.request_control("a",dict(op="minus"))["ok"])
            self.assertTrue(self.s.request_control("a",dict(op="zero"))["ok"])
            self.assertIsNone(self.s.snapshot()["timing"])

    def test_fault_detail_matches_snapshot(self):
        self.setup_session()
        self.s.feed(sample(2,42,4,fault=v.FAULTS.index("feedback_range"),detail=2001))
        state = self.s.snapshot()
        self.assertEqual(state["drive"]["detail"],2001)
        self.assertEqual(state["frame"]["rs485_drive"]["fault"],"feedback_range")
        self.s.feed(sample(3,42,4,fault=v.FAULTS.index("feedback_range"))[:-60])
        self.assertEqual(self.s.snapshot()["drive"]["detail"],2001)
        self.s.feed(sample(4,43,4,fault=v.FAULTS.index("feedback_range"))[:-60])
        self.assertNotIn("detail",self.s.snapshot()["drive"])

    def test_independent_hip_targets(self):
        self.hold()
        for deg in (-2,-10):
            result=self.s.request_control("a",dict(op="target",ch=0,deg=deg))
            self.assertTrue(result["ok"])
        self.assertTrue(self.s.request_control("a",dict(op="target",ch=0,deg=3))["ok"])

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



class ProtectiveHold(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.s = Session("fake", self.clock, control_enabled=True)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        self.s.feed(hello20(req, protective=True)+sample(1))
        self.assertTrue(self.s.protective_hold)
        self.assertTrue(self.s.request_control("a",dict(op="arm",mask=v.ALL))["ok"])
        self.s.tick()
        self.s.feed(sample(2,self.s.next_id,v.ALL))

    def test_warning_then_hold_expire_and_explicit_resume(self):
        self.clock.now=.671
        self.s.feed(sample(3,self.s.sample["drive"]["request_id"],v.ALL))
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"lease"))
        # Queue an endpoint, then miss the owner deadline: HOLD wins.
        self.assertTrue(self.s.request_control("a",dict(op="target",ch=0,deg=5))["ok"])
        self.clock.now=1.572
        self.s.feed(sample(4,self.s.sample["drive"]["request_id"],v.ALL))
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"hold"))
        rid=self.s.next_id
        self.s.feed(sample(5,rid,v.ALL,mode=4))
        self.assertFalse(self.s.request_control("a",dict(op="lease"))["ok"])
        self.assertFalse(self.s.request_control("a",dict(op="resume"))["ok"])
        self.assertFalse(self.s.request_control("a",dict(op="target",ch=0,deg=5))["ok"])
        for i in range(1,5):
            self.clock.now=1.572+i*.3
            self.s.feed(sample(5+i,rid,v.ALL,mode=4))
            self.s.tick()
        self.assertIsNone(self.s.owner)
        self.assertTrue(self.s.snapshot()["resume_ready"])
        self.assertTrue(self.s.request_control("b",dict(op="resume"))["ok"])
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"resume"))
        self.s.feed(sample(10,self.s.next_id,v.ALL))
        self.assertEqual(self.s.sample["drive"]["mode"],"holding")
        self.assertFalse(self.s.hold_latched)
        self.assertTrue(self.s.request_control("b",dict(op="stop",reason="USER_STOP"))["ok"])
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"stop"))

    def test_feedback_loss_and_explicit_stop_priority(self):
        self.clock.now=.8
        self.assertTrue(self.s.request_control("a",dict(op="lease"))["ok"])
        self.clock.now=1.01
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"hold"))
        self.assertTrue(self.s.request_control("a",dict(op="stop",reason="USER_STOP"))["ok"])
        self.s.release("a")
        self.assertEqual(self.s.tick(),v.control_frame(self.s.next_id,42,123,"stop"))

    def test_reconnect_held_does_not_auto_resume(self):
        self.s.connection(False)
        self.s.connection(True)
        req=p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        self.s.feed(hello20(req,protective=True)+sample(3,987,v.ALL,mode=4))
        self.assertTrue(self.s.hold_latched)
        self.assertFalse(self.s.request_control("b",dict(op="arm",mask=v.ALL))["ok"])
        self.assertFalse(self.s.request_control("b",dict(op="resume"))["ok"])
        self.assertFalse(self.s.request_control("b",dict(op="target",ch=0,deg=5))["ok"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
