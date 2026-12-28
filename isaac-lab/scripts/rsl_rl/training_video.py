"""Periodic training-rollout recording for Ver_002 (no simulator imports at import time)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import tempfile
import traceback
import sys


def offscreen_recording_argv(argv):
    """Disable GUI visualizers; the pose-mesh recorder does not use RTX."""
    result = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg in ("--viz", "--visualizer"):
            skip = True
        elif not arg.startswith(("--viz=", "--visualizer=")) and arg != "--headless":
            result.append(arg)
    return [*result, "--viz", "none"]


VER002_TASK = "YuukiLab-BipedWalk-Ver002-v0"


def resolve_interval(task, logger, legacy_video, requested, distributed=False):
    """The old machine and explicit legacy --video retain their previous behavior."""
    if requested is None:
        return 100 if task == VER002_TASK and logger == "wandb" and not legacy_video and not distributed else 0
    if requested < 0:
        raise ValueError("--video_every_iterations must be nonnegative")
    if requested and (task != VER002_TASK or logger != "wandb" or legacy_video or distributed):
        raise ValueError("Periodic video requires single-process Ver_002 W&B training without --video")
    return requested


@dataclass(frozen=True)
class Schedule:
    iterations: int
    steps_per_iteration: int
    frames: int

    def __post_init__(self):
        if min(self.iterations, self.steps_per_iteration) < 1 or not 2 <= self.frames <= self.window:
            raise ValueError("Recording length must be at least two frames and fit in one recording interval")

    @property
    def window(self):
        return self.iterations * self.steps_per_iteration

    def milestone(self, step):
        """1-based environment step; label the clip by the block it ends in."""
        if step < 1:
            return None
        end = ((step - 1) // self.window + 1) * self.window
        return end // self.steps_per_iteration if step > end - self.frames else None


class PeriodicCapture:
    """Buffer only the last frames of each block; leave the training transitions untouched."""

    def __init__(self, schedule, folder, fps, encode, publish):
        self.schedule = schedule
        self.folder = Path(folder)
        self.fps = fps
        self.encode = encode
        self.publish = publish
        self.step = 0
        self.frames = []
        self.disabled = False

    def after_step(self, render):
        self.step += 1
        if self.disabled:
            return
        milestone = self.schedule.milestone(self.step)
        if milestone is None:
            return
        try:
            frame = render()
            if frame is None or getattr(frame, "ndim", 0) != 3 or frame.shape[-1] not in (3, 4):
                raise RuntimeError("render() did not produce an RGB(A) frame")
            # Renderers may reuse the frame buffer; do not retain a view of it.
            self.frames.append(frame[..., :3].copy())
            if self.step % self.schedule.window == 0:
                if not any(frame.any() for frame in self.frames):
                    raise RuntimeError("all recorded frames are black")
                self.folder.mkdir(parents=True, exist_ok=True)
                path = self.folder / f"rollout-ending-iter-{milestone:06d}.mp4"
                # Encoding runs synchronously before RSL-RL scans the directory.
                self.encode(self.frames, self.fps, path)
                if not path.is_file() or path.stat().st_size == 0:
                    raise RuntimeError("encoder did not produce an MP4")
                print(f"[VIDEO] Saved rollout ending at iteration {milestone}: {path}", flush=True)
                self.frames.clear()
                try:
                    self.publish(path, milestone)
                except Exception as exc:
                    print(f"[VIDEO WARNING] W&B video upload failed; local MP4 retained: {type(exc).__name__}: {exc}",
                          flush=True)
        except Exception as exc:
            self.frames.clear()
            self.disabled = True
            print(f"[VIDEO WARNING] Periodic recording disabled; training continues: {type(exc).__name__}: {exc}",
                  flush=True)

    def close(self):
        # A cancelled/incomplete interval must not be labelled as a completed milestone.
        self.frames.clear()


def find_ffmpeg():
    """Use an existing executable; MoviePy's imageio-ffmpeg bundle also works."""
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise RuntimeError("Video recording requires FFmpeg on PATH or imageio-ffmpeg") from exc


