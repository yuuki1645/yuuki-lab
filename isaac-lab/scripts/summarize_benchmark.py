"""Rebuild an offline report from local PPO benchmark observations."""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path

from training_metrics import write_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    if not path.exists():
        return []
    # A killed process may leave a partial last line.
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines(True) if line.endswith("\n")
    ]


def measurements(folder, spec, n):
    data = rows(folder / "iterations.jsonl")
    if [r["iteration"] for r in data] != list(range(spec["iterations"])):
        raise ValueError("incomplete iteration sequence")
    config = read(folder / "config.json")
    if (config["envs"], config["seed"], config["iterations"]) != (n, spec["seed"], spec["iterations"]):
        raise ValueError("unexpected training configuration")
    for r in data:
        if r["steps"] != n * config["steps_per_env"] or not all(
            math.isfinite(r[k]) and r[k] > 0 for k in ("collection_s", "learning_s", "wall_s")
        ):
            raise ValueError("invalid timings or rollout size")
    return data


def stats(records):
    result = {}
    for key in sorted(set().union(*(r.keys() for r in records)) - {"start", "end", "time"}):
        values = sorted(r[key] for r in records if r.get(key) is not None)
        if values:
            result[key] = {
                "mean": statistics.fmean(values),
                "median": statistics.median(values),
                "p95": values[math.ceil(len(values) * 0.95) - 1],
                "max": values[-1],
                "count": len(values),
            }
    return result


def summarize(root):
    spec = read(root / "manifest.json")
    table, details = [], {}
    for n in spec["num_envs"]:
        folder = root / f"{n:04d}env"
        state = folder / "status.json"
        status = read(state) if state.exists() else {"status": "pending"}
        row = {"envs": n, "status": status["status"], "process_s": status.get("process_s")}
        table.append(row)
        if row["status"] != "complete":
            continue
        try:
            all_rows = measurements(folder, spec, n)
            data = all_rows[spec["warmup_iterations"] :]
            hardware = [
                r for r in rows(folder / "hardware.jsonl") if data[0]["start"] <= r["time"] <= data[-1]["end"]
            ]
        except (OSError, KeyError, ValueError) as error:
            row.update(status="invalid", error=str(error))
            continue
        timing, host = stats(data), stats(hardware)
        details[str(n)] = {"training": timing, "hardware": host}
        steps = sum(r["steps"] for r in data)
        wall = sum(r["wall_s"] for r in data)
        fps = steps / wall
        row.update(
            startup_s=all_rows[0]["start"] - status["launched"],
            training_s=all_rows[-1]["elapsed_s"],
            measured=len(data),
            wall_fps=fps,
            compute_fps=steps / sum(r["iteration_s"] for r in data),
            collection_fps=steps / sum(r["collection_s"] for r in data),
            seconds_per_million=1e6 / fps,
            seconds_3000=3000 * wall / len(data),
            hardware_samples=len(hardware),
        )
        for key in (
            "wall_s",
            "collection_s",
            "learning_s",
            "mean_reward",
            "mean_episode_length",
            "tilted",
            "fallen",
            "time_out",
        ):
            row[key] = timing.get(key, {}).get("mean")
        for key in ("gpu_pct", "vram_mb", "power_w", "temperature_c", "clock_mhz", "cpu_pct", "ram_mb"):
            for kind in ("mean", "max"):
                row[f"{key}_{kind}"] = host.get(key, {}).get(kind)

    baseline = next((r.get("wall_fps") for r in table if r["envs"] == 64), None)
    if baseline:
        for row in table:
            if "wall_fps" in row:
                row["speedup"] = row["wall_fps"] / baseline
                row["efficiency_pct"] = 100 * row["speedup"] * 64 / row["envs"]
    write_json(root / "summary.json", {"results": table, "statistics": details})
    with (root / "summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in table for k in r)))
        writer.writeheader()
        writer.writerows(table)

    def display(x):
        return "—" if x is None else f"{x:.3f}" if isinstance(x, float) else str(x)

    lines = [
        "# Ver_002 PPO benchmark",
        "",
        f"Seed {spec['seed']} · {spec['iterations']} iterations · {spec['warmup_iterations']} warm-up",
        "",
        "| Metric | " + " | ".join(str(r["envs"]) for r in table) + " |",
        "|---|" + "---:|" * len(table),
    ]
    for key in writer.fieldnames[1:]:
        lines.append(f"| {key} | " + " | ".join(display(r.get(key)) for r in table) + " |")
    lines.extend(
        [
            "",
            "wall_fps includes logging between iterations. compute_fps uses collection + PPO.",
            "Estimates exclude startup, shutdown and periodic video. Missing readings are unavailable.",
            "Termination indicators can overlap. Short runs do not establish convergence.",
        ]
    )
    (root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    summarize(parser.parse_args().folder)
