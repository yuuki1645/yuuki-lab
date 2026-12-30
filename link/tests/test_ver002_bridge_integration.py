"""Linux/macOS integration smoke: pseudo-COM -> real bridge -> Socket.IO.

Run after installing link/host/requirements.txt and requests. No hardware.
"""
from pathlib import Path
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from test_ver002_v20 import v, sample, hello20
from test_ver002_usb import p, ack, hello, snapshot, encode_frame

try:
    import pty
    import serial
    import socketio
    import requests
except ImportError:
    pty = None

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(pty, "requires POSIX pseudo-terminal and bridge dependencies")
class BridgeIntegration(unittest.TestCase):
    def test_real_serial_socketio_and_heartbeat_recovery(self):
        self.exercise(False)

    def test_v20_monitor_recovery(self):
        self.exercise(True)

    def exercise(self, use_v20):
        wire = v if use_v20 else p
        # Allocate an ephemeral local HTTP port. Test is isolated from :8794.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        master, slave = pty.openpty()
        control = {"respond": True, "stop": False, "seq": 0}
        usb_requests = []
        errors = []

        def emulate():
            buffer = bytearray()
            pending = False
            while not control["stop"]:
                try:
                    if select.select([master], [], [], 0.05)[0]:
                        buffer.extend(os.read(master, 256))
                        while len(buffer) >= 12:
                            if buffer[:2] != p.MAGIC:
                                del buffer[0]
                                continue
                            packet = bytes(buffer[:12])
                            del buffer[:12]
                            cmd = packet[2]
                            req = p.REQUEST_STRUCT.unpack(packet[5:-2])[1]
                            if packet != wire.request_frame(cmd, req):
                                raise AssertionError("Unexpected host USB write")
                            usb_requests.append(cmd)
                            if control["respond"]:
                                reply = hello(req) if cmd == p.HELLO_REQUEST else ack(req)
                                if use_v20:
                                    reply = (hello20(req) if cmd == p.HELLO_REQUEST else
                                             encode_frame(p.ACK, p.ACK_STRUCT.pack(20,cmd,0,42,req)))
                                os.write(master, reply[:4])
                                time.sleep(0.01)
                                os.write(master, reply[4:])
                                pending = True
                    if pending and control["respond"]:
                        control["seq"] += 1
                        os.write(master, sample(control["seq"],verified=0) if use_v20 else snapshot(control["seq"], connected=12))
                        pending = False
                except (OSError, ValueError, AssertionError) as exc:
                    if not control["stop"]:
                        errors.append(exc)
                    break

        emulator = threading.Thread(target=emulate, daemon=True)
        with tempfile.TemporaryFile() as log, tempfile.TemporaryDirectory() as recordings:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / "link/host/ver002_bridge.py"),
                 "--port", os.ttyname(slave), "--bind", "127.0.0.1", "--listen-port", str(port), "--recordings", recordings],
                env={**os.environ, "VER002_USB_VERSION": str(wire.VERSION),
                     "VER002_ENABLE_RIGHT_TEST": "1" if use_v20 else "0",
                     "VER002_ENABLE_JOINT_CONTROL": "0"},
                stdout=log, stderr=log)
            client = socketio.Client(reconnection=False)
            states = []

            @client.on("ver002/state")
            def on_state(state):
                states.append(state)

            def wait_for(predicate, timeout=9):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if states and predicate(states[-1]):
                        return states[-1]
                    if process.poll() is not None:
                        log.seek(0)
                        self.fail(log.read().decode(errors="replace"))
                    time.sleep(0.05)
                self.fail(f"Timed out: {states[-1] if states else 'no Socket.IO states'}, emulator: {errors}")

            try:
                emulator.start()
                for _ in range(60):
                    try:
                        client.connect(f"http://127.0.0.1:{port}", transports=["polling"], wait_timeout=1)
                        break
                    except socketio.exceptions.ConnectionError:
                        if process.poll() is not None:
                            log.seek(0)
                            self.fail(log.read().decode(errors="replace"))
                        time.sleep(0.1)
                self.assertTrue(client.connected)
                before = wait_for(lambda s: s["streaming"])
                self.assertEqual(before["protocol"],wire.VERSION)
                self.assertFalse(before["control_enabled"])
                self.assertEqual(before["nodes"][0]["raw"], 2048 if use_v20 else 2111)
                self.assertEqual(before["found"], 12)
                self.assertEqual(before["frame"]["volt"], [12.0]*10)
                self.assertEqual(before["frame"]["amp"], [0.65]*10)
                self.assertEqual(before["frame"]["foot"]["corners"]["bottom_left"]["force_kg"], 2.0)
                self.assertEqual(before["frame"]["foot_left"]["corners"]["bottom_right"]["force_kg"], 0.07)
                base = f"http://127.0.0.1:{port}/api/m5"
                record = requests.post(base + "/record/start", json={"name":"test"}).json()
                self.assertTrue(record["ok"], record)
                wait_for(lambda s: s["seq"] > before["seq"] + 1)
                stopped = requests.post(base + "/record/stop").json()
                self.assertGreaterEqual(stopped["sample_count"], 1)
                detail = requests.get(base + "/recordings/" + record["id"] + "/frames").json()
                self.assertEqual(detail["frames"][0]["volt"], [12.0]*10)
                self.assertEqual(len(detail["frames"][0]["rs485_nodes"]), 12)
                self.assertEqual(detail["frames"][0]["rs485_protocol"], wire.VERSION)
                self.assertEqual(len(detail["frames"][0]["rs485_drive"]["targets"]), 10 if use_v20 else 5)
                if use_v20:
                    self.assertTrue(any(f.get("rs485_timing") and f["rs485_timing"]["seq"]==f["seq"]
                                        for f in detail["frames"]))
                self.assertEqual(detail["frames"][0]["foot"]["force_kg"], 2.27)
                self.assertEqual(detail["frames"][0]["foot_left"]["force_kg"], 0.306)
                self.assertEqual(len({f["seq"] for f in detail["frames"]}), detail["total"])
                # Legacy UI commands must never pass to the serial link.
                client.emit("m5/cmd", {"op": "joint", "ch": 0, "deg": 90})
                control["respond"] = False
                expired = wait_for(lambda s: not s["linked"])
                self.assertIsNone(expired["nodes"][0]["raw"])
                control["respond"] = True
                after = wait_for(lambda s: s["streaming"] and s["session"] != before["session"])
                self.assertEqual(after["nodes"][0]["raw"], 2048 if use_v20 else 2111)
                self.assertIn(p.HELLO_REQUEST, usb_requests)
                self.assertIn(p.PING, usb_requests)
                self.assertFalse(errors)
                self.assertTrue(all(c in (p.HELLO_REQUEST, p.PING) for c in usb_requests))
                # Physical serial removal (no further valid frame).
                control["stop"] = True
                emulator.join(timeout=1)
                os.close(master)
                master = -1
                wait_for(lambda s: not s["usb_open"])
            finally:
                control["stop"] = True
                if client.connected:
                    client.disconnect()
                process.terminate()
                process.wait(timeout=5)
                emulator.join(timeout=1)
                if master >= 0:
                    os.close(master)
                os.close(slave)


if __name__ == "__main__":
    unittest.main(verbosity=2)
