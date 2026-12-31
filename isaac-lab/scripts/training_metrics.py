"""Benchmark-only observation of RSL-RL log calls and host telemetry."""

import json
import math
import os
import subprocess
import time
from importlib import metadata


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def append(path, row):
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, allow_nan=False) + "\n")


def versions():
    result = {}
    for package in ("torch", "isaaclab", "isaacsim", "rsl-rl-lib", "wandb", "psutil", "nvidia-ml-py"):
        try:
            result[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            pass
    return result


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


PPO_TAGS = {
    "Loss/learning_rate": "learning_rate",
    "Loss/value": "value_loss",
    "Loss/surrogate": "surrogate_loss",
    "Loss/entropy": "entropy",
    "Policy/mean_std": "action_std",
}


def attach_metrics(logger, folder, cfg, envs, log_dir):
    """Tap only the benchmark logger instance. Never modify actions, buffers or rewards."""
    from inspect import signature

    steps = envs * cfg.num_steps_per_env
    batches = cfg.algorithm.num_mini_batches
    epochs = cfg.algorithm.num_learning_epochs
    updates = epochs * batches
    write_json(
        folder / "config.json",
        {
            "log_dir": str(log_dir),
            "versions": versions(),
            "envs": envs,
            "seed": cfg.seed,
            "iterations": cfg.max_iterations,
            "steps_per_env": cfg.num_steps_per_env,
            "mini_batches": batches,
            "mini_batch_size": steps // batches,
            "updates_per_iter": updates,
            "epochs": epochs,
            "device": str(cfg.device),
            "logger": str(cfg.logger),
        },
    )
    original = logger.log
    bind = signature(original).bind
    init = logger.init_logging_writer
    start = previous = None
    total = 0.0

    def initialize(*args, **kwargs):
        nonlocal start, previous
        result = init(*args, **kwargs)
        start = previous = time.time()
        write_json(folder / "started.json", {"time": start})
        return result

    def log(*args, **kwargs):
        nonlocal total, previous
        values = bind(*args, **kwargs).arguments
        it = values["it"]
        collect, learn = values["collect_time"], values["learn_time"]
        duration = collect + learn
        total += duration
        extras = {}
        writer = logger.writer
        forward = writer.add_scalar

        def capture(tag, scalar_value, *rest, **options):
            # Reuse the values already reduced by the logger, once per iteration.
            if tag in PPO_TAGS or tag.startswith(("Train/", "Training/", "Episode_Termination/")):
                extras[tag] = scalar_value
            return forward(tag, scalar_value, *rest, **options)

        writer.add_scalar = capture
        try:
            result = original(*args, **kwargs)
        finally:
            writer.add_scalar = forward
            end = time.time()
            row = {
                "iteration": it,
                "start": previous,
                "end": end,
                "wall_s": end - previous,
                "collection_s": collect,
                "learning_s": learn,
                "iteration_s": duration,
                "steps": steps,
                "cumulative_steps": (it + 1) * steps,
                "cumulative_s": total,
                "elapsed_s": end - start,
                "fps": steps / duration,
                "collection_fps": steps / collect,
                "seconds_per_update": learn / updates,
                "ppo_samples_per_s": (steps // batches) * updates / learn,
            }
            for tag, value in extras.items():
                if tag in PPO_TAGS:
                    row[PPO_TAGS[tag]] = number(value)
                    continue
                key = tag.split("/")[-1]
                if key in ("mean_reward", "mean_episode_length", "tilted", "fallen", "time_out"):
                    row[key] = number(value)
            append(folder / "iterations.jsonl", row)
            previous = end
        return result

    logger.init_logging_writer = initialize
    logger.log = log


GPU_FIELDS = ("gpu_pct", "vram_mb", "power_w", "temperature_c", "clock_mhz")


class Monitor:
    """Sample from the parent process. Missing measurements stay null, never zero."""

    def __init__(self):
        self.ps = self.nv = self.handle = None
        self.gpu = os.getenv("CUDA_VISIBLE_DEVICES", "0").split(",")[0]
        try:
            import psutil

            self.ps = psutil
            psutil.cpu_percent()
            psutil.cpu_percent(percpu=True)
        except ImportError:
            print("psutil unavailable: CPU/RAM sampling disabled")
        try:
            import pynvml as nv

        except ImportError:
            print("pynvml unavailable. Using nvidia-smi")
            return
        try:
            nv.nvmlInit()
            self.nv = nv
            self.handle = (
                nv.nvmlDeviceGetHandleByIndex(int(self.gpu))
                if self.gpu.isdigit()
                else nv.nvmlDeviceGetHandleByUUID(self.gpu)
            )
        except (nv.NVMLError, OSError, AttributeError) as exc:
            print(f"NVML unavailable: {exc}. Using nvidia-smi")

    def close(self):
        if self.nv:
            self.nv.nvmlShutdown()

    def smi(self, query):
        try:
            args = ["nvidia-smi", "-i", self.gpu, "--query-gpu=" + query, "--format=csv,noheader,nounits"]
            return (
                subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True, timeout=3)
                .strip()
                .split(", ")
            )
        except (OSError, subprocess.SubprocessError):
            return []

    def identity(self):
        return self.smi("name,uuid,driver_version,memory.total")

    def sample(self):
        row = {"time": time.time()}
        if self.ps:
            row.update(cpu_pct=self.ps.cpu_percent(), ram_mb=self.ps.virtual_memory().used / 2**20)
            row.update({f"core_{i}_pct": x for i, x in enumerate(self.ps.cpu_percent(percpu=True))})
        nv, h = self.nv, self.handle
        if h is not None:
            queries = (
                lambda: nv.nvmlDeviceGetUtilizationRates(h).gpu,
                lambda: nv.nvmlDeviceGetMemoryInfo(h).used / 2**20,
                lambda: nv.nvmlDeviceGetPowerUsage(h) / 1000,
                lambda: nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU),
                lambda: nv.nvmlDeviceGetClockInfo(h, nv.NVML_CLOCK_GRAPHICS),
            )
            for field, query in zip(GPU_FIELDS, queries):
                try:
                    row[field] = query()
                except nv.NVMLError:
                    row[field] = None
        if row.get("vram_mb") is None:
            fields = self.smi(
                "utilization.gpu,memory.used,power.draw,temperature.gpu,clocks.current.graphics"
            )
            row.update(zip(GPU_FIELDS, map(number, fields)))
        return row
