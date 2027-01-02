import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_feedback_fault import session
from test_ver002_v20 import encode_frame, p, sample, v
from private_storage import PRIVATE, Roots
from ver002_archive import publish, verify
from ver002_auto import AutoRecorder
from ver002_fault_context import extract


def snapshot(seq, fault=6, ch=7):
    payload=bytearray(sample(seq)[5:5+v.SNAP_SIZE])
    if fault:
        v.DRIVE_STRUCT.pack_into(payload,p.DRIVE_OFFSET,45,3,1023,0,fault,ch,*([65535]*10))
    return encode_frame(p.SNAPSHOT,payload)


def frame(seq, boot=42, ch=7, event=1, cause=2, status=0):
    pos, goal, lag, source = {1:(2048,2049,0xffffffff,1),2:(2140,2048,0xffffffff,1),
                              3:(2140,2049,0xffffffff,1),4:(2083,2048,4000,2)}.get(cause,(2048,2048,0xffffffff,1))
    fault=2 if cause==0 else 6
    age=0 if status==0 else 0xffffffff
    return encode_frame(v.FAULT_EVIDENCE, v.EVIDENCE_STRUCT.pack(
        20,boot,seq,event,45,1000,age,lag,0,1023,1023,2200,2048,pos,goal,10,20,150,250,
        91,34,4000,125,65535,65535,0,69,4,ch,fault,cause,5,source,status,0,1,118,30,0,1,255,0,1))


class EvidenceTest(unittest.TestCase):
    def test_causes_and_missing(self):
        for cause,name in enumerate(("original","goal_mismatch","hard_following","goal_mismatch_and_hard_following","sustained_lag")):
            d=v.decode_fault_evidence(frame(1,cause=cause)[5:-2])
            self.assertEqual(d["cause"],name)
            self.assertEqual(d["servo_id"],23)
            self.assertEqual(d["measurement"]["torque_limit_raw"],250)
        missing=v.decode_fault_evidence(frame(1,cause=0,status=1)[5:-2])
        self.assertIsNone(missing["measurement"])
        self.assertIsNone(missing["sample_age_ms"])
        self.assertEqual(missing["probe_status"],"timeout")
        with self.assertRaises(ValueError):
            v.decode_fault_evidence(frame(1,ch=255)[5:-2])
        with self.assertRaises(ValueError):
            v.decode_fault_evidence(frame(1,cause=2,status=1)[5:-2])

    def test_match_and_dedup_and_no_freshness(self):
        s=session()
        rows=[]
        s.record=lambda stream,**data: rows.append((stream,data))
        broken=bytearray(frame(1)); broken[-1]^=1
        s.feed(snapshot(1)+broken+frame(1,boot=43)+frame(1,ch=2)+frame(2))
        self.assertIsNone(s.snapshot()["fault_evidence"])
        age=s.sample_at
        for b in frame(1):
            s.feed(bytes([b]))
        self.assertEqual(s.sample_at,age)
        first=s.snapshot()["fault_evidence"]
        self.assertEqual(first["cause"],"hard_following")
        s.feed(snapshot(2)+frame(2))
        self.assertEqual(s.snapshot()["fault_evidence"],first)
        self.assertEqual(sum(r.get("event")=="fault_evidence" for _,r in rows),2)
        s.feed(snapshot(3,0)+frame(3))
        self.assertIsNone(s.snapshot()["fault_evidence"])
        s.feed(snapshot(4)+frame(4,event=2,cause=4))
        self.assertEqual(s.snapshot()["fault_evidence"]["lag_ms"],4000)
        self.assertEqual(s.snapshot()["fault_evidence"]["measurement_source"],"cached_reply")

    def test_archive_and_extraction(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            (root/"Dropbox").mkdir()
            roots=Roots(root/"SSD",root/"Dropbox"/PRIVATE)
            r=AutoRecorder(roots.local)
            try:
                s=session(r)
                s.feed(snapshot(1)+frame(1)+snapshot(2)+frame(2)+snapshot(3,0))
            finally:
                r.close()
            folder=next(roots.local.rglob("manifest.json")).parent
            self.assertEqual(publish(roots,folder),"copied_to_folder")
            dest=roots.dropbox/folder.relative_to(roots.local)
            self.assertEqual(verify(folder),verify(dest))
            for stream in ("events","diagnostics"):
                [diag]=[row["data"] for row in map(json.loads,(dest/(stream+".jsonl")).read_text(encoding="utf-8").splitlines()) if row["data"].get("event")=="fault_evidence"]
                self.assertEqual(diag["cause"],"hard_following")
            [context]=list(extract(dest))
            self.assertTrue(context["carrying_snapshot_found"])
            self.assertEqual(context["fault"]["event_id"],1)

    def test_window_device_wrap_missing_and_invalid(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def write(name,data):
                (folder/(name+".jsonl")).write_text("\n".join(json.dumps(r) for r in data),encoding="utf-8")
            at=0xfffffffe
            event=dict(event="fault_evidence",boot_id=42,event_id=8,seq=2,detected_uptime_ms=at)
            write("events",[dict(t_ns=1_000_000_000,data=event)])
            write("telemetry",[dict(t_ns=900_000_000,data=dict(seq=1,uptime_ms=at-100)),
                               dict(t_ns=1_004_000_000,data=dict(seq=2,uptime_ms=2)),
                               dict(t_ns=1_010_000_000,data=dict(seq=3,uptime_ms=8))])
            write("imu",[dict(t_ns=999_000_000,data=dict(boot_id=42,device_us=(at*1000-1000)%2**32,valid=False)),
                         dict(t_ns=1_001_000_000,data=dict(boot_id=43,device_us=(at*1000)%2**32,valid=True))])
            [result]=list(extract(folder,8))
            self.assertEqual([r["offset_ms"] for r in result["telemetry"]],[-100,4,10])
            self.assertEqual(result["imu"][0]["offset_ms"],-1)
            self.assertFalse(result["imu"][0]["data"]["valid"])
            self.assertEqual(len(result["imu"]),1)
            (folder/"telemetry.jsonl").unlink()
            [result]=list(extract(folder))
            self.assertFalse(result["carrying_snapshot_found"])
            self.assertFalse(result["imu"])

if __name__=="__main__":
    unittest.main()
