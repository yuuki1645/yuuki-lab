"""Optional, outbound-only Sim mirror. Never owns the serial port or a drive lease."""
import logging
import math
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "robot_description"))
from hub_link import LIMITS
from ver002_sim_record import match_usb
from ver002_sim_analysis import foot_values
from ver002_limits import FEEDBACK_DEG
from ver002_compare import IDS, valid_sim, valid_corner_loads
from ver002_sync import (ACTIONS, LEVEL, MEASURED, PRESETS, fallen, MODEL, NAMES,
                         NS, MAX_AGE, lan_ip, valid_pose, valid_rotation)

CONFIG = Path.home() / ".yuuki-lab" / "sim_compare.yaml"


def settings(path):
    """Flat config, same subset as storage.yaml. Never connect by default."""
    opts = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or key in opts or key not in ("enabled", "host", "port", "auto_connect"):
            raise ValueError("sim_compare.yaml")
        opts[key] = value.strip().strip('"').strip("'")
    if opts.get("enabled") != "true":
        return None
    host = lan_ip(opts["host"])
    port = int(opts.get("port", 8795))
    if not 1 <= port <= 65535 or opts.get("auto_connect", "true") not in ("true", "false"):
        raise ValueError("sim_compare.yaml")
    return f"http://{host}:{port}", opts.get("auto_connect", "true") == "true"


ACK_TIMEOUT_NS = 1_500_000_000
CONTINUOUS = ("preview", "follow")


def review_pose(sample, action):
    """Return Sim-only angles and a diagnostic. Never modify the USB sample."""
    if action in PRESETS:
        return list(PRESETS[action]), {}
    if sample is None:
        return None, dict(issue="usb")
    nodes = sample["nodes"][:10]
    if [n["id"] for n in nodes] != list(IDS):
        return None, dict(issue="layout")
    for i, n in enumerate(nodes):
        if n["status"] != "ok" or n["error"] or n["ch"] != i:
            return None, dict(issue="node", axis=IDS[i])
    drive = sample["drive"]
    if drive["fault"] != "none" or drive["unconfirmed"]:
        return None, dict(issue="fault")
    follow = action == "follow"
    if follow and (drive["mode"] not in ("holding", "moving", "protective_hold")
                   or drive["mask"] != 0x3ff or any(n["torque"] != 1 for n in nodes)):
        return None, dict(issue="drive")
    values, corrections = [], []
    for i, node in enumerate(nodes):
        raw = node["goal_deg" if follow else "delta_deg"]
        if type(raw) not in (int, float) or not math.isfinite(raw):
            return None, dict(issue="missing", axis=IDS[i])
        lo, hi = LIMITS[i]
        lower, upper = FEEDBACK_DEG[i]
        value = min(hi, max(lo, raw))
        if not follow and not lower <= raw <= upper:
            return None, dict(issue="feedback", axis=IDS[i], degrees=raw)
        if value != raw:
            if follow:
                return None, dict(issue="range", axis=IDS[i], degrees=raw)
            corrections.append(dict(axis=IDS[i], measured=raw, simulated=value))
        values.append(value)
    if not valid_pose(values):
        return None, dict(issue="range")
    return values, dict(corrections=corrections) if corrections else {}


def placement(sample, action):
    values, detail = review_pose(sample, action)
    if values is None or action not in MEASURED:
        return values, {}, detail
    imu = sample.get("waist")
    if imu is None:
        return values, dict(orientation_wxyz=list(LEVEL)), dict(detail, waist="level")
    q = imu.get("orientation_wxyz")
    if not imu.get("valid") or not valid_rotation(q):
        return None, {}, dict(detail, issue="imu")
    cal = imu.get("calibration", {})
    source = "calibrated" if all(cal.get(k) for k in ("gyro", "level", "forward")) else "raw"
    return values, dict(orientation_wxyz=list(q), imu_seq=imu["seq"]), dict(detail, waist=source)


def timing_fields(source):
    return {key: source[key] for key in ("age_ns", "limit_ns", "stage") if key in source}


def confirmation(result, packet, now):
    if not result or result["state"] != "sent":
        return result
    ack = (packet or {}).get("sync_ack")
    if ack and ack.get("command_id") == result["command_id"] and ack.get("action") == result["action"]:
        if ack["status"] == "rejected":
            return dict(result, state="rejected", issue=ack.get("issue"), **timing_fields(ack))
        if ack["status"] == "applied":
            return dict(result, state="applied")
    # Old peers attest only joint goals. Never report an IMU pose applied by them.
    if (packet and "sync_ack" not in packet and packet.get("applied_ns") == result["sent_ns"]
            and result.get("waist") in (None, "level")):
        return dict(result, state="applied")
    if now >= result["deadline"]:
        return dict(result, state="timeout", issue="timeout")
    return result


