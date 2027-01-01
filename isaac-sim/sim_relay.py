"""Single-peer Sim-only Socket.IO channel. No hardware commands or USB imports."""
import math
import threading

from hub_link import MODEL
from ver002_sync import LEVEL, MAX_AGE, MEASURED, NS, PRESETS, fallen, command_issue, expiry_detail, sync_now_ns


class Relay:
    def __init__(self, peer, send):
        self.peer, self.send = peer, send
        self.lock = threading.RLock()
        self.owner = self.latest = None
        self.last_sent = -1

    def update(self, packet):
        with self.lock:
            self.latest = packet

    def connect(self, sid, peer, origin, auth):
        with self.lock:
            if (peer != self.peer or origin or self.owner is not None or
                    not isinstance(auth, dict) or auth.get("model") != MODEL):
                return False
            self.owner = sid
            self.last_sent = sync_now_ns()
            return True

    def disconnect(self, sid):
        with self.lock:
            if sid == self.owner:
                self.owner = None

    def exchange(self, sid, command):
        now = sync_now_ns()
        with self.lock:
            packet = self.latest
            if sid != self.owner:
                return {"status": "rejected"}
            if not packet or not 0 <= now - packet["bridge_received_ns"] <= MAX_AGE:
                return {"status": "waiting"}
            state = "fallen" if fallen(packet) else "ready"
            issue = None
            if command is not None:
                issue = command_issue(command, packet["revision"], now)
                if issue or command["sent_ns"] <= self.last_sent:
                    state, issue = "stale", issue or "duplicate"
                elif state != "fallen" or command["action"] != "follow":
                    self.last_sent = command["sent_ns"]
                    if self.send(command) is False:
                        state, issue = "waiting", "tcp"
                    else:
                        state = "sent"
            detail = expiry_detail(command, now, "bridge") if issue == "expired" else {}
            return dict(status=state, issue=issue, packet=packet, t1=now, t2=sync_now_ns(), **detail)


def register(socketio, relay):
    from flask import request

    @socketio.on("connect", namespace=NS)
    def connect(auth=None):
        return relay.connect(request.sid, request.remote_addr, request.headers.get("Origin"), auth)

    @socketio.on("disconnect", namespace=NS)
    def disconnect(*_):
        relay.disconnect(request.sid)

    @socketio.on("exchange", namespace=NS)
    def exchange(command=None):
        return relay.exchange(request.sid, command)


class Follower:
    """Applied on the physics thread. Never queue old poses during a pause."""
    def __init__(self):
        self.last = -1
        self.mode = "waiting"
        self.start = self.end = None
        self.pin = self.ack = None

    def apply(self, msg, revision, now, hold, mapping, geometry, robot):
        from workbench import reset_robot
        self.ack = dict(command_id=msg.get("command_id"), action=msg.get("action"),
                        status="rejected")
        if not self.accept(msg, revision, now, hold, mapping):
            self.ack["issue"] = command_issue(msg, revision, now) or "duplicate"
            if self.ack["issue"] == "expired":
                self.ack.update(expiry_detail(msg, now, "isaac"))
            return hold
        placement = None
        if self.mode != "follow":
            pose = PRESETS.get(self.mode, msg["deg"])
            q = msg.get("orientation_wxyz", LEVEL) if self.mode in MEASURED else LEVEL
            try:
                placement = (pose, False, geometry.height(pose, q), q)
                hold = reset_robot(robot, mapping, *placement)
            except (ValueError, RuntimeError) as exc:
                print(f"Sim placement failed: {exc}")
                self.mode = "waiting"
                self.ack["issue"] = "placement"
                return hold
        self.pin = placement if self.mode in MEASURED else None
        self.ack["status"] = "applied"
        return hold

    def suspend(self):
        # Interrupt tracking without releasing an explicitly held pose.
        self.mode = "waiting"
        self.ack = None

    def accept(self, msg, revision, now, hold, mapping):
        if command_issue(msg, revision, now) or msg["sent_ns"] <= self.last:
            return False
        self.last = msg["sent_ns"]
        self.mode = msg["action"]
        self.start, self.end = list(hold), list(hold)
        for i, dof in mapping.items():
            self.end[dof] = math.radians(msg["deg"][i])
        self.began = now
        return True

    def target(self, hold, now):
        if now - self.last > MAX_AGE:
            self.mode = "waiting"
        if self.mode != "follow":
            return hold
        # Interpolate the latest readback over about one USB sweep.
        alpha = min(1., max(0., (now - self.began) / 120_000_000))
        return [a + (b-a)*alpha for a, b in zip(self.start, self.end)]
