"""Host-only USB v16 tests (no ESP32, Flask or serial devices needed)."""
import os
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "link/host"), str(ROOT / "link/py")]
import ver002_usb_proto as p
from ver002_bridge import Session
from usb_frame import encode_frame


def hello(req, boot=42, state=0):
    return encode_frame(p.HELLO, p.HELLO_STRUCT.pack(16, p.CAPABILITIES, state, 12, 10, boot, req))


def ack(req, boot=42, result=0, command=p.PING):
    return encode_frame(p.ACK, p.ACK_STRUCT.pack(16, command, result, boot, req))


def snapshot(seq, boot=42, raw=2111, corrupt_node=False, node_status=0, connected=1, torque=1):
    payload = p.SNAP_HEADER.pack(16, boot, seq, 4800, 780000, 280000, 0)
    for idx, (node_id, kind, _, _) in enumerate(p.NODES):
        status = node_status if idx < connected and kind == "servo" else (0 if connected == 12 and kind == "foot" else 1)
        value = raw if status == 0 and kind == "servo" else p.NO_POSITION
        payload += p.NODE_STRUCT.pack(99 if idx == 0 and corrupt_node else node_id,
                                      status, 3 if status == 2 else 0, value,
                                      *( (2112,120,100,123,44,35,torque,0,0) if status == 0 and kind == "servo" else (0,)*9))
    return encode_frame(p.SNAPSHOT, payload)


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class USBTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.session = Session("COM10", self.clock)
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
            ping, h, a, s = map(bytes.fromhex, Path(fixture).read_text().splitlines())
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
        self.assertIsNone(state["frame"]["foot"])
        self.session.feed(snapshot(2, connected=10, raw=2047, torque=0))
        frame = self.session.snapshot()["frame"]
        self.assertEqual(frame["cmd"], [None]*10)
        self.assertLess(frame["corr"][0], 0)
        # Old short-probe capability cannot establish the extended handshake.
        with self.assertRaises(ValueError):
            p.decode_hello(p.HELLO_STRUCT.pack(16, 1, 0, 12, 10, 42, 1))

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
