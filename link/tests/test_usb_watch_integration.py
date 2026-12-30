"""Real supervised bridge and simulated USB re-enumeration. No visible browser."""
import json
import os
from pathlib import Path
import socket
import subprocess
import site
import sys
import tempfile
import time
import unittest

from test_ver002_control_integration import Emulator, ROOT, pty, v
import usb_watch as w
from ver002_archive import verify, read_json


@unittest.skipUnless(pty, "requires POSIX pseudo-COM")
class WatchIntegration(unittest.TestCase):
    def test_change_port_and_release(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            http = s.getsockname()[1]
        # Substitute only OS port discovery. Exercise real v20 handshake and stdin release.
        run = """import ver002_device, ver002_bridge
from pathlib import Path
ver002_device.find_port = lambda key: Path('current').read_text() or None
ver002_bridge.main()
"""
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "current"
            device.write_text("")
            proc = subprocess.Popen([sys.executable, "-u", "-c", run, "--watch-id", "fixture",
                                     "--port", "COM10", "--listen-port", str(http),
                                     "--bind", "127.0.0.1", "--recordings", tmp],
                                    env={**os.environ, "PYTHONUSERBASE": site.getuserbase(), "HOME":tmp,"USERPROFILE":tmp, "PYTHONPATH": str(ROOT / "link/host")},
                                    cwd=tmp, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.STDOUT)
            try:
                for attempt in range(2):
                    if not attempt:
                        master, slave = pty.openpty()
                        second = pty.openpty()
                        self.assertNotEqual(os.ttyname(slave), os.ttyname(second[1]))
                    else:
                        master, slave = second
                    em = Emulator(master, v)
                    em.thread.start()
                    try:
                        device.write_text(os.ttyname(slave))
                        for _ in range(100):
                            raw = w.get(http, "/api/ver002/status")
                            state = json.loads(raw or b"{}")
                            if (state.get("streaming") and state["port"] == os.ttyname(slave)
                                    and em.ready):
                                break
                            self.assertIsNone(proc.poll())
                            time.sleep(.08)
                        else:
                            self.fail("No live data")
                        self.assertEqual(state["drive"]["mode"], "idle")
                        if attempt:
                            watcher = w.Watch({})
                            watcher.bridge = proc
                            self.assertTrue(watcher.pause())
                            self.assertEqual(proc.returncode, 0)
                        self.assertEqual(em.packets, [])
                        self.assertFalse(em.errors)
                    finally:
                        device.write_text("")
                        em.done.set()
                        em.thread.join(1)
                        os.close(master)
                        os.close(slave)
                    if not attempt:
                        for _ in range(50):
                            if not json.loads(w.get(http, "/api/ver002/status"))["usb_open"]:
                                break
                            time.sleep(.05)
                        else:
                            self.fail("USB disconnect not observed")
                folders = sorted(path.parent for path in Path(tmp).glob(
                    "YuukiLab_Data/experiments/*/*/*/*/manifest.json"))
                self.assertEqual(len(folders), 2)
                for folder, reason in zip(folders, ["USB_DISCONNECT","BRIDGE_EXIT"]):
                    verify(folder)
                    meta = read_json(folder / "meta.json")
                    self.assertEqual(meta["reason"], reason)
                    self.assertGreater(meta["counts"]["telemetry"], 0)
                    self.assertEqual(meta["counts"]["commands"], 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(5)
                proc.stdin.close()


if __name__ == "__main__":
    unittest.main()
