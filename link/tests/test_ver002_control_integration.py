"""Live localhost Socket.IO + pseudo-COM; no physical servo commands."""
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from test_ver002_usb import p, hello, ack, snapshot

try:
    import pty
    import socketio
    import serial  # noqa: F401
except ImportError:
    pty = None

ROOT = Path(__file__).resolve().parents[2]


class Emulator:
    def __init__(self, master):
        self.master = master
        self.done = threading.Event()
        self.packets = []
        self.errors = []
        self.drive = (0,0,0,0,0,255)
        self.raw = 2048
        self.ready = False
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        buf = bytearray()
        seq = 0
        last = 0
        try:
            while not self.done.is_set():
                if select.select([self.master], [], [], 0.025)[0]:
                    buf.extend(os.read(self.master, 512))
                    while len(buf) >= 5:
                        if buf[:2] != p.MAGIC:
                            del buf[0]
                            continue
                        length = int.from_bytes(buf[3:5], "little")+7
                        if len(buf) < length:
                            break
                        packet = bytes(buf[:length])
                        del buf[:length]
                        typ = packet[2]
                        payload = packet[5:-2]
                        if typ == p.CONTROL:
                            version, req, boot, session, op, mask, target = p.CONTROL_STRUCT.unpack(payload)
                            name = next(key for key,value in p.OPS.items() if value == op)
                            assert packet == p.control_frame(req,boot,session,name,mask,target)
                            assert version == p.VERSION and boot == 42 and session == 123
                            self.packets.append(name)
                            if name == "arm":
                                self.drive = (req,1,mask,0,0,255)
                            elif name in ("zero","plus","minus","target"):
                                self.drive = (req,1,self.drive[2],0,0,255)
                                self.raw = target if name == "target" else 2048 if name == "zero" else self.raw + (22 if name=="plus" else -22)
                            elif name == "stop":
                                self.drive = (req,0,0,0,0,255)
                        else:
                            _, req = p.REQUEST_STRUCT.unpack(payload)
                            assert packet == p.request_frame(typ,req)
                            os.write(self.master, hello(req) if typ == p.HELLO_REQUEST else ack(req))
                            self.ready = True
                if self.ready and time.monotonic()-last >= 0.075:
                    seq += 1
                    os.write(self.master, snapshot(seq, connected=5, raw=self.raw,
                        torque=int(self.drive[1] in (1,2)), drive=self.drive))
                    last = time.monotonic()
        except (AssertionError, OSError, ValueError) as exc:
            if not self.done.is_set():
                self.errors.append(exc)


@unittest.skipUnless(pty, "requires POSIX PTY and bridge dependencies")
class ControlIntegration(unittest.TestCase):
    def test_origin_owner_control_and_disconnect(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1",0))
            port=s.getsockname()[1]
        master,slave=pty.openpty()
        em=Emulator(master)
        clients=[]
        states=[]
        origin={"Origin":"http://localhost:5173"}
        with tempfile.TemporaryFile() as log, tempfile.TemporaryDirectory() as recordings:
            proc=subprocess.Popen([sys.executable,str(ROOT/"link/host/ver002_bridge.py"),
                    "--port",os.ttyname(slave),"--bind","127.0.0.1","--listen-port",str(port),
                    "--recordings",recordings],env={**os.environ,"VER002_ENABLE_RIGHT_TEST":"1",
                         "VER002_LAN_CONTROL_ORIGIN":"http://192.168.0.2:5173",
                         "PYTHONIOENCODING":"cp932"},stdout=log,stderr=log)
            em.thread.start()
            def connect(headers):
                c=socketio.Client(reconnection=False)
                clients.append(c)
                for _ in range(60):
                    try:
                        c.connect(f"http://127.0.0.1:{port}",headers=headers,transports=["polling"],wait_timeout=1)
                        return c
                    except socketio.exceptions.ConnectionError:
                        if proc.poll() is not None:
                            log.seek(0); self.fail(log.read().decode("cp932", errors="replace"))
                        time.sleep(.1)
                self.fail("bridge not reachable")
            def wait(predicate):
                end=time.monotonic()+5
                while time.monotonic()<end:
                    if predicate(): return
                    if em.errors: self.fail(str(em.errors))
                    time.sleep(.025)
                self.fail(f"timed out; packets={em.packets}, state={states[-1] if states else None}")
            try:
                a=connect(origin)
                a.on("ver002/state",lambda state: states.append(state))
                b=connect(origin)
                remote=connect({"Origin":"http://example.invalid"})
                wait(lambda: states and states[-1]["streaming"])
                arm={"op":"arm","mask":1,"confirmed":True}
                self.assertFalse(remote.call("ver002/control",arm,timeout=2)["ok"])
                self.assertTrue(a.call("ver002/control",arm,timeout=2)["ok"])
                self.assertFalse(b.call("ver002/control",arm,timeout=2)["ok"])
                self.assertFalse(b.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                wait(lambda:"arm" in em.packets)
                self.assertTrue(a.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                wait(lambda:states[-1]["drive"]["mode"]=="holding" and not states[-1]["control_pending"])
                self.assertTrue(a.call("ver002/control",{"op":"plus"},timeout=2)["ok"])
                wait(lambda:"plus" in em.packets)
                self.assertTrue(a.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                self.assertTrue(a.call("ver002/control",{"op":"target","ch":0,"deg":8},timeout=2)["ok"])
                wait(lambda:"target" in em.packets and em.raw==2139)
                wait(lambda: states[-1]["drive"]["targets"][0]==2139)
                self.assertTrue(a.call("ver002/control",{"op":"target","ch":0,"deg":-3},timeout=2)["ok"])
                wait(lambda:em.raw==2014)
                a.disconnect()
                wait(lambda:"stop" in em.packets and em.drive[1]==0)
                self.assertFalse(em.errors)
                self.assertEqual(em.packets.count("arm"),1)
            finally:
                em.done.set()
                for c in clients:
                    if c.connected: c.disconnect()
                proc.terminate(); proc.wait(timeout=5)
                em.thread.join(timeout=1)
                os.close(master); os.close(slave)
            log.seek(0)
            self.assertRegex(log.read(), rb"LAN control http://192\.168\.0\.2:5173 - Access code: [0-9a-f]{8}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
