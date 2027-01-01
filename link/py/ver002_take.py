"""Ver_002 take writer for the recorder worker, never the USB control loop."""
from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
import time
import uuid

from ver002_sim_record import SimCapture, FILES as SIM_FILES
from private_storage import Roots, check_tree
from ver002_limits import COMMAND_DEG, FEEDBACK_DEG, HOLD_DEG
from ver002_usb_proto import NODES
from ver002_usb_v20 import PREVIOUS_COMMAND_DEG, PREVIOUS_HOLD_DEG, PREVIOUS_FEEDBACK_DEG

FORMAT = "ver002_take_v1"
DOCS = Path(__file__).resolve().parents[1] / "schema"
STREAMS = ("telemetry", "commands", "events", "diagnostics")
FILES = ("meta.json", "context.json", "schema.md", *(s + ".jsonl" for s in STREAMS))


def atomic(path: Path, text: str):
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"


def digest(path: Path):
    import hashlib
    sha = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            size += len(block)
            sha.update(block)
    return {"bytes": size, "sha256": sha.hexdigest()}


def allocate(root: Path, now: datetime):
    day = root / "experiments" / now.strftime("%Y/%m/%d")
    check_tree(day)
    day.mkdir(parents=True, exist_ok=True)
    counter = day / ".last_index"
    check_tree(counter)
    last = int(counter.read_text()) if counter.exists() else 0
    for entry in day.glob("[0-9]*_*"):
        prefix = entry.name.partition("_")[0]
        if prefix.isdecimal():
            last = max(last, int(prefix))
    while True:
        last += 1
        folder = day / f"{last:03d}_{now:%H%M%S}"
        try:
            folder.mkdir()
            break
        except FileExistsError:
            continue
    atomic(counter, str(last))
    return folder


class Take:
    def __init__(self, roots: Roots, *, boot_id: int, git_commit: str | None,
                 firmware: str | None, controls: dict, name="", notes="", start_ns=None, started_at=None,
                 limits_profile="margins"):
        now = started_at or datetime.now().astimezone()
        self.start_ns = time.monotonic_ns() if start_ns is None else start_ns
        self.path = allocate(roots.local, now)
        self.meta = dict(format_id=FORMAT, experiment_id=uuid.uuid4().hex,
                         started_at=now.isoformat(), name=name, notes=notes)
        self.boot_id = boot_id
        command, hold, feedback = {
            "margins": (COMMAND_DEG, HOLD_DEG, FEEDBACK_DEG),
            "previous_split": (PREVIOUS_COMMAND_DEG, PREVIOUS_HOLD_DEG, PREVIOUS_FEEDBACK_DEG),
            "unknown": ((None,) * 10,) * 3,
        }[limits_profile]
        joints = [dict(ch=ch, id=node_id, name=label, servo="SM105BL",
                       command_deg=command[ch], hold_deg=hold[ch],
                       feedback_deg=feedback[ch])
                  for node_id, kind, ch, label in NODES if kind == "servo"]
        context = dict(format_id=FORMAT, boot_id=boot_id, usb_version=20,
                       git_commit=git_commit, firmware=firmware, controls=controls,
                       limits_profile=limits_profile,
                       joints=joints, neutral=2048, counts_per_turn=4096,
                       foot_ids=[node[0] for node in NODES if node[1] == "foot"])
        atomic(self.path / "context.json", encode(context))
        atomic(self.path / "schema.md", (DOCS / (FORMAT + ".md")).read_text(encoding="utf-8"))
        self.counts = dict.fromkeys(STREAMS, 0)
        self.sim = SimCapture(self, encode)
        self.handles = {}
        try:
            for stream in STREAMS:
                self.handles[stream] = (self.path / (stream + ".jsonl")).open("x", encoding="utf-8")
        except BaseException:
            self.abort()
            raise

    def append(self, stream, data, *, received_ns=None):
        stamp = time.monotonic_ns() if received_ns is None else received_ns
        if stamp < self.start_ns:
            raise ValueError("Record precedes take start")
        if not isinstance(data, dict):
            raise ValueError("Expected an object")
        if stream == "telemetry" and "joints" not in data:
            raise ValueError("Use snapshot() for decoded v20 samples")
        row = encode(dict(t_ns=stamp - self.start_ns, data=data))
        if stream == "imu" and stream not in self.handles:
            self.handles[stream] = (self.path / "imu.jsonl").open("x", encoding="utf-8")
            self.counts[stream] = 0
        self.handles[stream].write(row)
        self.counts[stream] += 1
        if stream == "telemetry":
            self.sim.observe(data, stamp)

    def snapshot(self, sample, *, received_ns=None):
        """Accept a decoded USB v20 snapshot, not the Hub compatibility frame."""
        if sample["boot_id"] != self.boot_id or [n["id"] for n in sample["nodes"]] != [n[0] for n in NODES]:
            raise ValueError("Wrong boot or device layout")
        nodes = sample["nodes"]
        joints = []
        for n, target in zip(nodes[:10], sample["drive"]["targets"], strict=True):
            row = {k: n[k] for k in ("id", "ch", "status", "error", "raw", "goal_raw", "goal_deg",
                   "speed_raw", "load_raw", "volt", "current_raw", "amp", "temp_c", "torque",
                   "moving", "servo_status")}
            row["target_deg"] = None if target is None else (target - 2048) * 360 / 4096
            row["actual_deg"] = n["delta_deg"]
            joints.append(row)
        feet = [{k: n.get(k) for k in ("id", "status", "error", "foot_mv", "foot_grams",
                                       "foot_saturated_mask")} for n in nodes[10:]]
        data = {k: sample[k] for k in ("seq", "uptime_ms", "period_us", "scan_us", "tx_drops", "drive")}
        self.append("telemetry", dict(data, joints=joints, feet=feet), received_ns=received_ns)

    def abort(self):
        """Leave unfinished files for inspection. A missing manifest excludes them."""
        self.sim.close()
        from contextlib import ExitStack
        with ExitStack() as stack:
            for f in self.handles.values():
                stack.callback(f.close)
            self.handles.clear()

    def flush(self):
        self.sim.flush()
        for f in self.handles.values():
            f.flush()

    def finish(self, reason: str, *, dropped=0, end_ns=None, ended_at=None):
        if not self.handles:
            raise ValueError("Already closed")
        has_sim = bool(self.sim.handles)
        self.abort()
        files = FILES + (("imu.jsonl",) if "imu" in self.counts else ())
        if has_sim and not self.sim.failed:
            files += SIM_FILES
            self.counts.update(self.sim.counts)
            if self.sim.report is not None:
                try:
                    reports = self.sim.report.files()
                    (self.path / "analysis").mkdir()
                    for name, content in reports.items():
                        atomic(self.path / name, content)
                    files += tuple(reports)
                except Exception:
                    logging.exception("Optional report write failed")
                    self.meta["sim_analysis_error"] = True
        self.meta.update(ended_at=(ended_at or datetime.now().astimezone()).isoformat(), reason=reason,
                         duration_ns=(end_ns or time.monotonic_ns()) - self.start_ns,
                         counts=self.counts, dropped=dropped)
        atomic(self.path / "meta.json", encode(self.meta))
        manifest = dict(format_id=FORMAT, experiment_id=self.meta["experiment_id"],
                        files={name: digest(self.path / name) for name in files})
        atomic(self.path / "manifest.json", encode(manifest))
        return self.path
