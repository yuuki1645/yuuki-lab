"""Run without a robot or Kit. Exercise the real Socket.IO polling transport."""
import json
import math
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock
from tempfile import TemporaryDirectory

from flask import Flask
from flask_socketio import SocketIO
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("isaac-sim", "robot_description", "link/py", "link/host")]
from test_compare import simulated
from isaac_hub_bridge import Bridge
from ver002_sync import MAX_AGE, MODEL, NAMES, NS, valid_command
from sim_relay import Follower, Relay, register
from sim_client import Mirror, Clock, pose, settings


def real():
    return dict(seq=11, drive=dict(mode="holding", fault="none", unconfirmed=0, mask=1023),
                nodes=[dict(id=node, ch=i, status="ok", error=0, torque=1,
                            goal_deg=4., delta_deg=2.) for i, node in enumerate(
                                [11,12,13,14,15,21,22,23,24,25])])


def command(now):
    return dict(op="sim_sync", revision=51, model=MODEL, names=NAMES, sent_ns=now,
                action="follow", deg=[4.]*10)


def awake():
    data = simulated()
    data["base"]["position_m"][2] = .76
    data["bridge_received_ns"] = time.monotonic_ns()
    return data


class SyncTest(unittest.TestCase):
    def test_config(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"sim_compare.yaml"
            p.write_text("enabled: false")
            self.assertIsNone(settings(p))
            p.write_text('enabled: true\nhost: "192.168.100.20"')
            self.assertEqual(settings(p), ("http://192.168.100.20:8795", True))
            p.write_text("enabled: true\nhost: 8.8.8.8")
            with self.assertRaises(ValueError):
                settings(p)

    def test_sync_clock(self):
        clock = Clock()
        self.assertEqual(clock.update(1000, 105, 125, 1030), (10, -900))
        self.assertEqual(clock.update(2000, 1110, 1120, 2050), (40, -900))
        with self.assertRaises(ValueError):
            clock.update(0, 0, 0, MAX_AGE)

    def test_readback_only(self):
        s = real()
        self.assertEqual(pose(s, "follow"), [4.]*10)
        self.assertEqual(pose(s, "align"), [2.]*10)
        s["drive"]["mode"] = "protective_hold"
        self.assertEqual(pose(s, "follow"), [4.]*10)
        s["nodes"][0]["goal_deg"] = None
        self.assertIsNone(pose(s, "follow"))
        s["nodes"][0]["torque"] = 0
        self.assertEqual(pose(s, "preview"), [2.]*10)
        s["nodes"][1]["status"] = "timeout"
        self.assertIsNone(pose(s, "preview"))

    def test_follow_mapping_and_expiry(self):
        f = Follower()
        mapping = dict(enumerate(reversed(range(10))))
        now = 10**9
        msg = command(now)
        msg["deg"][0] = 8.
        self.assertTrue(f.accept(msg, 51, now, [0.]*10, mapping))
        self.assertAlmostEqual(f.target([], now + 60_000_000)[9], math.radians(4.))
        self.assertEqual(f.target([0.]*10, now + MAX_AGE + 1), [0.]*10)
        self.assertEqual(f.mode, "waiting")
        self.assertFalse(f.accept(msg, 51, now, [0.]*10, mapping))
        for key, value in [("revision", 1), ("deg", [999.]*10), ("model", "old"),
                           ("action", "arm"), ("names", NAMES[::-1]), ("op", "targets"),
                           ("sent_ns", now - MAX_AGE - 1)]:
            self.assertFalse(valid_command(dict(msg, **{key:value}), 51, now))

    def test_peer_fall_replay_and_manual_isolation(self):
        send = Mock()
        r = Relay("127.0.0.1", send)
        auth = dict(model=MODEL)
        self.assertFalse(r.connect("a", "192.168.1.3", None, auth))
        self.assertFalse(r.connect("a", r.peer, "http://localhost:5173", auth))
        self.assertFalse(r.connect("a", r.peer, None, {}))
        self.assertTrue(r.connect("a", r.peer, None, auth))
        self.assertFalse(r.connect("b", r.peer, None, auth))
        b = Bridge()
        b.relay = r
        b.set_emitters(None, send)
        b.on_isaac_line(json.dumps(dict(op="joints", rad=[0.]*10, revision=51, model=MODEL,
                                        manual_deg=[0.]*10, comparison=awake())))
        b.on_hub_cmd(dict(op="home", model=MODEL))
        time.sleep(.001)
        msg = command(time.monotonic_ns())
        self.assertEqual(r.exchange("a", msg)["status"], "sent")
        self.assertEqual(r.exchange("a", msg)["status"], "stale")
        time.sleep(.001)
        r.disconnect("a")
        self.assertEqual(r.exchange("a", msg)["status"], "rejected")
        self.assertTrue(r.connect("b", r.peer, None, auth))
        self.assertEqual(r.exchange("b", msg)["status"], "stale")
        time.sleep(.001)
        data = awake()
        data["base"]["position_m"][2] = .14
        r.update(data)
        self.assertEqual(r.exchange("b", command(time.monotonic_ns()))["status"], "fallen")
        b.mark_isaac(False)
        self.assertEqual(r.exchange("b", None)["status"], "waiting")
        send.assert_called_once()

    def test_polling_loopback(self):
        app = Flask(__name__)
        sio = SocketIO(app, async_mode="threading", async_handlers=False)
        sent = []
        relay = Relay("127.0.0.1", sent.append)
        register(sio, relay)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stop = threading.Event()
        s = real()
        captured = []
        mirror = Mirror(f"http://127.0.0.1:{server.server_port}", True, lambda: (1,s), stop,
                        record=lambda *args: captured.append(args))
        worker = threading.Thread(target=mirror.run, daemon=True)

        def wait(condition):
            for _ in range(120):
                relay.update(awake())
                if condition():
                    return
                time.sleep(.02)
            self.fail(str(mirror.status()))

        try:
            worker.start()
            wait(lambda: mirror.status()["state"] == "ready")
            self.assertEqual(sent, [])
            epoch, event, sample, stamp = next(row for row in captured if row[2])
            self.assertEqual(epoch, 1)
            self.assertFalse(event["fallen"])
            self.assertEqual(sample["packet"]["revision"], 51)
            self.assertGreaterEqual(sample["rtt_ns"], 0)
            self.assertIsInstance(sample["offset_ns"], int)
            self.assertGreater(stamp, 0)
            self.assertFalse(mirror.select("arm"))
            for action in ("preview", "align", "follow", "reset"):
                before = len(sent)
                self.assertTrue(mirror.select(action))
                wait(lambda: len(sent) > before)
                self.assertEqual(sent[-1]["action"], action)
            self.assertEqual(sent[0]["deg"], [2.]*10)
            self.assertEqual(sent[2]["deg"], [4.]*10)
            self.assertEqual(sent[3]["deg"], [0.]*10)
            self.assertEqual(len(sent), 4)
        finally:
            stop.set()
            worker.join(3)
            server.shutdown()
            server.server_close()
