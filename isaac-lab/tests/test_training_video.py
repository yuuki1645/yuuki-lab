from pathlib import Path
import sys
import tempfile
import shutil
import subprocess
import unittest
from unittest.mock import Mock
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "rsl_rl"))
from training_video import PeriodicCapture, Schedule, VER002_TASK, offscreen_recording_argv, resolve_interval, encode_mp4, checked_rgb


class TrainingVideoTests(unittest.TestCase):
    def test_default_is_only_ver002_wandb(self):
        self.assertEqual(resolve_interval(VER002_TASK, "wandb", False, None), 100)
        self.assertEqual(resolve_interval("YuukiLab-BipedWalk-v0", "wandb", False, None), 0)
        self.assertEqual(resolve_interval(VER002_TASK, "tensorboard", False, None), 0)
        self.assertEqual(resolve_interval(VER002_TASK, "wandb", True, None), 0)
        self.assertEqual(resolve_interval(VER002_TASK, "wandb", False, 0), 0)
        self.assertEqual(resolve_interval(VER002_TASK, "wandb", False, None, True), 0)
        with self.assertRaises(ValueError):
            resolve_interval(VER002_TASK, "wandb", True, 100)

    def test_offscreen_switches(self):
        self.assertEqual(offscreen_recording_argv(["--viz", "none", "--num_envs", "64"]),
                         ["--num_envs", "64", "--viz", "none"])
        self.assertEqual(offscreen_recording_argv(["--visualizer=none", "--headless"]),
                         ["--viz", "none"])

    def test_camera_frame_validation(self):
        rgba = np.ones((480, 640, 4), dtype=np.uint8)
        self.assertEqual(checked_rgb({"data": rgba}).shape, (480, 640, 3))
        self.assertEqual(checked_rgb(rgba[..., :3]).dtype, np.uint8)
        for data in (None, np.empty((0,), dtype=np.uint8), rgba.astype(float)):
            with self.assertRaises(RuntimeError):
                checked_rgb(data)

    def test_milestone_counts_not_total_env_steps(self):
        schedule = Schedule(100, 24, 300)
        self.assertIsNone(schedule.milestone(2100))
        self.assertEqual(schedule.milestone(2101), 100)
        self.assertEqual(schedule.milestone(2400), 100)
        self.assertIsNone(schedule.milestone(2401))
        self.assertEqual(schedule.milestone(4800), 200)
        self.assertEqual(schedule.milestone(72000), 3000)
        with self.assertRaises(ValueError):
            Schedule(1, 24, 25)

    def test_records_and_publishes_once_per_interval(self):
        with tempfile.TemporaryDirectory() as folder:
            calls = []
            frames = np.zeros((2, 2, 3), dtype=np.uint8)
            def encode(images, fps, path):
                calls.append(([int(x[0,0,0]) for x in images], fps))
                path.write_bytes(b"mp4")
            publish = Mock()
            recorder = PeriodicCapture(Schedule(2, 3, 2), folder, 30, encode, publish)
            render = Mock(side_effect=lambda: frames)
            for i in range(1, 13):
                frames.fill(i)
                recorder.after_step(render)
            self.assertEqual(calls, [([5,6],30), ([11,12],30)])
            self.assertEqual(render.call_count, 4)
            self.assertEqual([c.args[1] for c in publish.call_args_list], [2, 4])
            self.assertTrue((Path(folder) / "rollout-ending-iter-000004.mp4").is_file())

    def test_unfinished_interval_is_not_published(self):
        with tempfile.TemporaryDirectory() as folder:
            encode, publish = Mock(), Mock()
            recorder = PeriodicCapture(Schedule(2, 3, 2), folder, 30, encode, publish)
            for i in range(5):
                recorder.after_step(lambda: np.ones((2,2,3), dtype=np.uint8))
            recorder.close()
            encode.assert_not_called()
            publish.assert_not_called()

    def test_bad_render_does_not_stop_training(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder = PeriodicCapture(Schedule(1, 2, 2), folder, 30, Mock(), Mock())
            recorder.after_step(lambda: None)
            self.assertTrue(recorder.disabled)
            recorder.after_step(lambda: self.fail("must not render again"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg not available")
    def test_real_mp4_encode(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "video.mp4"
            frames = [np.full((32, 32, 3), i * 40, dtype=np.uint8) for i in range(1, 5)]
            encode_mp4(frames, 30, path)
            self.assertGreater(path.stat().st_size, 0)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
                           check=True, capture_output=True)
            with self.assertRaises(FileExistsError):
                encode_mp4(frames, 30, path)

    def test_upload_failure_keeps_mp4_and_next_clip(self):
        with tempfile.TemporaryDirectory() as folder:
            def encode(images, fps, path):
                path.write_bytes(b"mp4")
            publish = Mock(side_effect=RuntimeError("network"))
            recorder = PeriodicCapture(Schedule(1, 2, 2), folder, 30, encode, publish)
            for _ in range(4):
                recorder.after_step(lambda: np.ones((2,2,3), dtype=np.uint8))
            self.assertEqual(publish.call_count, 2)
            self.assertFalse(recorder.disabled)
            self.assertEqual(len(list(Path(folder).glob("*.mp4"))), 2)


if __name__ == "__main__":
    unittest.main()
