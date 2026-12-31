"""Run independent Windows Kit processes for the Ver_002 physics regression matrix."""

import argparse
import csv
import json
import math
import os
import subprocess
from datetime import datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("diagnose_ver002_physics.py")
STATIC = ("upright", "crouch")
SHIFTS = ("forward", "backward", "left", "right")


def summarize(report, pose, mode):
    if (report["pose"], report["enable_external_forces_every_iteration"]) != (pose, mode == "on"):
        raise ValueError("Unexpected pose or TGS flag")
    if report["resets"] or not report["finite"] or report["environments_with_contact"] != 2:
        raise ValueError("Invalid rollout")
    if report["steps"] != 150 or report["decimation"] != 4 or not math.isclose(report["dt"], 1 / 120):
        raise ValueError("Expected 600 physics steps at 120 Hz")
    physical = report["physics_env0_second_half"]
    support = report["support_env0"]
    steady = report["env0_second_half"]
    metrics = dict(
        velocity_error_mm_s=1000 * physical["root_velocity_error_rms_mps"],
        joint_velocity_error_deg_s=math.degrees(max(physical["joint_velocity_error_rms_rad_s"].values())),
        torque_pd_pre_error_nm=max(physical["torque_minus_pd_pre_rms_nm"].values()),
        torque_pd_fd_error_nm=max(physical["torque_minus_pd_fd_rms_nm"].values()),
        drift_mm=1000 * steady["drift_m"],
        peak_nm=max(physical["torque_peak_nm"].values()),
        mass_error_g=1000 * support["mean_mass_error_kg"],
        com_shift_mm=1000 * support.get("directed_com_shift_m", 0),
        load_change_pp=100 * support.get("directed_load_fraction_change", 0),
    )
    if not all(math.isfinite(value) for value in metrics.values()):
        raise ValueError("Nonfinite summary")
    if pose in STATIC:
        # Screening thresholds for this 5 s simulation only, not hardware ratings.
        if abs(metrics["mass_error_g"]) > 100 or metrics["drift_mm"] > 5 or steady["saturation_fraction"]:
            raise ValueError(f"Static support regression: {metrics}")
        if max(physical["joint_position_error_rms_rad"].values()) > math.radians(2):
            raise ValueError("Static joint tracking error exceeds 2 degrees RMS")
    elif not support["direction_ok"]:
        raise ValueError(f"Wrong shift direction: {metrics}")
    return metrics


def run_case(launcher, folder, pose, mode):
    case = folder / f"{pose}_{mode}"
    case.mkdir()
    log = case / "run.log"
    command = [
        str(launcher),
        "-p",
        str(SCRIPT),
        "--viz",
        "none",
        "--num_envs",
        "2",
        "--steps",
        "150",
        "--device",
        "cuda:0",
        "--seed",
        "42",
        "--pose",
        pose,
        "--tgs",
        mode,
        "--output",
        str(case),
    ]
    print(f"Running {pose} TGS={mode}: {log}", flush=True)
    with log.open("wb") as stream:
        status = subprocess.run(
            command,
            cwd=launcher.parent,
            stdout=stream,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
        )
    text = log.read_text(encoding="utf-8", errors="replace")
    marker = f"Ver_002 diagnose {pose}"
    if status.returncode or marker + " OK" not in text or marker + " FAILED" in text:
        raise RuntimeError(f"Check {log}\n{text[-1500:]}")
    (path,) = case.glob("*/report.json")
    for name, count in (("physics_env0.csv", 600), ("env0.csv", 150)):
        with path.with_name(name).open(encoding="utf-8", newline="") as stream:
            if sum(1 for _ in csv.reader(stream)) != count + 1:
                raise ValueError(f"Incomplete {path.with_name(name)}")
    return summarize(json.loads(path.read_text(encoding="utf-8")), pose, mode)


def suite_cases(suite, shift_tgs="on"):
    if suite != "shift":
        for pose in STATIC:
            yield pose, "off"
            yield pose, "on"
    if suite != "tgs":
        for pose in SHIFTS:
            yield pose, shift_tgs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("tgs", "shift", "all"), default="all")
    parser.add_argument("--shift-tgs", choices=("off", "on"), default="on")
    args = parser.parse_args()
    launcher = Path.cwd() / "isaaclab.bat"
    if not launcher.is_file():
        parser.error("Run from the Isaac Lab directory containing isaaclab.bat")
    folder = SCRIPT.parents[1] / "outputs/ver002_physics" / datetime.now().strftime("suite_%Y%m%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    results = {}
    for pose, mode in suite_cases(args.suite, args.shift_tgs):
        values = run_case(launcher, folder, pose, mode)
        results[f"{pose}_{mode}"] = values
        if mode == "on" and pose in STATIC:
            baseline = results[f"{pose}_off"]
            results[f"{pose}_on_minus_off"] = {key: value - baseline[key] for key, value in values.items()}
        print(pose, mode, values, flush=True)
        (folder / "comparison.json").write_text(
            json.dumps(results, indent=2, allow_nan=False), encoding="utf-8"
        )
    print(f"Ver_002 suite OK: {folder}")


if __name__ == "__main__":
    main()
