"""Run independent Ver_002 PPO benchmarks using the active Isaac Lab Python."""

import argparse
import os
import platform
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from summarize_benchmark import case_name, cases, measurements, read, summarize
from training_metrics import Monitor, append, versions, write_json

HERE = Path(__file__).resolve().parent
TRAIN = HERE / "rsl_rl" / "train.py"
TASK = "YuukiLab-BipedWalk-Ver002-v0"


def command(spec, n, folder, mb=None):
    return [
        sys.executable,
        "-u",
        str(TRAIN),
        "--task",
        TASK,
        "--headless",
        "--device",
        "cuda:0",
        "--num_envs",
        str(n),
        "--max_iterations",
        str(spec["iterations"]),
        "--seed",
        str(spec["seed"]),
        "--logger",
        spec["logger"],
        "--video_every_iterations",
        "0",
        "--log_project_name",
        "yuuki_biped_walk_ver002",
        "--run_name",
        f"bench_v14_{case_name(n, mb)}_{spec['iterations']}iter",
        "--benchmark_dir",
        str(folder.resolve()),
        *(["--num_mini_batches", str(mb)] if mb is not None else []),
    ]


def environment(spec):
    env = os.environ.copy()
    for key in ("WANDB_RUN_ID", "WANDB_RESUME", "WANDB_NAME", "WANDB_SWEEP_ID"):
        env.pop(key, None)
    env.update(
        WANDB_RUN_GROUP=spec["group"],
        WANDB_JOB_TYPE="benchmark",
        WANDB_TAGS="benchmark,v14,minibatch" if spec.get("mini_batches") else "benchmark,v14,scaling",
        PYTHONUTF8="1",
    )
    return env


def git(*args):
    try:
        return subprocess.check_output(
            ["git", "-C", str(HERE), *args], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def released(monitor, before):
    if before is None:
        return None
    for _ in range(15):
        current = monitor.sample().get("vram_mb")
        if current is None:
            return None
        if current <= before + 512:
            return True
        time.sleep(1)
    return False


def run_case(root, spec, n, monitor, mb=None):
    folder = root / case_name(n, mb)
    if folder.exists():
        state = folder / "status.json"
        if state.exists() and read(state)["status"] == "complete":
            try:
                measurements(folder, spec, n, mb)
                return True
            except (ValueError, KeyError, OSError):
                pass
        folder.rename(root / f"{folder.name}_previous_{time.time_ns()}")
    folder.mkdir()
    args = command(spec, n, folder, mb)
    before = monitor.sample().get("vram_mb")
    status = {"status": "running", "command": args, "launched": time.time(), "initial_vram_mb": before}
    write_json(folder / "status.json", status)
    print(f"Starting {n} environments: {folder}", flush=True)
    try:
        with (folder / "train.log").open("wb") as log:
            proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=environment(spec))
            try:
                while proc.poll() is None:
                    tick = time.monotonic()
                    append(folder / "hardware.jsonl", monitor.sample())
                    try:
                        proc.wait(timeout=max(0, 1 - (time.monotonic() - tick)))
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
        status["returncode"] = proc.returncode
        if proc.returncode:
            raise RuntimeError(f"train.py exited {proc.returncode}, see train.log")
        measurements(folder, spec, n, mb)
        status["status"] = "complete"
    except KeyboardInterrupt:
        status["status"] = "interrupted"
        raise
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        status.update(status="failed", error=str(exc))
        print(f"{folder.name}: {exc}", file=sys.stderr)
    finally:
        status["process_s"] = time.time() - status["launched"]
        write_json(folder / "status.json", status)
        summarize(root)
    status["vram_released"] = released(monitor, before)
    write_json(folder / "status.json", status)
    if status["vram_released"] is None:
        print("GPU memory telemetry unavailable, release could not be verified.", file=sys.stderr)
    if status["vram_released"] is False:
        print("VRAM still above baseline + 512 MiB. Check GPU processes before resuming.", file=sys.stderr)
        return False
    return True


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--num_envs", nargs="+", type=int, default=[64, 128, 256, 512])
    p.add_argument(
        "--mini_batches", nargs="+", type=int, help="PPO minibatch sweep at one fixed environment count"
    )
    p.add_argument("--iterations", type=int, default=50)
    p.add_argument("--warmup_iterations", type=int, default=10)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--logger", choices=["wandb", "tensorboard"], default="wandb")
    p.add_argument("--resume", type=Path, help="Existing benchmark directory, with matching options")
    p.add_argument("--output", type=Path, help="New output directory")
    p.add_argument("--dry-run", action="store_true")
    opt = p.parse_args(argv)
    if not 0 <= opt.warmup_iterations < opt.iterations or opt.seed < 0:
        p.error("require 0 <= warmup_iterations < iterations and a nonnegative seed")
    if min(opt.num_envs) < 1 or len(set(opt.num_envs)) != len(opt.num_envs):
        p.error("environment counts must be positive and distinct")
    if opt.output and opt.resume:
        p.error("choose --output or --resume")
    prefix = "benchmark_v14_"
    if opt.mini_batches:
        if len(opt.num_envs) != 1:
            p.error("--mini_batches requires exactly one --num_envs value")
        if len(set(opt.mini_batches)) != len(opt.mini_batches):
            p.error("duplicate minibatch counts")
        # V14 preflight for dry-run. train.py also checks the actual rollout length.
        rollout = opt.num_envs[0] * 24
        if any(m <= 0 or rollout % m for m in opt.mini_batches):
            p.error(f"--mini_batches must be positive divisors of {rollout}")
        prefix += "minibatch_"
    group = prefix + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    root = (opt.resume or opt.output or Path("logs/benchmarks") / group).resolve()
    options = {k: vars(opt)[k] for k in ("num_envs", "iterations", "warmup_iterations", "seed", "logger")}
    if opt.mini_batches:
        options["mini_batches"] = opt.mini_batches
    if opt.dry_run:
        for n, mb in cases(options):
            print(subprocess.list2cmdline(command(options, n, root / case_name(n, mb), mb)))
        return 0
    monitor = Monitor()
    try:
        spec = dict(
            options,
            commit=git("rev-parse", "HEAD"),
            gpu=monitor.identity(),
            versions=versions(),
            python=sys.version,
            platform=platform.platform(),
            cwd=str(Path.cwd()),
        )
        if opt.resume:
            saved = read(root / "manifest.json")
            if saved.get("mini_batches") != opt.mini_batches or any(
                saved.get(k) != value for k, value in spec.items()
            ):
                p.error("settings or runtime changed, use a new output directory")
            spec = saved
        else:
            root.mkdir(parents=True, exist_ok=False)
            spec.update(group=group, git_status=git("status", "--short", "--untracked-files=no"))
            write_json(root / "manifest.json", spec)
        for n, mb in cases(spec):
            if not run_case(root, spec, n, monitor, mb):
                return 1
        table = summarize(root)
        print(root / "report.md")
        return int(any(r["status"] != "complete" for r in table))
    finally:
        monitor.close()


if __name__ == "__main__":
    sys.exit(main())
