"""Host-only USB v19 tests (no ESP32, Flask or serial devices needed)."""
import json
import os
from pathlib import Path
import re
import math
import xml.etree.ElementTree as ET
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "link/host"), str(ROOT / "link/py")]
import ver002_usb_proto as p
from ver002_bridge import Session, RIGHT_LIMITS, control_origin_allowed
from usb_frame import encode_frame


def hello(req, boot=42, state=0, session=123):
    return encode_frame(p.HELLO, p.HELLO_STRUCT.pack(p.VERSION, p.CAPABILITIES, state, 12, 10, boot, req, session))


def ack(req, boot=42, result=0, command=p.PING):
    return encode_frame(p.ACK, p.ACK_STRUCT.pack(p.VERSION, command, result, boot, req))


def snapshot(seq, boot=42, raw=2111, corrupt_node=False, node_status=0, connected=1, torque=1, drive=(0,0,0,0,0,255), feet=None, foot_errors=None):
    if feet is None:
        feet = [(0,1000,2358,4500,0,70,200,2000,8), (500,0,1000,2358,36,0,70,200,0)] if connected == 12 else [None, None]
    foot_errors = foot_errors or {}
    payload = p.SNAP_HEADER.pack(p.VERSION, boot, seq, 4800, 780000, 280000, 0)
    for idx, (node_id, kind, _, _) in enumerate(p.NODES):
        status = node_status if idx < connected and kind == "servo" else (0 if connected == 12 and kind == "foot" else 1)
        if kind == "foot":
            status = 2 if idx-10 in foot_errors else 0 if feet[idx-10] is not None else 1
        value = raw if status == 0 and kind == "servo" else p.NO_POSITION
        payload += p.NODE_STRUCT.pack(99 if idx == 0 and corrupt_node else node_id,
                                      status, (foot_errors[idx-10] if kind == "foot" else 3) if status == 2 else 0, value,
                                      *( (2112,120,100,123,44,35,torque,0,0) if status == 0 and kind == "servo" else (0,)*9))
    payload += p.DRIVE_STRUCT.pack(*drive, *([raw if drive[1] in (1,2) and drive[2] & (1<<i) else p.NO_POSITION for i in range(5)]))
    for foot in feet:
        payload += p.FOOT_STRUCT.pack(*(foot or (0,)*9))
    return encode_frame(p.SNAPSHOT, payload)


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class USBTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.session = Session("COM10", self.clock, use_v20=False)
        self.session.connection(True)

    def handshake(self, boot=42, state=0):
        packet = self.session.tick()
        self.assertEqual(packet[2], p.HELLO_REQUEST)
        req = p.REQUEST_STRUCT.unpack(packet[5:-2])[1]
        self.session.feed(hello(req, boot, state))
        self.assertTrue(self.session.snapshot()["linked"])

    def test_contract_and_cross_language(self):
        header = (ROOT / "link/include/ver002_bus.hpp").read_text()
        self.assertEqual([(int(i), k.lower(), int(ch), n) for i, k, ch, n in
                          re.findall(r'\{(\d+), Kind::(Servo|Foot), (\d+), "(\w+)"\}', header)], p.NODES)
        fixture = os.environ.get("VER002_GOLDEN")
        if fixture:
            ping, h, a, s, control = map(bytes.fromhex, Path(fixture).read_text().splitlines())
            self.assertEqual(p.control_frame(0x11223345, 0x12345678, 0x11223344, "arm", 31), control)
            self.assertEqual(p.request_frame(p.PING, 0x11223344), ping)
            parsed = p.FrameParser().feed(h + a + s, 0)
            self.assertEqual([m for m, _ in parsed], [p.HELLO, p.ACK, p.SNAPSHOT])
            self.assertEqual(p.decode_hello(parsed[0][1])["boot_id"], 0x12345678)
            self.assertEqual(p.decode_ack(parsed[1][1])["request_id"], 0x11223344)
            sample = p.decode_snapshot(parsed[2][1])
            self.assertEqual(sample["found"], 2)
            self.assertEqual(sample["nodes"][0]["raw"], 2111)
            self.assertEqual(sample["nodes"][0]["volt"], 12.0)
            self.assertAlmostEqual(sample["nodes"][0]["amp"], 0.65)
            self.assertEqual(sample["nodes"][0]["temp_c"], 35)
            self.assertIsNone(sample["nodes"][10]["raw"])
            self.assertEqual(sample["tx_drops"], 2)
            self.assertEqual(sample["nodes"][10]["foot_mv"], [0,1000,2358,4500])
            self.assertEqual(sample["nodes"][10]["foot_grams"], [0,70,200,2000])
            self.assertEqual(sample["nodes"][10]["foot_saturated_mask"], 8)
            self.assertNotIn("foot_grams", sample["nodes"][11])

    def test_fragment_and_concatenation(self):
        for split in range(len(snapshot(1)) + 1):
            packet = snapshot(1)
            parser = p.FrameParser()
            got = parser.feed(packet[:split], 0) + parser.feed(packet[split:] + snapshot(2), 0.01)
            self.assertEqual([p.decode_snapshot(v)["seq"] for _, v in got], [1, 2])
        parser = p.FrameParser()
        got = []
        for byte in snapshot(1):
            got += parser.feed(bytes([byte]), 0)
        self.assertEqual(len(got), 1)

    def test_crc_length_noise_and_truncation_recovery(self):
        good = snapshot(3)
        bad = bytearray(snapshot(2))
        bad[-1] ^= 1
        wronglen = b"\xaa\x55" + bytes([p.SNAPSHOT, 0xFF, 0xFF])
        parser = p.FrameParser()
        got = parser.feed(b"garbage" + wronglen + bad + good, 0)
        self.assertEqual(len(got), 1)
        self.assertEqual(parser.crc_errors, 1)
        self.assertGreater(parser.header_errors, 0)
        self.assertGreater(parser.dropped_bytes, 0)
        self.assertEqual(parser.feed(good[:30], 0.1), [])
        self.assertEqual(len(parser.feed(good, 0.5)), 1)
        self.assertEqual(len(parser.feed(b"x" * 100000 + good, 0.6)), 1)
        self.assertLess(len(parser.buffer), p.SNAP_SIZE + 7)

    def test_handshake_and_missing_values(self):
        self.session.feed(snapshot(1))
        self.assertFalse(self.session.snapshot()["streaming"])
        self.handshake()
        self.session.feed(snapshot(9))
        s = self.session.snapshot()
        self.assertEqual(s["found"], 1)
        self.assertEqual(s["nodes"][0]["raw"], 2111)
        self.assertAlmostEqual(s["nodes"][0]["delta_deg"], 5.537109375)
        self.assertEqual(s["nodes"][1]["status"], "timeout")
        self.assertEqual(s["frame"]["corr"][0], s["nodes"][0]["delta_deg"])
        self.assertEqual(s["frame"]["volt"][0], 12.0)
        self.assertIsNone(s["frame"]["volt"][1])
        self.assertIsNone(s["frame"]["foot"])
        self.assertEqual(len(s["frame"]["amp"]), 10)
        self.assertIsNone(s["nodes"][1]["raw"])
        self.session.feed(snapshot(10, node_status=2))
        self.assertEqual(self.session.snapshot()["nodes"][0]["error"], 3)
        self.assertIsNone(self.session.snapshot()["nodes"][0]["raw"])

    def test_full_feedback_all_joints_and_torque_off(self):
        self.handshake()
        self.session.feed(snapshot(1, connected=12, raw=2048))
        state = self.session.snapshot()
        self.assertEqual(state["found"], 12)
        self.assertEqual(state["frame"]["corr"], [0.0]*10)
        self.assertEqual(state["frame"]["volt"], [12.0]*10)
        self.assertEqual(state["frame"]["amp"], [0.65]*10)
        self.assertTrue(all(n["raw"] is None for n in state["nodes"][10:]))
        self.assertAlmostEqual(state["frame"]["foot"]["force_kg"], 2.27)
        self.assertAlmostEqual(state["frame"]["foot_left"]["force_kg"], 0.306)
        self.session.feed(snapshot(2, connected=10, raw=2047, torque=0))
        frame = self.session.snapshot()["frame"]
        self.assertEqual(frame["cmd"], [None]*10)
        self.assertLess(frame["corr"][0], 0)
        # Old short-probe capability cannot establish the extended handshake.
        with self.assertRaises(ValueError):
            p.decode_hello(p.HELLO_STRUCT.pack(p.VERSION, 1, 0, 12, 10, 42, 1, 123))

    def test_live_feet_mapping_disconnect_recovery_and_limits(self):
        self.handshake()
        right = (0,1000,2358,4500,0,70,200,2000,8)
        left = (500,0,1000,2358,36,0,70,200,0)
        self.session.feed(snapshot(1, connected=5, feet=[right, left]))
        f = self.session.snapshot()["frame"]
        self.assertEqual(f["foot"]["mask"], 15)
        self.assertEqual(f["foot"]["corners"]["top_left"]["force_kg"], 0)
        self.assertEqual(f["foot"]["corners"]["top_right"]["force_kg"], .07)
        self.assertEqual(f["foot"]["corners"]["bottom_right"]["force_kg"], .2)
        self.assertEqual(f["foot"]["corners"]["bottom_left"]["force_kg"], 2)
        self.assertTrue(f["foot"]["corners"]["bottom_left"]["saturated"])
        self.assertEqual(f["foot_left"]["corners"]["bottom_left"]["force_kg"], .2)
        self.assertEqual(f["foot_left"]["corners"]["top_left"]["voltage_v"], .5)
        # Unplug right foot / ADC failure: no last-good values, other foot unaffected.
        self.session.feed(snapshot(2, feet=[None, left], foot_errors={0:64}))
        s = self.session.snapshot()
        self.assertIsNone(s["frame"]["foot"])
        self.assertEqual(s["nodes"][10]["error"], 64)
        self.assertIsNotNone(s["frame"]["foot_left"])
        # Invalid range or nonzero data on missing node must reject the whole frame.
        for bad in ((5501,)+right[1:], right[:4]+(2001,)+right[5:], right[:-1]+(16,), right[:-1]+(1,)):
            with self.assertRaises(ValueError):
                p.decode_snapshot(snapshot(3, feet=[bad,None])[5:-2])
        with self.assertRaises(ValueError):
            p.decode_snapshot(snapshot(3, feet=[right,None], foot_errors={0:64})[5:-2])
        self.session.feed(snapshot(3, feet=[(0,)*9,None]))
        self.assertEqual(self.session.snapshot()["frame"]["foot"]["force_kg"], 0)
        self.assertIsNone(self.session.snapshot()["frame"]["foot_left"])
        self.session.feed(snapshot(4, feet=[right,left]))
        self.assertEqual(self.session.snapshot()["frame"]["foot"]["seq"], 4)
        self.clock.now = 3.1
        self.assertIsNone(self.session.snapshot()["frame"])

    def test_heartbeat_duplicate_gap_and_wrap(self):
        self.handshake()
        for seq in [0xFFFFFFFE, 0xFFFFFFFF, 0, 2, 2, 1]:
            self.session.feed(snapshot(seq))
        s = self.session.snapshot()
        self.assertEqual(s["seq"], 2)
        self.assertEqual(s["rx_gaps"], 1)
        self.assertEqual(s["duplicates"], 2)
        self.clock.now = 1.1
        pkt = self.session.tick()
        self.assertEqual(pkt[2], p.PING)
        req = p.REQUEST_STRUCT.unpack(pkt[5:-2])[1]
        self.session.feed(ack(req + 1))  # stale ACK ignored
        self.clock.now = 2
        self.session.feed(ack(req))
        self.clock.now = 3.1
        self.assertTrue(self.session.snapshot()["linked"])
        self.assertFalse(self.session.snapshot()["streaming"])
        self.assertIsNone(self.session.snapshot()["nodes"][0]["raw"])
        self.clock.now = 5.1
        self.assertEqual(self.session.tick()[2], p.HELLO_REQUEST)
        self.assertFalse(self.session.snapshot()["linked"])

    def test_invalid_payload_and_reconnection(self):
        self.handshake()
        self.session.feed(snapshot(1, corrupt_node=True) + snapshot(2, raw=4096))
        self.assertEqual(self.session.snapshot()["invalid_payloads"], 2)
        self.assertFalse(self.session.snapshot()["streaming"])
        self.session.feed(snapshot(3))
        old_session = self.session.snapshot()["session"]
        self.session.feed(snapshot(1, boot=99))
        self.assertFalse(self.session.snapshot()["linked"])
        self.handshake(boot=99)
        self.session.feed(snapshot(1, boot=99))
        self.assertNotEqual(old_session, self.session.snapshot()["session"])
        self.session.connection(False, "COM disconnected")
        self.assertFalse(self.session.snapshot()["usb_open"])
        self.assertIsNone(self.session.snapshot()["nodes"][0]["raw"])
        self.session.connection(True)
        self.handshake()
        self.assertTrue(self.session.snapshot()["linked"])

    def test_right_limits_match_centered_urdf(self):
        model = json.loads((ROOT / "config/ver002_model.json").read_text(encoding="utf-8"))
        robot = ET.parse(ROOT / model["urdf"])
        limits = {j.attrib["name"]: j.find("limit").attrib for j in robot.findall("joint")}
        expected = []
        for name in p.JOINT_NAMES:
            limit = limits["right_" + name]
            low, high = (round(math.degrees(float(limit[k]))) for k in ("lower", "upper"))
            expected.append((math.ceil(2048 + low*4096/360),math.floor(2048 + high*4096/360)))
        self.assertEqual(tuple(expected), RIGHT_LIMITS)
        import ver002_usb_v20 as v20
        self.assertEqual(v20.LIMITS[:5], v20.LIMITS[5:])
        self.assertEqual(v20.LIMITS[2], (2048,3299))
        for i, name in enumerate(p.JOINT_NAMES):
            limit = limits["left_" + name]
            low, high = (round(math.degrees(float(limit[k]))) for k in ("lower", "upper"))
            self.assertEqual((math.ceil(2048 + low*4096/360), math.floor(2048 + high*4096/360)),
                             RIGHT_LIMITS[i])
            if i != 2:
                from ver002_limits import HOLD, FEEDBACK
                self.assertEqual(FEEDBACK[i], RIGHT_LIMITS[i])
                self.assertLess(FEEDBACK[i][0], HOLD[i][0])
                self.assertLess(HOLD[i][0], v20.LIMITS[i][0])
                self.assertLess(v20.LIMITS[i][1], HOLD[i][1])
                self.assertLess(HOLD[i][1], FEEDBACK[i][1])

    def test_control_session_ownership_and_stop(self):
        self.session.control_enabled = True
        self.handshake()
        self.session.feed(snapshot(1, connected=5, raw=2048, torque=0))
        arm = {"op":"arm","mask":31}
        self.session.feed(snapshot(2, connected=5, raw=1700, torque=0))
        self.assertFalse(self.session.request_control("first", arm)["ok"])
        self.session.feed(snapshot(3, connected=5, raw=2048, torque=0))
        self.assertFalse(self.session.request_control("first", {**arm,"mask":32})["ok"])
        self.assertTrue(self.session.request_control("first", arm)["ok"])
        self.assertFalse(self.session.request_control("second", arm)["ok"])
        self.assertFalse(self.session.request_control("second", {"op":"lease"})["ok"])
        self.assertFalse(self.session.request_control("first", {"op":"zero"})["ok"])
        packet = self.session.tick()
        self.assertEqual(packet[2],p.CONTROL)
        version, req, boot, session, op, mask, target = p.CONTROL_STRUCT.unpack(packet[5:-2])
        self.assertEqual((version,boot,session,op,mask),(p.VERSION,42,123,p.OPS["arm"],31))
        self.session.feed(snapshot(4, connected=5, raw=2048, drive=(req,1,31,0,0,255)))
        self.assertEqual(self.session.snapshot()["frame"]["out_mask"],31)
        self.assertEqual(self.session.snapshot()["frame"]["mode"],"right_test")
        self.assertFalse(self.session.request_control("first", {"op":"plus"})["ok"])
        self.assertTrue(self.session.request_control("first", {"op":"zero"})["ok"])
        # STOP from local operator takes priority over a queued move.
        self.assertTrue(self.session.request_control("second", {"op":"stop"})["ok"])
        self.assertEqual(p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[-3:],(p.OPS["stop"],0,0))
        self.assertFalse(self.session.request_control("first", {"op":"lease"})["ok"])
        self.assertFalse(self.session.request_control("second", arm)["ok"])

    def test_target_bounds_coalescing_and_retarget(self):
        self.session.control_enabled=True
        self.handshake()
        self.session.feed(snapshot(1, connected=5, raw=2048, torque=0))
        self.assertTrue(self.session.request_control("a",{"op":"arm","mask":1})["ok"])
        req=p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[1]
        self.session.feed(snapshot(2, connected=5, raw=2048, drive=(req,1,1,0,0,255)))
        for bad in ({"ch":5,"deg":0},{"ch":1,"deg":0},{"ch":0,"deg":55},{"ch":0,"deg":float("nan")},{"ch":0,"deg":10**500}):
            self.assertFalse(self.session.request_control("a",{"op":"target",**bad})["ok"])
        self.assertFalse(self.session.request_control("b",{"op":"target","ch":0,"deg":5})["ok"])
        self.clock.now += 0.2
        for deg in (5,10,15):
            self.assertTrue(self.session.request_control("a",{"op":"target","ch":0,"deg":deg})["ok"])
        self.assertEqual(self.session.owner_at,self.clock.now)
        packet=self.session.tick()
        _,req,_,_,op,mask,target=p.CONTROL_STRUCT.unpack(packet[5:-2])
        self.assertEqual((op,mask,target),(p.OPS["target"],1,2219))
        self.session.feed(snapshot(3, connected=5, raw=2050, drive=(req,2,1,0,0,255)))
        self.assertTrue(self.session.request_control("a",{"op":"target","ch":0,"deg":-5})["ok"])
        _,req,_,_,op,mask,target=p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])
        self.assertEqual((op,mask,target),(p.OPS["target"],1,1991))
        self.assertTrue(self.session.request_control("a",{"op":"target","ch":0,"deg":10})["ok"])
        self.assertTrue(self.session.request_control("a",{"op":"stop"})["ok"])
        self.assertEqual(p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[-3:],(p.OPS["stop"],0,0))

    def test_lan_control_without_login_or_origin_configuration(self):
        for origin in ("http://192.168.100.126:5173", "http://10.0.0.2:5173", "http://172.16.0.2:5173"):
            self.assertTrue(control_origin_allowed("192.168.100.42", origin))
        self.assertTrue(control_origin_allowed("127.0.0.1", "http://localhost:5173"))
        self.assertFalse(control_origin_allowed("8.8.8.8", "http://192.168.100.126:5173"))
        for origin in (None, "http://example.com:5173", "http://192.168.0.2:5173/path",
                       "http://192.168.0.2:9999", "http://192.168.0.2:5173.example.com"):
            self.assertFalse(control_origin_allowed("192.168.100.42", origin))

    def test_control_lease_expiry_disconnect_reboot_and_default_off(self):
        self.handshake()
        self.session.feed(snapshot(1, raw=2048, torque=0))
        arm = {"op":"arm","mask":1}
        self.assertFalse(self.session.request_control("tab", arm)["ok"])
        self.session.control_enabled = True
        self.assertTrue(self.session.request_control("tab", arm)["ok"])
        req = p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[1]
        self.session.feed(snapshot(2, raw=2048, drive=(req,1,1,0,0,255)))
        self.clock.now = 0.3
        self.assertTrue(self.session.request_control("tab", {"op":"lease"})["ok"])
        self.assertEqual(p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[-3],p.OPS["lease"])
        self.clock.now = 1.01
        self.assertFalse(self.session.request_control("tab", {"op":"lease"})["ok"])
        self.assertEqual(p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[-3],p.OPS["stop"])
        self.assertIsNone(self.session.owner)
        self.session.connection(False)
        self.session.connection(True)
        self.handshake(boot=99)
        self.assertIsNone(self.session.owner)
        self.assertIsNone(self.session.control_queue)
        self.assertFalse(self.session.request_control("tab", arm)["ok"])
        self.session.feed(snapshot(1, boot=99, raw=2048, torque=0))
        self.assertTrue(self.session.request_control("tab", arm)["ok"])
        self.session.release("tab")
        self.assertEqual(p.CONTROL_STRUCT.unpack(self.session.tick()[5:-2])[-3],p.OPS["stop"])

    def test_bus_initialization_failure_and_no_motor_commands(self):
        self.handshake(state=1)
        self.assertEqual(self.session.snapshot()["bus_state"], "grove_error")
        self.session.feed(snapshot(1))
        self.assertFalse(self.session.snapshot()["streaming"])
        for command in (0x83, 0x88, 0x92, 0xA2):
            with self.assertRaises(ValueError):
                p.request_frame(command, 1)
        self.session.connection(True)
        self.clock.now = 7
        self.assertTrue(self.session.should_reopen())


if __name__ == "__main__":
    unittest.main(verbosity=2)