def pose(sample, action):
    return review_pose(sample, action)[0]


class Clock:
    """Lowest-delay offset over the last 20 exchanges, main minus sub."""
    def __init__(self):
        self.history = []

    def update(self, t0, t1, t2, t3):
        delay = t3 - t0 - (t2 - t1)
        if t2 < t1 or not 0 <= delay < MAX_AGE:
            raise ValueError("clock sample too old")
        self.history = self.history[-19:] + [(delay, ((t1 - t0) + (t2 - t3)) // 2)]
        return delay, min(self.history)[1]


def live_feet(history, packet, aligned, now, mode, info, reply_ns=None):
    """Read-only projection. Never combine a held pose with contact forces."""
    if packet is None:
        return dict(status="waiting")
    if reply_ns is not None and aligned > reply_ns:
        return dict(status="outside_window")
    if packet.get("pose_held") or packet.get("sync_mode") in MEASURED:
        return dict(status="held")
    if fallen(packet):
        return dict(status="fallen")
    match, reason = match_usb(history, aligned, now)
    if not match:
        return dict(status=reason)
    seq, stamp, feet = match[:3]
    if [f["id"] for f in feet] != [19, 29]:
        return dict(status="no_recent_usb")
    values = foot_values(feet, packet["feet"])
    comparing = (mode == packet.get("sync_mode") == "follow"
                 and info["state"] in ("sent", "ready") and not info.get("issue"))
    if not comparing:
        for key in values:
            if key.endswith("_diff"):
                values[key] = None
    return dict(status="follow" if comparing else "reference", real_seq=seq,
                lag_ms=round((aligned - stamp)/1e6, 1), age_ms=round((now - aligned)/1e6, 1),
                **values)


def live_comparison(history, packet, aligned, now, feet, connection, generation):
    """Read-only aligned pair. Reference/held views do not supply physical deltas."""
    if feet["status"] not in ("follow", "reference") or packet is None:
        return None
    match, _ = match_usb(history, aligned, now)
    if not match or len(match) != 4 or match[0] != feet["real_seq"]:
        return None
    seq, _, real_feet, nodes = match
    if [n["id"] for n in nodes] != list(IDS):
        return None
    sim_joints = packet.get("joints")
    if not sim_joints or [j["id"] for j in sim_joints] != list(IDS):
        return None

    def finite(value):
        return value if type(value) in (int, float) and math.isfinite(value) else None

    joints = []
    for real, sim in zip(nodes, sim_joints, strict=True):
        ok = real["status"] == "ok" and real["error"] == 0
        joints.append(dict(id=real["id"],
                           real_deg=finite(real.get("delta_deg")) if ok else None,
                           real_goal_deg=finite(real.get("goal_deg")) if ok and real.get("torque") == 1 else None,
                           sim_deg=finite(sim.get("actual_deg")), sim_goal_deg=finite(sim.get("goal_deg")),
                           volt=finite(real.get("volt")) if ok else None,
                           amp=finite(real.get("amp")) if ok else None))
    soles = {}
    keys = ("top_left", "top_right", "bottom_right", "bottom_left")  # USB wire order
    for side, node in zip(("right", "left"), real_feet, strict=True):
        grams = node.get("foot_grams")
        real = None
        if (node["status"] == "ok" and node["error"] == 0 and isinstance(grams, list)
                and len(grams) == 4 and all(finite(v) is not None and v >= 0 for v in grams)):
            sat = node.get("foot_saturated_mask", 0)
            real = dict(ok=True, seq=seq, mask=15, force_kg=sum(grams)/1000,
                        corners={key: dict(force_kg=grams[i]/1000, saturated=bool(sat & (1 << i)))
                                 for i, key in enumerate(keys)})
        sim = valid_corner_loads(packet["feet"][side])
        soles[side] = dict(real=real, sim=None if sim is None else dict(
            ok=True, seq=packet["seq"], mask=15, force_kg=sum(sim.values())/9.80665,
            corners={key: dict(force_kg=v/9.80665) for key, v in sim.items()}))
    return dict(connection=connection, generation=generation, revision=packet["revision"],
                sim_seq=packet["seq"], real_seq=seq, aligned_ms=aligned/1e6,
                status=feet["status"], lag_ms=feet["lag_ms"], age_ms=feet["age_ms"],
                joints=joints, soles=soles)


class Mirror:
    def __init__(self, url, auto, read, stop, record=None):
        self.record = record
        self.connection = 0
        self.url, self.read, self.stop = url, read, stop
        self.lock = threading.Lock()
        self.enabled = auto
        self.mode = "standby"
        self.generation = 0
        self.reason = None
        self.result = None
        self.info = {"state": "connecting" if auto else "off"}
        self.latest = None
        self.live_epoch = self.aligned_ns = self.reply_ns = None

    def status(self, epoch=None, history=()):
        with self.lock:
            info = dict(self.info, mode=self.mode, enabled=self.enabled, reason=self.reason,
                        result=self.result)
            if epoch is not None and self.enabled:
                packet = self.latest if self.live_epoch == epoch else None
                now = time.monotonic_ns()
                info["feet"] = live_feet(history, packet, self.aligned_ns, now,
                                         self.mode, self.info, self.reply_ns)
                info["comparison"] = live_comparison(history, packet, self.aligned_ns, now,
                                                      info["feet"], self.connection, self.generation)
            return info

    def select(self, action):
        with self.lock:
            if action not in ("connect", "off", "standby", *ACTIONS):
                return False
            if action in ("connect", "off"):
                self.enabled = action == "connect"
                self.mode = "standby"
                self.latest = None
                self.info = {"state": "connecting" if self.enabled else "off"}
            else:
                if not self.enabled or (action != "standby" and self.latest is None):
                    return False
                self.mode = action
            self.reason = None
            self.result = None
            self.generation += 1
            return True

    def _capture(self, epoch, stamp, state, selected, packet=None, offset=None, delay=None, detail=None):
        if self.record is None:
            return
        try:
            event = dict(connection=self.connection, state=state, selected=selected)
            if detail:
                event.update(detail)
            sample = None
            if packet is not None:
                event.update(revision=packet["revision"], applied=packet.get("sync_mode"),
                             fallen=fallen(packet))
                sample = dict(packet=packet, connection=self.connection, selected=selected,
                              offset_ns=offset, rtt_ns=delay)
                if state in ("no_sample", "stale", "rejected") or event["fallen"] or packet.get("pose_held"):
                    sample["sync_held"] = True
            self.record(epoch, event, sample, stamp)
        except Exception:
            logging.exception("Sim recording callback failed")

    def run(self):
        import socketio
        import requests
        while not self.stop.is_set():
            if not self.enabled:
                self.stop.wait(.25)
                continue
            try:
                with requests.Session() as http:
                    http.trust_env = False
                    client = socketio.Client(http_session=http, reconnection=False,
                                             request_timeout=2, handle_sigint=False)
                    try:
                        client.connect(self.url, namespaces=[NS], transports=["polling"],
                                       auth={"model": MODEL}, wait_timeout=2)
                        self.connection += 1
                        self.exchange(client)
                    finally:
                        client.disconnect()
            except Exception as exc:
                logging.warning("Sim comparison disconnected: %s", exc)
            with self.lock:
                if self.mode != "standby":
                    self.reason = "link_lost"
                self.mode = "standby"
                if self.result and self.result["state"] == "sent":
                    self.result = dict(self.result, state="timeout", issue="link_lost")
                self.latest = None
                self.info = {"state": "disconnected" if self.enabled else "off"}
            self._capture(self.read()[0], time.monotonic_ns(), self.info["state"], "standby")
            self.stop.wait(1)

    def exchange(self, client):
        from socketio.exceptions import TimeoutError as ReplyTimeout
        clock = Clock()
        timeouts = 0
        packet = previous = offset = last_epoch = revision = None
        while client.connected and self.enabled and not self.stop.is_set():
            epoch, sample = self.read()
            with self.lock:
                if last_epoch is not None and last_epoch != epoch:
                    self.mode, self.reason, self.result = "standby", "session", None
                    self.generation += 1
                action, generation = self.mode, self.generation
            last_epoch = epoch
            command, detail = None, {}
            if action != "standby" and packet is not None:
                values, extra, detail = placement(sample, action)
                key = (generation, epoch, sample["seq"] if sample else None, extra.get("imu_seq"))
                if values is not None and key != previous:
                    command = dict(op="sim_sync", model=MODEL, names=NAMES, action=action,
                                   deg=values, revision=revision, sent_ns=time.monotonic_ns() + offset, **extra)
                    command["command_id"] = str(command["sent_ns"])
                    # A missed reply never justifies re-stamping an old USB frame.
                    previous = key
            uncertain = False
            t0 = time.monotonic_ns()
            try:
                reply = client.call("exchange", command, namespace=NS, timeout=.7)
                timeouts = 0
            except ReplyTimeout:
                # Skip an isolated missing ACK. A persistent failure needs a new link.
                timeouts += 1
                if timeouts >= 3 or not client.connected:
                    raise
                uncertain = True
                reply = {"status": "waiting"}
            t3 = time.monotonic_ns()
            state = reply["status"]
            uncertain |= state == "sent"
            delay = None
            new = reply.get("packet")
            if new is not None:
                if not valid_sim(new, new.get("revision")):
                    raise ValueError("Sim model/schema mismatch")
                if t3 - t0 >= MAX_AGE:
                    new, state = None, "waiting"
                else:
                    delay, offset = clock.update(t0, reply["t1"], reply["t2"], t3)
                    if t3 + offset - new["bridge_received_ns"] > MAX_AGE:
                        new, state = None, "waiting"
            changed = new is not None and revision is not None and new["revision"] != revision
            if new is not None:
                revision = new["revision"]
            if changed and action in CONTINUOUS:
                detail = dict(issue="session")
            if detail.get("issue") and state in ("ready", "fallen"):
                state = "no_sample"
            if command and state == "waiting" and not uncertain:
                detail["issue"] = "waiting"
            if reply.get("issue"):
                detail["issue"] = reply["issue"]
                detail.update(timing_fields(reply))
            info = dict(state=state, **detail)
            if new is not None:
                info.update(rtt_ms=round(delay/1e6, 2), offset_ms=round(offset/1e6, 2),
                            sim_seq=new["seq"], rtf=new["real_time_factor"],
                            pose_held=new.get("pose_held", False),
                            applied=new.get("sync_mode", "waiting"))
                ack = new.get("sync_ack")
                if (action in CONTINUOUS and not detail.get("issue") and ack
                        and ack.get("action") == action and ack["status"] == "rejected"):
                    detail.update(timing_fields(ack))
                    info.update(timing_fields(ack))
                    info["issue"] = detail["issue"] = ack.get("issue")
            event = dict(detail)
            if command and action not in CONTINUOUS:
                event["command_id"] = command["command_id"]
            with self.lock:
                if self.enabled:
                    self.info = info
                    self.latest = new
                    self.reply_ns = t3
                    self.live_epoch = epoch
                    self.aligned_ns = new["received_ns"] - offset if new else None
                if generation == self.generation:
                    if action in ("align", *PRESETS):
                        self.mode = "standby"
                        self.result = dict(action=action, state=state, **detail)
                        if command:
                            # A lost polling reply may still have reached Isaac.
                            if uncertain:
                                self.result.update(state="sent", sent_ns=command["sent_ns"],
                                                   deadline=t0 + ACK_TIMEOUT_NS)
                            self.result["command_id"] = command["command_id"]
                    elif action in CONTINUOUS:
                        # Missing USB/Sim frames and expired commands skip this
                        # update only. Never cross a Sim reset or follow a fall.
                        if changed or state == "rejected" or (
                                action == "follow" and new and fallen(new)):
                            self.mode = "standby"
                            self.reason = "session" if changed else (
                                "rejected" if state == "rejected" else "fallen")
                    result = confirmation(self.result, new, t3)
                    if result is not self.result:
                        self.result = result
                        event.update(command_id=result["command_id"], outcome=result["state"],
                                     action=result["action"], issue=result.get("issue"),
                                     **timing_fields(result))
            self._capture(epoch, t3, state, action, new, offset, delay, event)
            packet = new
            self.stop.wait(max(.002, .05 - (time.monotonic_ns()-t0)/1e9))


def start(session, lock, stop, config):
    def read():
        with lock:
            now = session.clock()
            fresh = (session.usb_open and session._drive_fresh(now)
                     and now - session.sample_at < .4)
            return session.epoch, dict(session.sample, waist=session.waist.snapshot(now)) if fresh else None

    def record(epoch, event, sample, stamp):
        # Never hold the mirror lock here. Ignore replies crossing a USB restart.
        with lock:
            if session.epoch == epoch and session.recorder is not None:
                session.recorder.record_sim(event, sample, stamp)

    url, auto = settings(config) or (None, False)
    if not url:
        return None
    import requests, socketio  # Fail before starting the thread if dependencies are missing.
    mirror = Mirror(url, auto, read, stop, record)
    threading.Thread(target=mirror.run, daemon=True, name="sim-only").start()
    return mirror
