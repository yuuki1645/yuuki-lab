"""USB v20 diagnostic -> Hub and automatically archived JSONL. No hardware."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_ver002_v20 import Clock, Session, encode_frame, hello20, p, sample, v
from private_storage import PRIVATE, Roots
from ver002_archive import publish, verify
from ver002_auto import AutoRecorder


def snapshot(seq, fault=True):
    payload = bytearray(sample(seq)[5:5+v.SNAP_SIZE])
    if fault:
        v.DRIVE_STRUCT.pack_into(payload, p.DRIVE_OFFSET, 45, 3, 1023, 0, 2, 7, *([65535]*10))
    return encode_frame(p.SNAPSHOT, payload)


def frame(seq, boot=42, ch=7, status=0, bits=32):
    return encode_frame(v.FEEDBACK_FAULT, v.FEEDBACK_STRUCT.pack(
        20, boot, seq, 1, 45, 100268, 108, ch, 5, bits, 1, status, 0, 0, 1,
        118, 28, 248, 2071, 2071, 100, 130, 55, 230))


def session(recorder=None):
    s = Session("fake", Clock(), control_enabled=True, recorder=recorder)
    s.connection(True)
    req = p.REQUEST_STRUCT.unpack(s.tick()[5:-2])[1]
    s.feed(hello20(req))
    return s


class FeedbackTest(unittest.TestCase):
    def test_correlation_retry_and_reset(self):
        s = session()
        damaged = bytearray(frame(1))
        damaged[-1] ^= 1
        s.feed(snapshot(1) + damaged + frame(1, boot=43) + frame(1, ch=2) + frame(2))
        self.assertIsNone(s.snapshot()["feedback_fault"])
        self.assertEqual(s.snapshot()["drive"]["fault"], "feedback")
        for b in snapshot(2) + frame(2):
            s.feed(bytes([b]))
        diag = s.snapshot()["feedback_fault"]
        self.assertEqual(diag["servo_id"], 23)
        self.assertEqual(diag["measurement"]["current_raw"], 248)
        self.assertEqual(diag["threshold"]["current_raw_max"], 230)
        s.feed(snapshot(3))
        self.assertEqual(s.snapshot()["feedback_fault"], diag)
        s.feed(snapshot(4, False) + frame(4))
        self.assertIsNone(s.snapshot()["feedback_fault"])

    def test_invalid_and_missing_readback(self):
        s = session()
        s.feed(snapshot(1) + frame(1, status=1))
        self.assertEqual(s.invalid_payloads, 1)
        s.feed(frame(1, status=1, bits=1))
        diag = s.snapshot()["feedback_fault"]
        self.assertEqual(diag["reasons"], ["communication_error"])
        self.assertEqual(diag["probe_status"], "timeout")
        self.assertIsNone(diag["measurement"])
        s.connection(False)
        self.assertIsNone(s.snapshot()["feedback_fault"])

    def test_deadline_and_bus_failure(self):
        s = session()
        timing = v.TIMING_STRUCT.pack(20, 42, 1, 27, 61, 0, 0, 45, 125, *([90]*10))
        s.feed(snapshot(1) + encode_frame(v.TIMING, timing) + frame(1, status=4, bits=1))
        late = s.snapshot()["feedback_fault"]
        self.assertEqual(late["reasons"], ["feedback_deadline_exceeded"])
        self.assertEqual(late["deadline_age_ms"], 125)
        self.assertEqual(late["measurement"]["position_raw"], 2071)
        s.feed(snapshot(2, False) + snapshot(3) + frame(3, status=5, bits=1))
        bus = s.snapshot()["feedback_fault"]
        self.assertIsNone(bus["measurement"])
        self.assertEqual(bus["reasons"], ["bus_transaction_failed"])
        self.assertNotIn("deadline_age_ms", bus)

    def test_arm_report_matching(self):
        s = session()
        def report(seq, boot=42, verified=1023):
            return encode_frame(v.ARM_TIMING, v.ARM_STRUCT.pack(
                20, boot, seq, 45, 290, 0, 1023, 63, 13, 0, verified, 125, 1,
                *([69, 250, 6, 94, 1]*10)))
        rows = []
        s.record = lambda stream, **data: rows.append(data)
        s.feed(sample(1,45,v.ALL) + report(2) + report(1,43) + report(1,verified=0) + report(1))
        self.assertEqual(s.invalid_payloads, 1)
        [row] = [row for row in rows if row.get("kind") == "arm_timing"]
        self.assertEqual(row["arm_transactions"], 63)
        self.assertEqual(row["axes"][7]["servo_id"], 23)
        self.assertEqual(row["axes"][7]["max_gap_ms"], 94)

    def test_deduplicated_verified_copy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "Dropbox").mkdir()
            roots = Roots(root / "SSD", root / "Dropbox" / PRIVATE)
            r = AutoRecorder(roots.local)
            try:
                s = session(r)
                s.feed(snapshot(1) + frame(1) + snapshot(2) + frame(2))
                s.feed(snapshot(3, False))
            finally:
                r.close()
            folder = next(roots.local.rglob("manifest.json")).parent
            self.assertEqual(publish(roots, folder), "copied_to_folder")
            dest = roots.dropbox / folder.relative_to(roots.local)
            self.assertEqual(verify(folder), verify(dest))
            for name in ("events", "diagnostics"):
                rows = [json.loads(line)["data"] for line in
                        (dest / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()]
                [diag] = [row for row in rows if row.get("event") == "servo_fault"]
                self.assertEqual(diag["reasons"], ["overcurrent"])
                self.assertEqual(diag["measurement"]["current_a"], 1.612)
                self.assertEqual(diag["elapsed_since_arm_ms"], 108)
                self.assertEqual(diag["unconfirmed_mask"], 0)
