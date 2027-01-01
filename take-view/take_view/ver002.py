"""Read finalized SM105BL experiments. The original USB rows stay on disk."""
from __future__ import annotations

from array import array
from datetime import datetime
import json
from pathlib import Path
import sys

from take_view.lab_columns import COP_MIN_TOTAL_KG, CORNERS, FEET, TakeColumns, _num
from take_view.ver002_review import Review

_SHARED = str(Path(__file__).resolve().parents[2] / "link" / "py")
if _SHARED not in sys.path:
    sys.path.insert(0, _SHARED)
from ver002_archive import FILES, SIM_FILES, REPORT_FILES, FORMAT, check_tree, read_json, verify

IDS = [11, 12, 13, 14, 15, 21, 22, 23, 24, 25]
JOINT = ("target", "temp_c", "speed_raw", "load_raw", "current_raw", "moving",
         "servo_status", "position_raw", "torque", "response", "error")
USB = ("crc_errors", "header_errors", "rx_gaps", "dropped_bytes", "duplicates", "rtt_ms", "epoch")
TIMING = ("control_ms", "peak_control_ms", "bus_failures", "peak_transaction_us", "stop_ms", "fault_detail")
SYSTEM = USB + TIMING + ("tx_drops", "uptime_ms", "crc_delta", "right_pct", "left_pct", "load_kg", "missing_servos", "missing_feet")
FOOT = ("saturated_mask", "tl_mv", "tr_mv", "br_mv", "bl_mv")


def channels():
    yield from ("sys." + k for k in ("seq", "seq_gap", "period_us", "sense_us", "dt_ms", "servo_ok", "out_mask") + SYSTEM)
    for ch in range(10):
        yield from (f"j{ch}." + k for k in ("cmd", "corr", "err", "volt", "amp", "watt") + JOINT)
    for foot in FEET:
        yield from (foot + "." + k for k in ("ok", "force_kg", "tl", "tr", "br", "bl", "cop_x", "cop_y") + FOOT)


