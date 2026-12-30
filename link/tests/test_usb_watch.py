"""Watcher tests without Windows, hardware, or a visible desktop."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import usb_watch as w
import ver002_bridge as bridge
from ver002_device import enroll, find_port


def port(device="COM10", sn="board", vid=0x303a):
    return SimpleNamespace(vid=vid, pid=0x1001, serial_number=sn, device=device)


def child():
    process = Mock()
    process.poll.return_value = None
    return process


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.watch = w.Watch(dict(key="test", node="node", python="python"))

    def test_identity_not_com_number(self):
        key = enroll([port(), port("COM5", "printer", 1)], "")
        self.assertEqual(find_port(key, [port(sn="other"), port("COM26")]), "COM26")
        self.assertIsNone(find_port(key, [port(sn="other")]))
        self.assertIsNone(find_port(key, [port(), port("COM20")]))
        self.assertEqual(enroll([port(), port("COM9", "foot")], "com10"), key)
        for devices in ([], [port(sn=None)], [port(), port("COM11", "foot")]):
            with self.assertRaises(ValueError):
                enroll(devices, "")

    def test_requires_verified_status(self):
        status = dict(protocol=20, linked=True, streaming=True, port="COM10", bus_state="ready")
        for changes in ({}, {"protocol":19}, {"linked":False}, {"streaming":False},
                        {"port":"COM11"}, {"bus_state":"error"}):
            with patch.object(w, "get", return_value=json.dumps({**status, **changes})):
                self.assertEqual(w.verified("COM10"), not changes)

    @patch.object(w, "find_port", return_value="COM10")
    @patch.object(w, "busy", return_value=False)
    @patch.object(w, "launch")
    @patch.object(w, "verified")
    @patch.object(w, "hub_ready")
    @patch.object(w, "browser")
    def test_launch_once_then_reconnect(self, browser, ready, verified, launch, busy, find):
        launch.side_effect = [child(), child()]
        self.watch.tick()
        self.watch.retry_at = 0
        verified.return_value = False
        self.watch.tick()
        self.assertEqual(launch.call_count, 1)
        browser.assert_not_called()
        verified.return_value = True
        ready.return_value = False
        self.watch.tick()
        self.assertIn("--strictPort", launch.call_args.args[0])
        self.watch.retry_at = 0
        ready.return_value = True
        self.watch.tick()
        find.return_value = None
        self.watch.tick()
        find.return_value = "COM22"
        self.watch.tick()
        verified.assert_called_with("COM22")
        browser.assert_called_once()
        self.assertEqual(launch.call_count, 2)

    def test_manual_processes_are_not_owned(self):
        with patch.object(w, "find_port", return_value="COM10"), patch.object(w, "busy", return_value=True), \
                patch.object(w, "launch") as launch:
            self.watch.tick()
            self.assertTrue(self.watch.close())
            launch.assert_not_called()

    def test_pause_during_archive(self):
        proc = self.watch.bridge = child()
        proc.com_released = False
        def slow_copy(timeout):
            proc.com_released = True
            raise subprocess.TimeoutExpired("release", timeout)
        proc.wait.side_effect = slow_copy
        self.assertTrue(self.watch.pause())
        self.assertTrue(self.watch.paused)
        self.assertTrue(self.watch.close())
        proc.terminate.assert_not_called()

    def test_pause_waits_for_bridge(self):
        proc = self.watch.bridge = child()
        proc.wait.side_effect = subprocess.TimeoutExpired("release", 3)
        self.assertFalse(self.watch.pause())
        self.assertFalse(self.watch.paused)
        proc.terminate.assert_not_called()
        proc.wait.side_effect = None
        self.assertTrue(self.watch.pause())
        proc.stdin.write.assert_called_with(b"release\n")
        self.assertTrue(self.watch.paused)
        self.watch.resume()
        self.assertFalse(self.watch.paused)

    def test_no_shutdown_under_torque_or_unconfirmed_stop(self):
        session = bridge.Session("COM10", control_enabled=True)
        for key in ("owner", "control_pending", "control_queue", "stop_id"):
            setattr(session, key, 1)
            self.assertFalse(bridge.release_for_upload(session))
            setattr(session, key, None)
        for state, pending, torque in [("holding",0,1), ("moving",0,1), ("fault",1,0),
                                       ("idle",1,0), ("idle",0,1), ("idle",0,0)]:
            session.sample = dict(drive=dict(mode=state, unconfirmed=pending), nodes=[dict(torque=torque)])
            released = bridge.release_for_upload(session)
            self.assertEqual(released, (state,pending,torque)==("idle",0,0))
            self.assertEqual(session.control_enabled, not released)


if __name__ == "__main__":
    unittest.main()
