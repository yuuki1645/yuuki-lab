"""No hardware or cloud service required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from test_ver002_v20 import sample, v
from private_storage import PRIVATE, Roots
from ver002_archive import publish, verify
from ver002_auto import AutoRecorder
from ver002_sim_analysis import IDS, Report
from ver002_take import FILES, Take


def real(seq):
    return v.decode_snapshot(sample(seq)[5:5 + v.SNAP_SIZE])


def sim(stamp, seq=1, revision=1, connection=1):
    return dict(packet=dict(seq=seq, revision=revision, measured_ns=12,
                            received_ns=stamp + 9_000_000_000, sync_mode="preview",
                            base={"position_m": [0, 0, .75]}, com_world_m=[0, 0, .43],
                            joints=[dict(id=node, ch=i, actual_deg=1, goal_deg=2)
                                    for i, node in enumerate(IDS)],
                            feet={"left": {}, "right": {}}),
                connection=connection, selected="preview", offset_ns=9_000_000_000, rtt_ns=2000)


def rows(folder, name):
    return [json.loads(line)["data"] for line in
            (folder / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()]


class Recording(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / "Dropbox").mkdir()
        self.roots = Roots(root / "SSD", root / "Dropbox" / PRIVATE)

    def take(self):
        t = Take(self.roots, boot_id=42, git_commit=None, firmware=None, controls={})
        self.addCleanup(t.abort)
        return t

    def test_held_selection_is_not_physical_follow(self):
        t = self.take()
        a = t.start_ns
        t.snapshot(real(1), received_ns=a+100)
        for i in range(2):
            sample = sim(a+200+i, i)
            sample["selected"] = sample["packet"]["sync_mode"] = "follow"
            if not i:
                sample["sync_held"] = True
            t.sim.append((None, sample), a+300+i)
        folder = t.finish("USB_DISCONNECT", end_ns=a+1000)
        report = json.loads((folder / "analysis/summary.json").read_text(encoding="utf-8"))
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["follow"], 1)

    def test_alignment_and_verified_copy(self):
        t = self.take()
        a = t.start_ns
        t.snapshot(real(1), received_ns=a+100)
        t.snapshot(real(2), received_ns=a+300)
        for i, when in enumerate([200, 300, 160_000_000, -1, 800_000_000]):
            t.sim.append((None, sim(a+when, i)), a+max(400, when+100))
        folder = t.finish("USB_DISCONNECT", end_ns=a+900_000_000)
        self.assertEqual(publish(self.roots, folder), "copied_to_folder")
        dest = self.roots.dropbox / folder.relative_to(self.roots.local)
        self.assertEqual(verify(folder), verify(dest))
        pairs = rows(dest, "comparison")
        self.assertEqual([p["real_seq"] for p in pairs], [1, 2, None, None, None])
        self.assertEqual(pairs[0]["lag_ns"], 100)
        self.assertEqual(pairs[2]["unmatched"], "no_recent_usb")
        self.assertEqual(pairs[3]["unmatched"], "outside_window")
        self.assertEqual(rows(dest, "sim_telemetry")[0]["packet"]["measured_ns"], 12)
        (dest / "comparison.jsonl").write_text("corrupt")
        with self.assertRaises(ValueError):
            verify(dest)

    def test_repoll_restart_disconnect_and_usb_only(self):
        r = AutoRecorder(self.roots.local)
        try:
            r.begin(42)
            r.emit("telemetry", real(1))
            stamp = time.monotonic_ns()
            for revision, connection in [(1, 1), (1, 1), (2, 1), (2, 2)]:
                r.record_sim(dict(state="ready", connection=connection, revision=revision),
                             sim(stamp, revision=revision, connection=connection), stamp)
            r.record_sim(dict(state="disconnected"), None, time.monotonic_ns())
            r.begin(43)
            r.record_sim(dict(state="late"), sim(stamp), stamp)
        finally:
            r.close()
        first, second = sorted(p.parent for p in self.roots.local.rglob("manifest.json"))
        self.assertEqual(len(rows(first, "sim_telemetry")), 3)
        self.assertEqual(len(rows(first, "sim_events")), 4)
        self.assertEqual(rows(first, "sim_events")[-1]["state"], "disconnected")
        self.assertEqual(set(verify(second)["files"]), set(FILES))

    def test_report_failure_keeps_both_raw_streams(self):
        t = self.take()
        t.snapshot(real(1), received_ns=t.start_ns)
        t.sim.append((None, sim(t.start_ns)), t.start_ns)
        with patch.object(Report, "files", side_effect=OSError("test")), self.assertLogs(level="ERROR"):
            path = t.finish("USB_DISCONNECT")
        self.assertTrue(t.meta["sim_analysis_error"])
        self.assertIn("comparison.jsonl", verify(path)["files"])
        self.assertEqual(rows(path, "comparison")[0]["real_seq"], 1)

    def test_optional_write_failure_keeps_real_take(self):
        t = self.take()
        with patch.object(t.sim, "_write", side_effect=OSError("test")), self.assertLogs(level="ERROR"):
            t.sim.append((dict(state="ready"), None), t.start_ns)
        t.snapshot(real(1))
        path = t.finish("BRIDGE_EXIT")
        self.assertTrue(t.meta["sim_record_error"])
        self.assertEqual(set(verify(path)["files"]), set(FILES))
        self.assertEqual(rows(path, "telemetry")[0]["seq"], 1)