def signature(folder):
    result = []
    listed = read_json(folder / "manifest.json")["files"]
    for name in (*FILES, "manifest.json", *(k for k in SIM_FILES + REPORT_FILES + ("imu.jsonl",) if k in listed)):
        path = folder / name
        check_tree(path)
        stat = path.stat()
        result.append((name, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return result


def records(folder, stream):
    pos = 0
    last = -1
    with (folder / (stream + ".jsonl")).open("rb") as handle:
        for line, raw in enumerate(handle, 1):
            row = json.loads(raw)
            stamp = row["t_ns"]
            if type(stamp) is not int or stamp < last or not isinstance(row["data"], dict):
                raise ValueError("Invalid row")
            yield line, pos, stamp / 1e9, row["data"]
            last = stamp
            pos += len(raw)


def project(data, timestamp):
    joints = data["joints"]
    feet = data["feet"]
    if ([j["id"] for j in joints] != IDS or [j["ch"] for j in joints] != list(range(10))
            or [foot["id"] for foot in feet] != [19, 29]):
        raise ValueError("Unexpected device order")
    ok = [j["status"] == "ok" for j in joints]
    out = dict(t=timestamp, seq=data["seq"], period_us=data["period_us"], sense_us=data["scan_us"],
               mode=data["drive"]["mode"], servo_ok=all(ok), as_ok=ok, ina_ok=ok,
               out_mask=sum(1 << ch for ch, j in enumerate(joints) if ok[ch] and j.get("torque") == 1))
    for key in JOINT + ("cmd", "corr", "volt", "amp"):
        field = {"cmd":"goal_deg", "corr":"actual_deg", "target":"target_deg", "position_raw":"raw"}.get(key, key)
        out[key] = [j.get(field) if valid or key in ("target", "error") else None for j, valid in zip(joints, ok)]
    out["response"] = [int(valid) for valid in ok]
    out["watt"] = [v * a if v is not None and a is not None else None for v, a in zip(out["volt"], out["amp"])]
    for name, node in zip(FEET, feet):
        valid = node["status"] == "ok"
        mask = node.get("foot_saturated_mask") if valid else None
        grams = node.get("foot_grams") or [None] * 4
        mv = node.get("foot_mv") or [None] * 4
        if len(grams) != 4 or len(mv) != 4:
            raise ValueError("Unexpected foot layout")
        kg = [g / 1000 if valid and g is not None and mask is not None and not mask & (1 << i)
              else None for i, g in enumerate(grams)]
        out[name] = dict(ok=valid, mask=15 if valid else None, saturated_mask=mask,
                         force_kg=sum(kg) if None not in kg else None,
                         corners={k: dict(force_kg=kg[i]) for i, (_, k) in enumerate(CORNERS)})
        for i, (short, _) in enumerate(CORNERS):
            out[name][short + "_mv"] = mv[i] if valid else None
    return out


def load(folder):
    from take_view.lab_policy import TakeContext
    from take_view.lab_analysis import MAX_EVENTS, MAX_COMMANDS

    manifest = verify(folder)
    meta = read_json(folder / "meta.json")
    ctx = read_json(folder / "context.json")
    if (meta["format_id"] != FORMAT or ctx["format_id"] != FORMAT or ctx["usb_version"] != 20 or ctx["foot_ids"] != [19, 29]
            or [j["id"] for j in ctx["joints"]] != IDS
            or any(j["ch"] != i or j["servo"] != "SM105BL" for i, j in enumerate(ctx["joints"]))):
        raise ValueError("Not a Ver_002 context")
    columns = TakeColumns([folder / "telemetry.jsonl"], folder)
    columns.memo["verified_manifest"] = manifest
    columns.memo["joint_ids"] = [j["id"] for j in ctx["joints"]]
    columns.part_prefix = ""
    columns.context = TakeContext()
    columns.context.present = True
    columns.context.robot = "Ver_002"
    columns.context.servos = ("SM105BL",) * 10
    columns.upright = columns.context.upright = (0.0,) * 10
    origin = datetime.fromisoformat(meta["started_at"]).timestamp()
    columns.origin = origin
    columns._t_off = array("d")
    columns.end_offset = meta["duration_ns"] / 1e9
    extra = columns._values
    for key in channels():
        scope, name = key.split(".")
        if (scope == "sys" and name in SYSTEM) or (scope in FEET and name in FOOT) or (scope.startswith("j") and name in JOINT):
            extra[key] = array("d")
    # Only retain compact numeric arrays and file offsets, never raw JSON trees.
    review = Review(IDS, ctx["joints"], ctx.get("neutral"), ctx.get("counts_per_turn"))
    by_seq = {}
    for line, pos, seconds, data in records(folder, "telemetry"):
        row = project(data, origin + seconds)
        review.sample(seconds, data, row, columns.n)
        extra["sys.missing_servos"].append(10 - sum(row["response"]))
        extra["sys.missing_feet"].append(sum(not row[name]["ok"] for name in FEET))
        right, left = (row[name]["force_kg"] for name in FEET)
        total = right + left if right is not None and left is not None else None
        extra["sys.load_kg"].append(_num(total))
        for key, load in (("right_pct", right), ("left_pct", left)):
            valid = total is not None and total >= COP_MIN_TOTAL_KG and min(right, left) >= 0
            extra["sys." + key].append(100 * load / total if valid else float("nan"))
        columns.append(row, 0, pos, line)
        columns._t_off.append(seconds)
        by_seq[data["seq"]] = line - 1
        for k in JOINT:
            for i, value in enumerate(row[k]):
                extra[f"j{i}.{k}"].append(_num(value))
        for name in FEET:
            for k in FOOT:
                extra[name + "." + k].append(_num(row[name][k]))
        for k in ("tx_drops", "uptime_ms"):
            extra["sys." + k].append(_num(data.get(k)))
    if columns.n != meta["counts"]["telemetry"]:
        raise ValueError("Telemetry count mismatch")
    for k in USB + TIMING:
        extra["sys." + k] = array("d", [float("nan")]) * columns.n
    count = 0
    for count, _, _, data in records(folder, "diagnostics"):
        i = by_seq.get(data.get("seq"))
        if i is None:
            continue
        if data.get("kind") == "usb":
            fields = USB
        elif data.get("kind") == "timing" and data.get("boot_id") == ctx["boot_id"]:
            fields = TIMING
        else:
            continue
        for k in fields:
            extra["sys." + k][i] = _num(data.get(k))
    if count != meta["counts"]["diagnostics"]:
        raise ValueError("Diagnostics count mismatch")
    crc = extra["sys.crc_errors"]
    previous = epoch = None
    for value, current in zip(crc, extra["sys.epoch"]):
        current = current if current == current else None
        valid = previous is not None and current == epoch and value >= previous
        extra["sys.crc_delta"].append(value - previous if valid else float("nan"))
        if value == value:
            previous, epoch = value, current
    for stream, limit in (("events", MAX_EVENTS), ("commands", MAX_COMMANDS)):
        entries = []
        count = 0
        for count, _, seconds, data in records(folder, stream):
            review.record(seconds, data)
            if count > limit:
                continue
            text = data.get("message") or " ".join(f"{k}={v}" for k, v in data.items() if v is not None)
            entry = dict(offset=seconds, text=text)
            if stream == "events":
                # A normal RS485 reply includes "error=0". Do not feed USB
                # messages to the old substring-based error detector.
                level = "info"
                if data.get("mode") == "fault" or data.get("reason") == "OFF_UNCONFIRMED":
                    level = "error"
                elif (data.get("reason") == "HEARTBEAT_TIMEOUT" or data.get("stage") == "hold_requested" or data.get("mode") == "protective_hold" or
                      (data.get("stage") == "stop_requested" and data.get("reason") != "USER_STOP")):
                    level = "warn"
                entry.update(level=level, joint=data.get("ch"))
            elif data.get("stage") == "dispatch" and data.get("op") != "lease":
                entry["mask"] = data.get("mask")
            entries.append(entry)
        if count != meta["counts"][stream]:
            raise ValueError("Event or command count mismatch")
        columns.memo[stream] = (entries, count)
    if meta.get("sim_record_error"):
        columns.memo["sim_error"] = True
    if "comparison.jsonl" in manifest["files"]:
        from take_view import sim_review
        try:
            columns.memo["sim"] = sim_review.read(folder, meta["counts"])
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError):
            columns.memo["sim_error"] = True
    columns.memo["review"] = review.summary(columns)
    return columns
