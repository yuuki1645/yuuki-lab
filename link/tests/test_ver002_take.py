"""Run directly with Python 3.10+. No cloud credentials, real USB or Dropbox access."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
import time
import unittest
from unittest.mock import patch

from test_ver002_v20 import sample, v
from private_storage import PRIVATE, PUBLIC, Roots, settings
from ver002_take import Take
from ver002_archive import Archive, publish, retry, verify


class Recording(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.cloud = self.base / "Dropbox"
        self.roots = Roots(self.base / "SSD", self.cloud / PRIVATE)

    def begin(self):
        take = Take(self.roots, boot_id=42, name="膝,テスト", firmware="ver002",
                    controls={"torque_percent": 25}, git_commit="fixture")
        self.addCleanup(take.abort)
        return take

    def test_record_and_publish(self):
        self.cloud.mkdir()
        t = self.begin()
        for seq in range(1, 21):
            wire = sample(seq, mask=1023, positions={2:1944, 7:1974})
            t.snapshot(v.decode_snapshot(wire[5:5+v.SNAP_SIZE]))
            t.append("diagnostics", v.decode_timing(wire[-55:-2]))
        t.append("commands", {"op":"zero", "request_id":2})
        t.append("events", {"source":"hub", "reason":"USER_STOP"})
        path = t.finish("disconnect")
        worker = Archive(self.roots)
        self.addCleanup(worker.close)
        self.assertEqual(worker.recovery.result(), {})
        self.assertEqual(worker.submit(path).result(), "copied_to_folder")
        dest = self.roots.dropbox / path.relative_to(self.roots.local)
        self.assertEqual(verify(path), verify(dest))
        self.assertFalse((dest / ".copied").exists())
        self.assertEqual(len((dest / "telemetry.jsonl").read_text().splitlines()), 20)
        row = json.loads((dest / "telemetry.jsonl").read_text().splitlines()[0])["data"]
        self.assertEqual([n["id"] for n in row["feet"]], [19,29])
        self.assertEqual(row["feet"][0]["foot_saturated_mask"], 8)
        self.assertEqual(row["joints"][2]["actual_deg"], -9.140625)
        self.assertEqual(row["joints"][2]["target_deg"], 0)
        self.assertNotIn("as_ok", row)
        for root in [self.roots.dropbox, self.roots.local]:
            self.assertTrue((root / "PROJECT.md").is_file())
            self.assertTrue((root / "DATA_SCHEMA.md").is_file())
            with (root / path.parent.relative_to(self.roots.local) / "index.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "膝,テスト")
            self.assertEqual(rows[0]["frames"], "20")

    def test_unfinished_and_invalid(self):
        t = self.begin()
        with self.assertRaises(ValueError):
            t.snapshot({"boot_id":43})
        with self.assertRaises(ValueError):
            t.append("diagnostics", {"bad":float("nan")})
        t.abort()
        self.assertFalse(retry(self.roots))
        self.assertFalse(self.cloud.exists())
        with self.assertRaises(ValueError):
            t.finish("invalid")

    def test_windows_rename_lock(self):
        self.cloud.mkdir()
        path = self.begin().finish("test")
        original = Path.rename
        attempts = []

        def locked(stage, dest):
            attempts.append(stage)
            if len(attempts) <= 2:
                error = PermissionError("sharing violation")
                error.winerror = 32
                raise error
            return original(stage, dest)

        with patch.object(Path, "rename", locked), patch("time.sleep") as sleep:
            publish(self.roots, path)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [.5, 1])
        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(set(attempts)), 1)
        self.assertTrue(attempts[0].is_relative_to(self.roots.local))
        self.assertFalse(list(self.cloud.rglob(".copy-*")))
        self.assertTrue((path / ".copied").exists())
        self.assertEqual(verify(path), verify(self.roots.dropbox / path.relative_to(self.roots.local)))

    def test_persistent_lock_and_cleanup_error(self):
        self.cloud.mkdir()
        path = self.begin().finish("test")
        lock = PermissionError("original rename failure")
        lock.winerror = 32
        with patch.object(Path, "rename", side_effect=lock) as rename, \
                patch("ver002_archive.shutil.rmtree", side_effect=PermissionError("cleanup")), \
                patch("time.sleep") as sleep, self.assertLogs(level="WARNING"):
            with self.assertRaisesRegex(PermissionError, "original rename failure"):
                publish(self.roots, path)
        self.assertEqual(rename.call_count, 6)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [.5, 1, 2, 4, 8])
        self.assertFalse((path / ".copied").exists())
        self.assertFalse(list(self.cloud.rglob("manifest.json")))
        verify(path)
        self.assertEqual(retry(self.roots), {})
        self.assertTrue((path / ".copied").is_file())

    def test_retry_after_promotion_does_not_recopy(self):
        self.cloud.mkdir()
        path = self.begin().finish("test")
        from ver002_archive import index
        calls = []
        def busy(day):
            if day.is_relative_to(self.cloud):
                calls.append(day)
                if len(calls) == 1:
                    error = PermissionError("locked index")
                    error.winerror = 5
                    raise error
            index(day)
        with patch("ver002_archive.index", busy), patch("time.sleep"), \
                patch("ver002_archive.mkdtemp", wraps=mkdtemp) as stage, \
                self.assertLogs(level="WARNING"):
            publish(self.roots, path)
        self.assertEqual(stage.call_count, 1)
        self.assertEqual(len(calls), 2)
        self.assertTrue((path / ".copied").is_file())

    def test_periodic_recovery_without_restart(self):
        path = self.begin().finish("test")
        with self.assertLogs(level="WARNING"):
            worker = Archive(self.roots, retry_interval=.05)
            self.addCleanup(worker.close)
            self.assertTrue(worker.recovery.result(timeout=3))
            self.assertEqual(worker.status["copy_state"], "failed")
            self.assertTrue(worker.status["copy_error"])
            self.cloud.mkdir()
            until = time.monotonic() + 4
            while worker.status["copy_state"] != "complete" and time.monotonic() < until:
                time.sleep(.01)
        self.assertEqual(worker.status, dict(copy_state="complete", copy_folder=path.name, copy_error=None))
        self.assertTrue((path / ".copied").exists())
        self.assertEqual(verify(path), verify(self.roots.dropbox / path.relative_to(self.roots.local)))

    def test_cross_volume_stage_and_retry_status(self):
        self.cloud.mkdir()
        worker = Archive(self.roots)
        self.addCleanup(worker.close)
        worker.recovery.result()
        path = self.begin().finish("test")
        original = Path.rename
        attempts = []
        def busy(stage, dest):
            attempts.append(stage)
            if len(attempts) == 1:
                error = PermissionError("locked")
                error.winerror = 33
                raise error
            return original(stage, dest)
        states = []
        with patch("ver002_archive._stage_parent", side_effect=lambda roots, day: day), \
                patch.object(Path, "rename", busy), self.assertLogs(level="WARNING"), \
                patch("time.sleep", side_effect=lambda _: states.append(worker.status["copy_state"])):
            self.assertEqual(worker.submit(path).result(timeout=3), "copied_to_folder")
        self.assertEqual(states, ["retrying"])
        self.assertTrue(attempts[0].is_relative_to(self.cloud))
        self.assertEqual(worker.status["copy_state"], "complete")
        self.assertFalse(list(self.cloud.rglob(".copy-*")))

    def test_interrupted_copy_and_retry(self):
        path = self.begin().finish("test")
        self.assertTrue(retry(self.roots))
        self.assertFalse(self.cloud.exists())
        self.cloud.mkdir()
        with patch("ver002_archive.shutil.copyfile", side_effect=OSError("full")):
            self.assertTrue(retry(self.roots))
        self.assertFalse(list(self.cloud.rglob("manifest.json")))
        self.assertEqual(retry(self.roots), {})
        self.assertEqual(retry(self.roots), {})
        self.assertEqual(len(list(self.cloud.rglob("manifest.json"))), 1)
        self.assertTrue(path.is_dir())

    def test_corrupt_and_collision(self):
        self.cloud.mkdir()
        path = self.begin().finish("test")
        publish(self.roots, path)
        dest = self.roots.dropbox / path.relative_to(self.roots.local)
        (dest / "events.jsonl").write_text("do not overwrite")
        with self.assertRaises(ValueError):
            publish(self.roots, path)
        self.assertEqual((dest / "events.jsonl").read_text(), "do not overwrite")
        (path / "events.jsonl").write_text("corrupt")
        with self.assertRaises(ValueError):
            verify(path)

    def test_configuration(self):
        file = self.base / "storage.yaml"
        self.assertIsNone(settings(file).dropbox)
        for bad in [self.cloud / PUBLIC, self.cloud / PUBLIC.lower() / PRIVATE,
                    self.cloud / ".." / PRIVATE, self.cloud / "other"]:
            file.write_text(f"dropbox_root: {bad}", encoding="utf-8")
            with self.assertRaises(ValueError):
                settings(file)
        file.write_text("archive_root: Z:/removed")
        with self.assertRaises(ValueError):
            settings(file)
        with self.assertRaises(ValueError):
            Roots(self.cloud / PUBLIC, None)
        self.assertFalse(self.cloud.exists())

    def test_link_to_public(self):
        public = self.cloud / PUBLIC
        public.mkdir(parents=True)
        try:
            self.roots.dropbox.symlink_to(public, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks not available")
        with self.assertRaises(ValueError):
            publish(self.roots, self.begin().finish("test"))
        self.assertEqual(list(public.iterdir()), [])

    def test_later_enable_copy_and_recover_index(self):
        folder = self.begin().finish("test")
        self.assertFalse(retry(Roots(self.roots.local, None)))
        self.cloud.mkdir()
        self.assertFalse(retry(self.roots))
        dest = self.roots.dropbox / folder.relative_to(self.roots.local)
        self.assertEqual(verify(folder), verify(dest))
        self.assertTrue((dest.parent / "index.csv").exists())

    def test_sample_config_and_viewer(self):
        import importlib.util
        home = self.base / "user"
        config = home / ".yuuki-lab" / "storage.yaml"
        config.parent.mkdir(parents=True)
        root = Path(__file__).resolve().parents[2]
        config.write_bytes((root / "link/storage.example.yaml").read_bytes())
        spec = importlib.util.spec_from_file_location("viewer_config", root / "take-view/take_view/config.py")
        viewer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(viewer)
        with patch.dict("os.environ", HOME=str(home), USERPROFILE=str(home), LAB_EXPERIMENTS_ROOT=""):
            self.assertEqual(settings().local, home / "YuukiLab_Data")
            self.assertEqual(viewer.lab_experiments_root(), home / "Dropbox" / PRIVATE)
            config.write_text("archive_root: Z:/removed")
            self.assertEqual(viewer.lab_experiments_root(), home / ".yuuki-lab/archive-unset")

    def test_local_only(self):
        a = self.begin().finish("first")
        b = self.begin().finish("second")
        self.assertNotEqual(a, b)
        self.assertEqual(publish(Roots(self.roots.local, None), a), "local_only")
        self.assertFalse(self.cloud.exists())


if __name__ == "__main__":
    unittest.main()