def encode_mp4(frames, fps, path):
    if path.exists():
        raise FileExistsError(path)
    height, width, channels = frames[0].shape
    if channels != 3 or width % 2 or height % 2:
        raise ValueError("FFmpeg expects even-sized RGB frames")
    # Stream frames to FFmpeg instead of concatenating hundreds of MB of data.
    # A temporary file for stderr avoids pipe deadlocks on long encodes.
    with tempfile.TemporaryFile() as errors:
        command = [find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-n",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
                   "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264",
                   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors) as proc:
            try:
                for frame in frames:
                    if frame.shape != (height, width, 3) or frame.dtype.name != "uint8":
                        raise ValueError("All RGB frames must have matching size and uint8 pixels")
                    proc.stdin.write(frame.tobytes())
                proc.stdin.close()
                code = proc.wait(timeout=120)
                if code:
                    errors.seek(0)
                    raise RuntimeError(errors.read(4096).decode(errors="replace"))
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                path.unlink(missing_ok=True)
                raise


def checked_rgb(data):
    """Validate a Replicator RGB/RGBA frame, including warm-up/empty data."""
    import numpy as np
    if isinstance(data, dict):
        data = data.get("data")
    if data is None:
        raise RuntimeError("Camera frame is not ready")
    pixels = np.asarray(data)
    if pixels.shape not in ((480, 640, 3), (480, 640, 4)) or pixels.dtype != np.uint8:
        raise RuntimeError(f"Unexpected camera frame: {pixels.shape}, {pixels.dtype}")
    return pixels[..., :3]


def make_wrapper(env, schedule, folder, fps):
    import gymnasium as gym
    import wandb
    from pose_mesh_video import PoseMeshCamera

    class PeriodicVideoWrapper(gym.Wrapper):
        def __init__(self):
            super().__init__(env)
            self.runner_logger = None
            self.capture = PeriodicCapture(schedule, folder, fps, encode_mp4, self._publish)
            self._metric_defined = False
            self.camera = PoseMeshCamera(env.unwrapped)
            self._preflight_done = False

        def _publish(self, path, milestone):
            run = wandb.run
            if run is None:
                raise RuntimeError("W&B run not active")
            if not self._metric_defined:
                run.define_metric("video/iteration")
                run.define_metric("video/rollout", step_metric="video/iteration")
                self._metric_defined = True
            run.log({
                "video/iteration": milestone,
                "video/rollout": wandb.Video(str(path), format="mp4", caption=f"CAD mesh / simulated link poses, ending at iteration {milestone}"),
            }, commit=False)
            # Recent RSL-RL auto-scans MP4s. Avoid uploading the same clip twice.
            uploaded = getattr(self.runner_logger, "uploaded_videos", None)
            if uploaded is not None:
                uploaded.add(path.resolve())
                uploaded.add(path)
            print(f"[VIDEO] W&B media queued: iteration={milestone}", flush=True)

        def step(self, action):
            if not self._preflight_done:
                print("[VIDEO] First learning step", flush=True)
            result = self.env.step(action)
            if not self._preflight_done:
                try:
                    frame = self.camera.render()
                    print(f"[VIDEO] Pose-mesh preflight OK: {frame.shape}", flush=True)
                    self._preflight_done = True
                except Exception:
                    traceback.print_exc(file=sys.stderr)
                    sys.stderr.flush()
                    raise
                finally:
                    self.camera.close()
            self.capture.after_step(self.camera.render)
            if self.capture.disabled or self.capture.step % schedule.window == 0:
                self.camera.close()
            return result

        def close(self):
            self.capture.close()
            try:
                self.camera.close()
            finally:
                super().close()

    return PeriodicVideoWrapper()
