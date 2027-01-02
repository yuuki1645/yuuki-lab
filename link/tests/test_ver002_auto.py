"""No physical COM, home storage or real Dropbox."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_ver002_v20 import Clock, Session, hello20, p, sample
from private_storage import Roots
from ver002_auto import AutoRecorder
from ver002_archive import read_json, verify
from ver002_recover import recover
from ver002_take import Take, atomic, encode


def rows(path, name):
    return [json.loads(line)["data"] for line in (path / (name + ".jsonl")).read_text(
        encoding="utf-8").splitlines()]


class Capture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clock = Clock()

    def start(self, capacity=4096, protective=False):
        self.a = AutoRecorder(self.root, capacity)
        self.addCleanup(self.a.close)
        self.s = Session("fake", self.clock, control_enabled=True, recorder=self.a)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        self.s.feed(hello20(req ^ 1) + sample(0))
        self.assertIsNone(self.a.segment)
        self.s.feed(hello20(req, protective=protective) + sample(1))

    def finish(self):
        self.a.close()
        folder, = self.root.glob("experiments/*/*/*/*/manifest.json")
        verify(folder.parent)
        return folder.parent

    def arm(self):
        self.assertTrue(self.s.request_control("a", dict(op="arm", mask=1023))["ok"])
        self.s.tick()
        self.s.feed(sample(2, self.s.next_id, 1023))

    def test_current_context_records_torque_setting(self):
        self.start(protective=True)
        context = read_json(self.finish() / "context.json")
        self.assertEqual(context["controls"]["torque_limit_raw"], 400)
        self.assertEqual(context["controls"]["pause_counts"], 68)
        self.assertEqual(context["controls"]["follow_counts"], 91)
        self.assertEqual(context["controls"]["stall_ms"], 4000)

    def test_pre_protective_margins_context_retains_legacy_pause(self):
        self.start()
        context = read_json(self.finish() / "context.json")
        self.assertEqual(context["controls"]["pause_counts"], 34)

    def test_previous_split_hello_records_previous_limits_only(self):
        from test_ver002_v20 import encode_frame
        self.a = AutoRecorder(self.root)
        self.addCleanup(self.a.close)
        self.s = Session("fake", self.clock, control_enabled=True, recorder=self.a)
        self.s.connection(True)
        req = p.REQUEST_STRUCT.unpack(self.s.tick()[5:-2])[1]
        self.s.feed(encode_frame(p.HELLO, p.HELLO_STRUCT.pack(20,122,0,12,10,42,req,123)) + sample(1))
        self.assertFalse(self.s.can_drive)
        context = read_json(self.finish() / "context.json")
        self.assertEqual(context["limits_profile"], "previous_split")
        self.assertEqual(context["controls"]["torque_limit_raw"], 250)
        self.assertEqual(context["controls"]["pause_counts"], 34)
        self.assertEqual(context["joints"][3]["command_deg"], [-20,90])
        self.assertEqual(context["joints"][3]["hold_deg"], [-20,90])

    def test_usb_diagnostics_do_not_refresh_sample(self):
        from test_ver002_usb_stability import report
        self.start()
        self.assertTrue(self.s._drive_fresh(0.999))
        self.clock.now = 0.8
        self.s.feed(sample(2)[:20])
        self.clock.now = 1.01
        self.s.feed(report(boot=43) + report())
        self.assertFalse(self.s._drive_fresh(self.clock.now))
        self.assertEqual(self.s.sample["seq"], 1)
        self.s.feed(sample(3)[:64] + sample(3)[128:] + sample(4))
        diagnostics = rows(self.finish(), "diagnostics")
        tx, = [x for x in diagnostics if x["kind"] == "usb_tx"]
        self.assertEqual(tx["frames"]["snapshot"]["incomplete"], 1)
        usb = [x for x in diagnostics if x["kind"] == "usb"]
        self.assertEqual(usb[0]["crc_by_type"], {})
        last = usb[-1]
        self.assertEqual(last["crc_by_type"], {"0x21": 1})
        self.assertEqual(last["seq_gap"], 2)
        self.assertEqual(last["sample_gap_ms"], 1010)
        self.assertEqual(last["partial_timeouts"], 1)
        self.assertEqual(last["timeout_bytes"], 20)
        self.assertEqual(last["tx_drops"], 0)

    def test_usb_progress_is_diagnostic_only(self):
        from test_ver002_v20 import v, encode_frame
        self.start()
        self.clock.now = 1.01
        def progress(boot):
            return encode_frame(v.USB_PROGRESS, v.PROGRESS_STRUCT.pack(20, boot, 2, 1, 20, 373, 0, 1))
        previous = (self.s.sample_at, self.s.last_ack, self.s.owner_at, self.s.last_lease)
        # A split diagnostic and wrong boot report cannot renew any lease or freshness.
        data = progress(42)
        self.s.feed(progress(43) + data[:7])
        self.s.feed(data[7:])
        self.assertEqual(previous, (self.s.sample_at, self.s.last_ack, self.s.owner_at, self.s.last_lease))
        self.assertFalse(self.s._drive_fresh(self.clock.now))
        self.assertEqual(self.s.sample["seq"], 1)
        diagnostics = rows(self.finish(), "diagnostics")
        item, = [x for x in diagnostics if x["kind"] == "usb_progress"]
        self.assertEqual(item["usb_init_core"], 0)
        self.assertEqual(item["loop_core"], 1)
        self.assertEqual(item["kicks"], 2)

    def test_schedule_is_sequence_bound_and_diagnostic_only(self):
        from test_ver002_v20 import v, encode_frame
        self.start()
        self.clock.now = 1.01
        def schedule(boot, seq):
            return encode_frame(v.SCHEDULE, v.SCHEDULE_STRUCT.pack(
                20, boot, seq, 58000, 12000, 70000, 5, 5, 65535, 1, 3, 2))
        previous = (self.s.sample_at, self.s.last_ack, self.s.owner_at, self.s.last_lease)
        data = schedule(42, 1)
        self.s.feed(schedule(43, 1) + schedule(42, 2) + data[:7])
        self.s.feed(data[7:])
        self.assertEqual(previous, (self.s.sample_at, self.s.last_ack, self.s.owner_at, self.s.last_lease))
        self.assertFalse(self.s._drive_fresh(self.clock.now))
        self.assertEqual(self.s.sample["seq"], 1)
        item, = [x for x in rows(self.finish(), "diagnostics") if x["kind"] == "schedule"]
        self.assertEqual(item["foot_age_ms"], [5, None])
        self.assertEqual(item["foot_deferred_mask"], 2)

    def test_burst_stop_and_fault(self):
        self.start()
        self.arm()
        self.clock.now = .651
        self.s.tick()
        self.s.feed(sample(3, self.s.next_id) + sample(3) + sample(5, fault=6, detail=97))
        for i in range(6, 60):
            self.s.feed(sample(i))
        path = self.finish()
        data = rows(path, "telemetry")
        self.assertEqual([d["seq"] for d in data], [i for i in range(1,60) if i!=4])
        self.assertEqual(len(data[0]["joints"]), 10)
        self.assertEqual([f["id"] for f in data[0]["feet"]], [19,29])
        events = {e["reason"]:e for e in rows(path, "events")}
        self.assertEqual(events["OWNER_EXPIRED"]["threshold"], 650)
        self.assertIn("OFF_REPORTED", events)
        self.assertEqual(events["following"]["ch"], 2)
        self.assertEqual([d["fault_detail"] for d in rows(path,"diagnostics")
                          if d["seq"]==5 and d["kind"]=="timing"], [97])
        self.assertEqual([d["op"] for d in rows(path,"commands") if d["stage"]=="dispatch"],
                         ["arm","stop"])
        self.assertEqual(read_json(path/"meta.json")["dropped"], 0)

    def test_stop_reason_is_optional_and_never_blocks_stop(self):
        self.start()
        self.arm()
        for reason in ("HIDDEN", ["untrusted"]):
            self.assertTrue(self.s.request_control("a", dict(op="stop", reason=reason))["ok"])
        self.s.tick()
        self.s.feed(sample(3,self.s.next_id))
        self.assertEqual([e["reason"] for e in rows(self.finish(),"events")
                          if e["source"]=="hub"], ["HIDDEN","UNKNOWN"])

    def test_feedback_expiry(self):
        from test_ver002_usb_stability import report
        self.start()
        self.arm()
        self.clock.now = .6
        self.s.request_control("a", dict(op="lease"))
        self.clock.now = 1.0
        self.s.feed(report())
        self.s.tick()
        self.assertIn("FEEDBACK_STALE", [e["reason"] for e in rows(self.finish(),"events")])

    def test_queue_overflow_does_not_block_stop(self):
        gate = threading.Event()
        with patch("ver002_auto.revision", side_effect=lambda: gate.wait(5) and None):
            try:
                self.start(1)
                self.arm()
                self.s.release("a")
                self.assertIsNotNone(self.s.tick())
                self.assertGreater(self.a.status()["dropped"], 0)
            finally:
                gate.set()
            path = self.finish()
        self.assertGreater(read_json(path/"meta.json")["dropped_by_stream"]["telemetry"], 0)
        self.assertIn("SOCKET_DISCONNECT", [e["reason"] for e in rows(path,"events")])

    def test_disk_failure(self):
        with self.assertLogs(level="ERROR"), patch.object(Take, "snapshot", side_effect=OSError("full")):
            self.start()
            self.arm()
            self.a.close()
        self.assertTrue(self.a.status()["error"])
        self.assertFalse(list(self.root.rglob("manifest.json")))

    def test_boot_change(self):
        self.start()
        self.a.begin(42)
        self.a.begin(99)
        self.a.close()
        paths = sorted(self.root.glob("experiments/*/*/*/*/meta.json"))
        self.assertEqual([read_json(f)["reason"] for f in paths], ["CORE_RESTART","BRIDGE_EXIT"])

    def test_recovery(self):
        roots = Roots(self.root, None)
        take = Take(roots, boot_id=42, git_commit=None, firmware=None, controls={})
        atomic(take.path/".open.json", encode(take.meta))
        take.append("events", {"reason":"USB_HELLO"})
        take.abort()
        with (take.path/"events.jsonl").open("ab") as f:
            f.write(b'{"t_ns":')
        new = recover(roots, take.path.relative_to(self.root/"experiments").as_posix())
        self.assertFalse((take.path/"manifest.json").exists())
        self.assertEqual(read_json(new/"meta.json")["dropped"], 1)
        self.assertEqual(rows(new,"events"), [{"reason":"USB_HELLO"}])


if __name__ == "__main__":
    unittest.main()
