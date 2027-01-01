"""Shared numeric projection for the private viewer and compact experiment reports."""
import csv
import io
import json
import math
from collections import Counter

IDS = (11, 12, 13, 14, 15, 21, 22, 23, 24, 25)
FILES = tuple("analysis/" + name for name in (
    "summary.json", "joint_statistics.json", "foot_statistics.json", "sync_statistics.json",
    "anomalies.json", "comparison_downsampled.csv"))
MODES = {"preview", "align", "follow", "reset", "crouch", "waiting", "standby"}
STATES = {"ready", "sent", "waiting", "off", "disconnected", "fallen", "no_sample", "stale", "rejected"}


def num(x):
    return x if type(x) in (int, float) and math.isfinite(x) else None


def delta(real, sim):
    return real - sim if real is not None and sim is not None else None


def load_kg(node):
    grams = node.get("foot_grams")
    if (node["status"] == "ok" and not node.get("error") and node.get("foot_saturated_mask") == 0
            and isinstance(grams, list) and len(grams) == 4 and all(num(g) is not None and g >= 0 for g in grams)):
        return sum(grams) / 1000
    return None


def foot_values(real_feet, sim_feet):
    row = {}
    for i, side in enumerate(("right", "left")):
        row[side] = load_kg(real_feet[i]) if real_feet else None
        force = num(sim_feet[side].get("normal_n")) if sim_feet else None
        row["sim_"+side] = force / 9.80665 if force is not None else None
    for prefix in ("", "sim_"):
        left, right = row[prefix+"left"], row[prefix+"right"]
        total = left + right if left is not None and right is not None else None
        row[prefix+"total"] = total
        row[prefix+"left_pct"] = 100 * left / total if total is not None and total >= .02 else None
    for name in ("left", "right", "total", "left_pct"):
        row[name+"_diff"] = delta(row[name], row["sim_"+name])
    return row


def project(sample, pair, usb):
    p = sample["packet"]
    if ([j["id"] for j in p["joints"]] != list(IDS)
            or any(j["ch"] != ch for ch, j in enumerate(p["joints"]))):
        raise ValueError("Invalid Sim joint order")
    row = {"rtf": num(p.get("real_time_factor")), "rtt_ms": sample["rtt_ns"] / 1e6,
           "lag_ms": pair["lag_ns"] / 1e6 if usb else None,
           "base_z": num(p["base"]["position_m"][2])}
    for i, axis in enumerate("xyz"):
        row["com_" + axis] = num(p["com_world_m"][i])
    for ch, j in enumerate(p["joints"]):
        r = usb["joints"][ch] if usb else None
        valid = r and r["status"] == "ok" and not r.get("error")
        key = f"j{ch}."
        row[key+"actual"] = num(r.get("actual_deg")) if valid else None
        row[key+"goal"] = num(r.get("goal_deg")) if valid and r.get("torque") == 1 else None
        row[key+"amp"] = num(r.get("amp")) if valid else None
        row[key+"sim"] = num(j["actual_deg"])
        row[key+"sim_goal"] = num(j["goal_deg"])
        row[key+"torque"] = num(j.get("torque_nm"))
        row[key+"diff"] = delta(row[key+"actual"], row[key+"sim"])
    row.update(foot_values(usb["feet"] if usb else None, p["feet"]))
    return row


class Stats:
    def __init__(self):
        self.n = self.total = self.absolute = self.peak = 0

    def add(self, value):
        if value is not None:
            self.n += 1
            self.total += value
            self.absolute += abs(value)
            self.peak = max(self.peak, abs(value))

    def result(self):
        return dict(n=self.n, mean=self.total/self.n if self.n else None,
                    mean_abs=self.absolute/self.n if self.n else None, max_abs=self.peak if self.n else None)


class Report:
    """Bounded memory. Keep every k-th sample and double k as the take grows."""
    def __init__(self):
        self.n = self.matched = self.follow = 0
        self.step = 1
        self.rows = []
        self.events = []
        self.transitions = []
        self.states, self.modes, self.misses = Counter(), Counter(), Counter()
        self.axes = [Stats() for _ in IDS]
        self.feet = {key: Stats() for key in ("left", "right", "total", "left_pct")}
        self.sync = {key: Stats() for key in ("lag_ms", "rtt_ms", "rtf")}
        self.last = None

    def event(self, t, data):
        state = data.get("state")
        if state not in STATES:
            state = "unknown"
        self.states[state] += 1
        fallen = data.get("fallen") is True
        alert = "fallen" if fallen else state if state not in ("sent", "ready") else None
        if alert and alert != self.last and len(self.events) < 1000:
            self.events.append(dict(t=t, kind=alert))
        self.last = alert

    def add(self, t, sample, pair, usb):
        row = project(sample, pair, usb)
        mode = pair.get("sync_mode")
        mode = mode if mode in MODES else "unknown"
        if len(self.transitions) < 1000 and (not self.transitions or self.transitions[-1]["mode"] != mode):
            self.transitions.append(dict(t=t, mode=mode))
        self.modes[mode] += 1
        if usb:
            self.matched += 1
        else:
            why = pair.get("unmatched")
            self.misses[why if why in ("no_recent_usb", "stale_sim", "outside_window") else "unknown"] += 1
        for key, stat in self.sync.items():
            stat.add(row[key])
        eligible = bool(usb and mode == "follow" and pair["selected"] == "follow"
                        and not sample.get("sync_held"))
        if eligible:
            self.follow += 1
            for ch, stat in enumerate(self.axes):
                stat.add(row[f"j{ch}.diff"])
            for name, stat in self.feet.items():
                stat.add(row[name+"_diff"])
        if self.n % self.step == 0:
            self.rows.append(dict(t_s=t, mode=mode, follow_pair=int(eligible),
                                  sim_seq=num(pair["sim_seq"]), real_seq=num(pair["real_seq"]), **row))
            if len(self.rows) >= 1000:
                self.rows = self.rows[::2]
                self.step *= 2
        self.n += 1
        return row

    def summary(self):
        return dict(samples=self.n, matched=self.matched, follow=self.follow,
                    match_rate=self.matched/self.n if self.n else None,
                    modes=self.modes, transitions=self.transitions, states=self.states, unmatched=self.misses,
                    sync={key: value.result() for key, value in self.sync.items()},
                    joints=[dict(id=i, **s.result()) for i, s in zip(IDS, self.axes)],
                    feet={key: value.result() for key, value in self.feet.items()},
                    difference="real - sim, matched follow only", csv_stride=self.step,
                    units="angles deg, loads kg equivalent, left_pct pp, torque Nm, amp A, positions m")

    def files(self):
        report = self.summary()
        stats = [report, report["joints"], report["feet"], report["sync"], self.events]
        result = {key: json.dumps(obj, allow_nan=False, indent=2) + "\n"
                  for key, obj in zip(FILES[:-1], stats)}
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(self.rows[0]) if self.rows else ["t_s", "mode"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(self.rows)
        result[FILES[-1]] = buf.getvalue()
        return result
