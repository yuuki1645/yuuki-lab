"""Live localhost Socket.IO + pseudo-COM; no physical servo commands."""
import os
from pathlib import Path
import select
import socket
import subprocess
import site
import sys
import tempfile
import threading
import time
import unittest

from test_ver002_usb import p, hello, ack, snapshot, encode_frame
from test_ver002_v20 import v, hello20, sample

try:
    import pty
    import socketio
    import serial  # noqa: F401
except ImportError:
    pty = None

ROOT = Path(__file__).resolve().parents[2]


class Emulator:
    def __init__(self, master, wire=p):
        self.wire = wire
        self.targets = [2048]*10
        self.master = master
        self.done = threading.Event()
        self.packets = []
        self.errors = []
        self.drive = (0,0,0,0,0,255)
        self.raw = 2048
        self.ready = False
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        wire = self.wire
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
                        if wire is v and typ == v.TARGETS:
                            version, req, boot, session, op, mask, *values = v.TARGETS_STRUCT.unpack(payload)
                            update = {i:x for i,x in enumerate(values) if mask & (1<<i)}
                            assert packet == v.targets_frame(req,42,123,update)
                            assert not mask & ~self.drive[2]
                            for i,x in update.items():
                                self.targets[i] = x
                            self.drive = (req,1,self.drive[2],0,0,255)
                            self.packets.append("targets")
                        elif typ == wire.CONTROL:
                            version, req, boot, session, op, mask, target = wire.CONTROL_STRUCT.unpack(payload)
                            name = next(key for key,value in p.OPS.items() if value == op)
                            assert packet == wire.control_frame(req,boot,session,name,mask,target)
                            assert version == wire.VERSION and boot == 42 and session == 123
                            self.packets.append(name)
                            if name == "arm":
                                self.targets = [2048]*10
                                self.drive = (req,1,mask,0,0,255)
                            elif name in ("zero","plus","minus","target"):
                                self.drive = (req,1,self.drive[2],0,0,255)
                                self.raw = target if name == "target" else 2048 if name == "zero" else self.raw + (22 if name=="plus" else -22)
                                if name == "target": self.targets[mask.bit_length()-1] = target
                            elif name == "stop":
                                self.drive = (req,0,0,0,0,255)
                        else:
                            _, req = p.REQUEST_STRUCT.unpack(payload)
                            assert packet == wire.request_frame(typ,req)
                            if wire is v:
                                reply = hello20(req,True) if typ == p.HELLO_REQUEST else encode_frame(
                                    p.ACK,p.ACK_STRUCT.pack(20,typ,0,42,req))
                            else:
                                reply = hello(req) if typ == p.HELLO_REQUEST else ack(req)
                            os.write(self.master,reply)
                            self.ready = True
                if self.ready and time.monotonic()-last >= (0.035 if wire is v else 0.075):
                    seq += 1
                    if wire is v:
                        os.write(self.master,sample(seq,self.drive[0],self.drive[2],targets=self.targets))
                    else:
                        os.write(self.master, snapshot(seq, connected=5, raw=self.raw,
                            torque=int(self.drive[1] in (1,2)), drive=self.drive))
                    last = time.monotonic()
        except (AssertionError, OSError, ValueError) as exc:
            if not self.done.is_set():
                self.errors.append(exc)


@unittest.skipUnless(pty, "requires POSIX PTY and bridge dependencies")
class ControlIntegration(unittest.TestCase):
    def test_origin_owner_control_and_disconnect(self):
        self.exercise(1)

    def test_v20_both_legs_and_disconnect(self):
        self.exercise(513)

    def exercise(self, mask):
        with socket.socket() as s:
            s.bind(("127.0.0.1",0))
            port=s.getsockname()[1]
        master,slave=pty.openpty()
        em=Emulator(master,v)
        clients=[]
        states=[]
        origin={"Origin":"http://localhost:5173"}
        with tempfile.TemporaryFile() as log, tempfile.TemporaryDirectory() as recordings:
            proc=subprocess.Popen([sys.executable,str(ROOT/"link/host/ver002_bridge.py"),
                    "--port",os.ttyname(slave),"--bind","127.0.0.1","--listen-port",str(port),
                    "--recordings",recordings],env={**os.environ, "PYTHONUSERBASE": site.getuserbase(), "HOME":recordings,"USERPROFILE":recordings,"PYTHONIOENCODING":"cp932"},stdout=log,stderr=log)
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
                arm={"op":"arm","mask":mask}
                self.assertFalse(remote.call("ver002/control",arm,timeout=2)["ok"])
                self.assertTrue(a.call("ver002/control",arm,timeout=2)["ok"])
                self.assertFalse(b.call("ver002/control",arm,timeout=2)["ok"])
                self.assertFalse(b.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                wait(lambda:"arm" in em.packets)
                self.assertTrue(a.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                wait(lambda:states[-1]["drive"]["mode"]=="holding" and not states[-1]["control_pending"])
                if mask == 513:
                    self.assertFalse(a.call("ver002/control",{"op":"plus"},timeout=2)["ok"])
                    batch={"op":"targets","joints":[{"ch":0,"deg":8},{"ch":9,"deg":-3}]}
                    self.assertTrue(a.call("ver002/control",batch,timeout=2)["ok"])
                    wait(lambda:"targets" in em.packets and em.targets[0]==2139 and em.targets[9]==2014)
                    wait(lambda:states[-1]["frame"]["rs485_drive"]["targets"][9]==2014)
                    self.assertEqual(states[-1]["frame"]["mode"],"joint_control")
                else:
                    self.assertTrue(a.call("ver002/control",{"op":"plus"},timeout=2)["ok"])
                    wait(lambda:"plus" in em.packets)
                    self.assertTrue(a.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                    self.assertTrue(a.call("ver002/control",{"op":"target","ch":0,"deg":8},timeout=2)["ok"])
                    wait(lambda:"target" in em.packets and em.raw==2139)
                    wait(lambda: states[-1]["drive"]["targets"][0]==2139)
                    self.assertTrue(a.call("ver002/control",{"op":"lease"},timeout=2)["ok"])
                    inward = a.call("ver002/control",{"op":"target","ch":0,"deg":-3},timeout=2)
                    self.assertTrue(inward["ok"],inward)
                    wait(lambda:em.raw==2014)
                    resumed = a.call("ver002/control",{"op":"target","ch":0,"deg":0},timeout=2)
                    self.assertTrue(resumed["ok"],resumed)
                    wait(lambda:em.raw==2048)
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
            self.assertIn(b"Hub bridge: Socket.IO", log.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
