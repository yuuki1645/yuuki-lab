"""Read-only servo configuration + optional tracking archive contract."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_feedback_fault import session
from test_ver002_v20 import encode_frame, sample, v
from test_fault_evidence import snapshot, frame
from private_storage import PRIVATE, Roots
from ver002_archive import publish, verify
from ver002_auto import AutoRecorder


def config(session_id=123, boot=42, ch=7, status=0, error=0):
    raw = bytearray(31)
    if status == 0:
        raw[12:15] = bytes((32, 4, 2))
        raw[19:21] = bytes((0x34, 0x12))
    return encode_frame(v.SERVO_CONFIG, v.CONFIG_STRUCT.pack(
        20, boot, session_id, 1234, ch, status, error, raw))


def tracking(seq=1, boot=42, valid=1023, paused=128, event=0, ch=255,
             fault_valid=0, fault_goal=0):
    goals = [2080 if valid & (1 << i) else 0 for i in range(10)]
    ages = [250 if paused & (1 << i) else 0 for i in range(10)]
    return encode_frame(v.TRACKING, v.TRACKING_STRUCT.pack(
        20, boot, seq, valid, paused, *goals, *ages, event, ch, fault_valid, fault_goal))


class PIDDiagnostics(unittest.TestCase):
    def test_config_validation(self):
        d = v.decode_servo_config(config()[5:-2])
        self.assertEqual(d["settings"]["position_p_raw"], 32)
        self.assertEqual(d["settings"]["protection_current_raw"], 0x1234)
        self.assertIsNone(v.decode_servo_config(config(status=1)[5:-2])["settings"])
        for invalid in (config(ch=10), config(status=2), config(status=0,error=1)):
            with self.assertRaises(ValueError):
                v.decode_servo_config(invalid[5:-2])

    def test_session_sequence_and_no_freshness(self):
        s = session()
        rows = []
        s.record = lambda stream, **data: rows.append((stream, data))
        s.feed(sample(1, mask=1023, positions={7:2013}, targets=[2048]*10))
        at = s.sample_at
        s.feed(config(session_id=124)+config(boot=99)+config()+config())
        s.feed(tracking(seq=2)+tracking(boot=99)+tracking(valid=511)+tracking()+tracking())
        self.assertEqual(at, s.sample_at)
        cfg, track = [r for _,r in rows if r.get("kind") in ("servo_config","tracking")]
        self.assertEqual(cfg["servo_id"], 23)
        self.assertEqual(track["axes"][7]["position_error_raw"], 35)
        self.assertEqual(track["axes"][7]["internal_error_raw"], 67)
        self.assertTrue(track["axes"][7]["paused"])
        self.assertEqual(track["axes"][7]["lag_ms"], 250)
        self.assertEqual(s.invalid_payloads, 1)
        self.assertEqual(s.sample["seq"],1)
        self.assertEqual(s.sample["drive"]["mask"],1023)

    def test_archive(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            (root/"Dropbox").mkdir()
            roots=Roots(root/"SSD",root/"Dropbox"/PRIVATE)
            r=AutoRecorder(roots.local)
            try:
                s=session(r)
                for ch in range(10):
                    s.feed(config(ch=ch))
                s.feed(sample(1,mask=1023)+tracking())
                s.feed(snapshot(2)+frame(2,cause=4)+tracking(2,paused=0,event=1,ch=7,fault_valid=1,fault_goal=2049))
                s.feed(snapshot(3)+tracking(3,paused=0,event=1,ch=7,fault_valid=1,fault_goal=2049))
            finally:
                r.close()
            folder=next(roots.local.rglob("manifest.json")).parent
            self.assertEqual(publish(roots,folder),"copied_to_folder")
            dest=roots.dropbox/folder.relative_to(roots.local)
            self.assertEqual(verify(folder),verify(dest))
            rows=[row["data"] for row in map(json.loads,(dest/"diagnostics.jsonl").read_text(encoding="utf-8").splitlines())]
            self.assertEqual(len([x for x in rows if x.get("kind")=="servo_config"]),10)
            self.assertEqual(len([x for x in rows if x.get("kind")=="tracking"]),3)
            [fault]=[x for x in rows if x.get("kind")=="tracking_fault"]
            self.assertEqual(fault["fault_internal_goal_raw"],2049)


if __name__ == "__main__":
    unittest.main()
