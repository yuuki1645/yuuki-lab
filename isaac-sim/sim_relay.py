"""Single-peer Sim-only Socket.IO channel. No hardware commands or USB imports."""
import math
import threading
import time

from hub_link import MODEL
from ver002_sync import MAX_AGE, NS, fallen, valid_command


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
            self.last_sent = time.monotonic_ns()
            return True

    def disconnect(self, sid):
        with self.lock:
            if sid == self.owner:
                self.owner = None

    def exchange(self, sid, command):
        now = time.monotonic_ns()
        with self.lock:
            packet = self.latest
            if sid != self.owner:
                return {"status": "rejected"}
            if not packet or not 0 <= now - packet["bridge_received_ns"] <= MAX_AGE:
                return {"status": "waiting"}
            state = "fallen" if fallen(packet) else "ready"
            if command is not None:
                if (not valid_command(command, packet["revision"], now)
                        or command["sent_ns"] <= self.last_sent):
                    state = "stale"
                elif state != "fallen" or command["action"] in ("align", "reset", "preview"):
                    self.last_sent = command["sent_ns"]
                    self.send(command)
                    state = "sent"
            return dict(status=state, packet=packet, t1=now, t2=time.monotonic_ns())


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

    def accept(self, msg, revision, now, hold, mapping):
        if not valid_command(msg, revision, now) or msg["sent_ns"] <= self.last:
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
