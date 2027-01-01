"""Optional, outbound-only Sim mirror. Never owns the serial port or a drive lease."""
import logging
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "robot_description"))
from ver002_compare import IDS, valid_sim
from ver002_sync import fallen, MODEL, NAMES, NS, MAX_AGE, lan_ip, valid_pose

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


def pose(sample, action):
    if action == "reset":
        return [0.] * 10
    if sample is None:
        return None
    nodes = sample["nodes"][:10]
    if ([n["id"] for n in nodes] != list(IDS) or
            any(n["status"] != "ok" or n["error"] or n["ch"] != i for i, n in enumerate(nodes))):
        return None
    drive = sample["drive"]
    if drive["fault"] != "none" or drive["unconfirmed"]:
        return None
    key = "delta_deg"
    if action == "follow":
        # A mixed measured/goal pose would silently invalidate a physics comparison.
        if (drive["mode"] not in ("holding", "moving", "protective_hold")
                or drive["mask"] != 0x3ff or any(n["torque"] != 1 for n in nodes)):
            return None
        key = "goal_deg"
    values = [n[key] for n in nodes]
    return values if valid_pose(values) else None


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
        self.info = {"state": "connecting" if auto else "off"}
        self.latest = None

    def status(self):
        with self.lock:
            return dict(self.info, mode=self.mode, enabled=self.enabled, reason=self.reason)

    def select(self, action):
        with self.lock:
            if action not in ("connect", "off", "standby", "align", "reset", "preview", "follow"):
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
            self.generation += 1
            return True

    def _capture(self, epoch, stamp, state, selected, packet=None, offset=None, delay=None):
        if self.record is None:
            return
        try:
            event = dict(connection=self.connection, state=state, selected=selected)
            sample = None
            if packet is not None:
                event.update(revision=packet["revision"], applied=packet.get("sync_mode"),
                             fallen=fallen(packet))
                sample = dict(packet=packet, connection=self.connection, selected=selected,
                              offset_ns=offset, rtt_ns=delay)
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
                self.mode = "standby"
                self.latest = None
                self.reason = None
                self.info = {"state": "disconnected" if self.enabled else "off"}
            self._capture(self.read()[0], time.monotonic_ns(), self.info["state"], "standby")
            self.stop.wait(1)

    def exchange(self, client):
        clock = Clock()
        packet = previous = offset = last_epoch = None
        while client.connected and self.enabled and not self.stop.is_set():
            with self.lock:
                action, generation = self.mode, self.generation
            epoch, sample = self.read()
            if last_epoch is not None and last_epoch != epoch:
                action = "standby"
                self.select(action)
            last_epoch = epoch
            command = None
            note = None
            if action != "standby" and packet is not None:
                values = pose(sample, action)
                if values is None:
                    note = "no_sample"
                else:
                    key = (generation, epoch, sample["seq"] if sample else None)
                    if key != previous:
                        command = dict(op="sim_sync", model=MODEL, names=NAMES, action=action,
                                       deg=values, revision=packet["revision"],
                                       sent_ns=time.monotonic_ns() + offset)
                        previous = key
            t0 = time.monotonic_ns()
            reply = client.call("exchange", command, namespace=NS, timeout=.7)
            t3 = time.monotonic_ns()
            state = reply["status"]
            delay = None
            new = reply.get("packet")
            info = dict(state=state)
            if new is not None:
                if not valid_sim(new, new.get("revision")):
                    raise ValueError("Sim model/schema mismatch")
                delay, offset = clock.update(t0, reply["t1"], reply["t2"], t3)
                if t3 + offset - new["bridge_received_ns"] > MAX_AGE:
                    new, info = None, dict(state="waiting")
                else:
                    info.update(rtt_ms=round(delay/1e6, 2), offset_ms=round(offset/1e6, 2),
                                sim_seq=new["seq"], rtf=new["real_time_factor"],
                                applied=new.get("sync_mode", "waiting"))
                    if note and state in ("ready", "fallen"):
                        info["state"] = note
            self._capture(epoch, t3, info["state"], action, new, offset, delay)
            with self.lock:
                if self.enabled:
                    self.info = info
                    self.latest = new
                if generation == self.generation and (
                        new is None or note or state == "stale" or
                        (state == "fallen" and action == "follow") or
                        action in ("align", "reset") or
                        (packet and new and new["revision"] != packet["revision"])):
                    self.mode = "standby"
                    if note or state in ("stale", "fallen"):
                        self.reason = note or state
            packet = new
            self.stop.wait(max(.002, .05 - (time.monotonic_ns()-t0)/1e9))


def start(session, lock, stop, config):
    def read():
        with lock:
            now = session.clock()
            fresh = (session.usb_open and session._drive_fresh(now)
                     and now - session.sample_at < .4)
            return session.epoch, session.sample if fresh else None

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
