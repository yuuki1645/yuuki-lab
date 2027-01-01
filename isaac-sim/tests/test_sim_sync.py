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
from sim_client import Mirror, Clock, pose, review_pose, settings, placement, confirmation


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
    data["bridge_received_ns"] = time.perf_counter_ns()
    return data


class SyncTest(unittest.TestCase):
    def test_clock_mismatch_and_expiry_boundaries(self):
        from unittest.mock import patch
        from compare_sample import PhysicsClock
        from ver002_sync import sync_now_ns
        now = 10_000_000_000
        with patch("time.monotonic_ns", return_value=now - 1_236_606_400), \
                patch("time.perf_counter_ns", return_value=now):
            self.assertEqual(PhysicsClock().sample()[2], now)
            self.assertEqual(sync_now_ns(), now)
            self.assertTrue(valid_command(command(now - MAX_AGE), 51, now))
            self.assertTrue(valid_command(command(now), 51, now))
            for age in (-1_236_606_400, -1, MAX_AGE + 1):
                sent = now - age
                msg = dict(command(sent), action="crouch", command_id=str(sent))
                follower = Follower()
                robot = Mock()
                follower.apply(msg, 51, sync_now_ns(), [0.]*10, {}, None, robot)
                self.assertFalse(robot.mock_calls)
                result = dict(state="sent", action="crouch", command_id=str(sent), deadline=now+1)
                result = confirmation(result, dict(sync_ack=follower.ack), now)
                self.assertEqual((result["state"], result["issue"], result["stage"],
                                  result["age_ns"], result["limit_ns"]),
                                 ("rejected", "expired", "isaac", age, MAX_AGE))

    def test_local_check_with_physics_ack(self):
        from check_sim_sync import check
        from workbench import Geometry
        pending = []
        relay = Relay("127.0.0.1", pending.append)
        self.assertTrue(relay.connect("local", relay.peer, None, dict(model=MODEL)))
        follower, geo, robot = Follower(), Geometry(), Mock()
        applied = []

        def exchange(event, msg, **kwargs):
            if pending:
                cmd = pending.pop()
                follower.apply(cmd, 51, time.perf_counter_ns(), [0.]*10,
                               dict(enumerate(range(10))), geo, robot)
                applied.append(cmd["action"])
            relay.update(dict(awake(), sync_ack=follower.ack))
            return relay.exchange("local", msg)

        check(Mock(call=exchange))
        self.assertEqual(applied, ["reset", "crouch"])
        self.assertEqual(pending, [])
        self.assertEqual(robot.set_world_poses.call_count, 2)

    def test_expired_event_reaches_hub_and_recorder(self):
        for stage in ("bridge", "isaac"):
            events = []
            stop = threading.Event()
            mirror = Mirror("local", True, lambda: (1, None), stop)
            client = Mock(connected=True)
            ack = None
            detail = dict(issue="expired", stage=stage, limit_ns=MAX_AGE, age_ns=-1236606400)

            def exchange(event, cmd, **kwargs):
                nonlocal ack
                now = time.perf_counter_ns()
                reply = dict(status="ready", packet=dict(awake(), sync_ack=ack), t1=now, t2=now)
                if cmd:
                    if stage == "bridge":
                        stop.set()
                        reply.update(status="stale", **detail)
                    else:
                        reply.update(status="sent")
                        ack = dict(command_id=cmd["command_id"], action="crouch",
                                   status="rejected", **detail)
                elif ack:
                    stop.set()
                return reply

            client.call.side_effect = exchange
            def capture(epoch, event, sample, stamp):
                events.append(event)
                if len(events) == 1:
                    self.assertTrue(mirror.select("crouch"))
                if len(events) >= 4:
                    stop.set()
            mirror.record = capture
            mirror.exchange(client)
            for key, value in detail.items():
                self.assertEqual(mirror.status()["result"][key], value)
                self.assertEqual(events[-1][key], value)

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

    def test_waist_without_calibration_and_loss(self):
        s = real()
        self.assertEqual(placement(s, "align")[2]["waist"], "level")
        q = [math.cos(.3), 0, math.sin(.3), 0]
        s["waist"] = dict(valid=True, orientation_wxyz=q, seq=15)
        for action in ("preview", "align"):
            values, extra, detail = placement(s, action)
            self.assertEqual(values, [2.]*10)
            self.assertEqual(extra["orientation_wxyz"], q)
            self.assertEqual(detail["waist"], "raw")
        s["waist"]["calibration"] = dict(gyro=True, level=True, forward=True)
        self.assertEqual(placement(s, "preview")[2]["waist"], "calibrated")
        for invalid in ([0]*4, [math.nan]*4, [True, 0, 0, 0], [1, 2], None):
            s["waist"]["orientation_wxyz"] = invalid
            self.assertIsNone(placement(s, "align")[0])
            self.assertFalse(valid_command(dict(command(10), action="preview",
                                               orientation_wxyz=invalid), 51, 10))
        s["waist"] = dict(valid=False, issue="stale")
        self.assertEqual(placement(s, "preview")[2]["issue"], "imu")
        self.assertEqual(placement(s, "follow")[:2], ([4.]*10, {}))
        self.assertEqual(pose(None, "crouch"), [0., -12., 24., -12., 0.]*2)

    def test_held_pose_and_release(self):
        from workbench import Geometry
        from ver002_sync import fallen
        import numpy as np
        geo, robot, follower = Geometry(), Mock(), Follower()
        mapping = dict(enumerate(range(10)))
        q = [math.cos(.3), 0, math.sin(.3), 0]
        for release in ("follow", "reset", "crouch"):
            now = time.perf_counter_ns()
            msg = dict(command(now), action="align", orientation_wxyz=q, command_id=str(now))
            hold = follower.apply(msg, 51, now, [0.]*10, mapping, geo, robot)
            self.assertEqual(follower.ack["status"], "applied")
            world = robot.set_world_poses.call_args.kwargs
            self.assertEqual(world["orientations"], [q])
            frames, _ = geo.frames(np.array(hold), world["positions"][0], q)
            lowest = min((geo.vertices[k] @ m[2,:3] + m[2,3]).min() for k,m in frames.items())
            self.assertAlmostEqual(lowest, .002, places=6)
            follower.target(hold, now + MAX_AGE + 1)
            follower.suspend()
            follower.apply(msg, 52, now, hold, mapping, geo, robot)
            self.assertEqual(follower.ack["issue"], "session")
            self.assertIsNotNone(follower.pin)
            self.assertFalse(fallen(dict(awake(), pose_held=True,
                                         base=dict(position_m=[0,0,.2], orientation_wxyz=q))))
            follower.apply(dict(command(now+1), action=release, revision=52), 52, now+1, hold, mapping, geo, robot)
            self.assertIsNone(follower.pin)
            if release != "follow":
                self.assertEqual(robot.set_world_poses.call_args.kwargs["orientations"], [[1,0,0,0]])

    def test_confirmation_requires_matching_ack(self):
        result = dict(action="align", command_id="100", state="sent", deadline=500, sent_ns=100)
        ack = dict(action="align", command_id="99", status="applied")
        packet = dict(sync_ack=ack, applied_ns=100)
        self.assertIs(confirmation(result, packet, 200), result)
        self.assertEqual(confirmation(result, packet, 500)["state"], "timeout")
        ack["command_id"] = "100"
        self.assertEqual(confirmation(result, packet, 300)["state"], "applied")
        ack.update(status="rejected", issue="expired")
        self.assertEqual(confirmation(result, packet, 300)["issue"], "expired")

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

    def test_measured_limits_leave_raw_and_goals_unchanged(self):
        s = real()
        s["nodes"][2].update(delta_deg=-.615, goal_deg=-.615)
        s["nodes"][7]["delta_deg"] = -2.
        for action in ("preview", "align"):
            values, detail = review_pose(s, action)
            self.assertEqual(values[2::5], [0., 0.])
            self.assertEqual([c["axis"] for c in detail["corrections"]], [13, 23])
            self.assertEqual(s["nodes"][2]["delta_deg"], -.615)
        self.assertIsNone(pose(s, "follow"))
        for raw in (-2.001, -11.34, -45, -46):
            s["nodes"][2]["delta_deg"] = raw
            self.assertEqual(pose(s, "preview")[2], 0.)
        for raw, issue in [(-46.1, "feedback"),
                           (114, "feedback"), (None, "missing"), (math.nan, "missing")]:
            s["nodes"][2]["delta_deg"] = raw
            values, detail = review_pose(s, "preview")
            self.assertIsNone(values)
            self.assertEqual((detail["axis"], detail["issue"]), (13, issue))

    def test_sync_gaps_and_boundaries(self):
        from socketio.exceptions import TimeoutError as ReplyTimeout
        sample = real()
        epoch = 1
        current = sample
        sent, events = [], []
        stop = Mock()
        stop.is_set.return_value = False
        mirror = Mirror("", True, lambda: (epoch, current), stop,
                        record=lambda *args: events.append(args[1]))
        client = Mock(connected=True)
        revision = 51
        state = "ready"
        applied = -1

        def exchange(_, cmd, **kwargs):
            if cmd:
                sent.append(cmd)
            if state == "timeout":
                raise ReplyTimeout()
            if state == "waiting":
                return dict(status="waiting")
            packet = dict(awake(), revision=revision, applied_ns=applied)
            if state == "fallen":
                packet["base"]["position_m"][2] = .2
            now = time.perf_counter_ns()
            return dict(status="sent" if cmd and state == "ready" else state,
                        packet=packet, t1=now, t2=now)

        def steps():
            nonlocal epoch, current, state, revision, applied
            self.assertTrue(mirror.select("follow"))
            yield
            self.assertEqual(len(sent), 1)
            # With 300 ms USB sweeps and one missed frame, the last 200 ms
            # of a 600 ms gap fail the 400 ms freshness check.
            current = None
            for _ in range(4):
                yield
                self.assertEqual(mirror.status()["mode"], "follow")
                self.assertEqual(mirror.status()["issue"], "usb")
            current = sample
            yield
            self.assertEqual(len(sent), 1)
            current["seq"] += 2
            yield
            self.assertEqual(len(sent), 2)
            for state in ("waiting", "timeout", "ready"):
                yield
                self.assertEqual(mirror.status()["mode"], "follow")
            state = "stale"
            current["seq"] += 1
            yield
            self.assertEqual(mirror.status()["mode"], "follow")
            state = "ready"
            yield
            self.assertEqual(len(sent), 3)
            current["seq"] += 1
            yield
            self.assertEqual(len(sent), 4)
            self.assertTrue(mirror.select("preview"))
            current["nodes"][2]["delta_deg"] = -47.
            yield
            self.assertEqual(mirror.status()["axis"], 13)
            self.assertEqual(mirror.status()["mode"], "preview")
            current["nodes"][2]["delta_deg"] = -.615
            current["seq"] += 1
            yield
            self.assertEqual(events[-1]["corrections"][0]["measured"], -.615)
            self.assertEqual(sent[-1]["deg"][2], 0.)
            self.assertTrue(mirror.select("standby"))
            current["seq"] += 1
            yield
            self.assertEqual(len(sent), 5)
            self.assertTrue(mirror.select("align"))
            yield
            self.assertEqual(mirror.status()["result"]["state"], "sent")
            applied = sent[-1]["sent_ns"]
            revision += 1
            yield
            self.assertEqual(mirror.status()["result"]["state"], "applied")
            self.assertEqual(len(sent), 6)
            self.assertTrue(mirror.select("follow"))
            state = "waiting"
            yield
            revision += 1
            state = "ready"
            yield
            self.assertEqual(mirror.status()["reason"], "session")
            self.assertEqual(mirror.status()["mode"], "standby")
            self.assertTrue(mirror.select("preview"))
            epoch += 1
            yield
            self.assertEqual(mirror.status()["mode"], "standby")
            self.assertTrue(mirror.select("follow"))
            state = "fallen"
            yield
            self.assertEqual(mirror.status()["reason"], "fallen")
            self.assertEqual(mirror.status()["mode"], "standby")
            client.connected = False
            yield

        client.call.side_effect = exchange
        script = steps()
        stop.wait.side_effect = lambda _: next(script)
        mirror.exchange(client)
        self.assertFalse(client.connected)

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
        msg = command(time.perf_counter_ns())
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
        self.assertEqual(r.exchange("b", command(time.perf_counter_ns()))["status"], "fallen")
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
