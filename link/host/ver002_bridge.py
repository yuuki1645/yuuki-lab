#!/usr/bin/env python3
"""CoreS3 USB v16 read-only bridge -> Robotics Hub, Socket.IO :8794.

This is the only process opening the selected COM port. The browser has no
command endpoint; only HELLO_REQUEST and PING can be sent over USB.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
from struct import error as struct_error
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import ver002_usb_proto as proto

HEARTBEAT_SECONDS = 1.0
STALE_SECONDS = 3.0
REOPEN_SECONDS = 6.0


class Session:
    """USB session state machine, independent of pyserial and Socket.IO."""

    def __init__(self, port, clock=time.monotonic):
        self.port = port
        self.clock = clock
        self.bridge_id = uuid.uuid4().hex
        self.epoch = 0
        self.next_id = secrets.randbits(32)
        self.usb_open = False
        self.parser = proto.FrameParser()
        self.invalid_payloads = 0
        self.duplicates = 0
        self.gaps = 0
        self.error = None
        self._reset_link()

    def _reset_link(self):
        self.boot = None
        self.bus_state = None
        self.sample = None
        self.sample_at = None
        self.last_ack = None
        self.last_sent = None
        self.pending = None
        self.lost_at = self.clock()
        self.rtt_ms = None
        self.gaps = 0
        self.duplicates = 0

    def connection(self, opened, error=None):
        self.usb_open = opened
        self.error = error
        self.parser = proto.FrameParser()
        self.invalid_payloads = 0
        self._reset_link()

    def _lose(self, reason):
        self._reset_link()
        self.error = reason

    def tick(self):
        """Return next whitelisted request, or None. At most one per second."""
        if not self.usb_open:
            return None
        now = self.clock()
        if self.last_ack is not None and now - self.last_ack >= STALE_SECONDS:
            self._lose("USB heartbeat timeout; handshaking again")
        if self.last_sent is not None and now - self.last_sent < HEARTBEAT_SECONDS:
            return None
        self.next_id = (self.next_id + 1) & 0xFFFFFFFF
        command = proto.HELLO_REQUEST if self.boot is None else proto.PING
        self.pending = (command, self.next_id)
        self.last_sent = now
        return proto.request_frame(command, self.next_id)

    def should_reopen(self):
        return (self.usb_open and self.boot is None and
                self.clock() - self.lost_at >= REOPEN_SECONDS)

    def feed(self, data):
        now = self.clock()
        for msg, payload in self.parser.feed(data, now):
            try:
                if msg == proto.HELLO:
                    h = proto.decode_hello(payload)
                    if self.pending != (proto.HELLO_REQUEST, h["request_id"]):
                        continue  # stale/unrequested HELLO
                    self.epoch += 1
                    self.boot, self.bus_state = h["boot_id"], h["bus_state"]
                    self.last_ack = now
                    self.rtt_ms = (now - self.last_sent) * 1000
                    self.pending = None
                    self.error = None
                elif msg == proto.ACK:
                    ack = proto.decode_ack(payload)
                    if self.pending != (ack["command"], ack["request_id"]):
                        continue
                    if ack["result"] != 0:
                        self._lose("USB request rejected (result=%d)" % ack["result"])
                    elif ack["command"] == proto.PING and self.boot == ack["boot_id"]:
                        self.last_ack = now
                        self.rtt_ms = (now - self.last_sent) * 1000
                        self.pending = None
                    elif self.boot is not None and self.boot != ack["boot_id"]:
                        self._lose("CoreS3 restarted; handshaking again")
                elif msg == proto.SNAPSHOT:
                    s = proto.decode_snapshot(payload)
                    if self.boot is None:
                        continue
                    if s["boot_id"] != self.boot:
                        self._lose("CoreS3 restarted; handshaking again")
                        continue
                    if self.bus_state != "ready":
                        raise ValueError("Sample while RS485 not ready")
                    if self.sample is not None:
                        delta = (s["seq"] - self.sample["seq"]) & 0xFFFFFFFF
                        if delta == 0 or delta >= 0x80000000:
                            self.duplicates += 1
                            continue
                        self.gaps += delta - 1
                    self.sample, self.sample_at = s, now
            except (ValueError, struct_error):
                self.invalid_payloads += 1

    def snapshot(self):
        now = self.clock()
        linked = (self.usb_open and self.last_ack is not None
                  and now - self.last_ack < STALE_SECONDS)
        fresh = (linked and self.sample_at is not None
                 and now - self.sample_at < STALE_SECONDS)
        sample = self.sample if fresh else None
        return dict(protocol=proto.VERSION, mode="read_only", port=self.port,
                    session=f"{self.bridge_id}:{self.epoch}", usb_open=self.usb_open,
                    linked=linked, streaming=fresh,
                    bus_state=self.bus_state if linked else None,
                    rtt_ms=self.rtt_ms if linked else None,
                    seq=sample["seq"] if sample else None,
                    uptime_ms=sample["uptime_ms"] if sample else None,
                    period_us=sample["period_us"] if sample else None,
                    scan_us=sample["scan_us"] if sample else None,
                    age_ms=(now - self.sample_at) * 1000 if sample else None,
                    tx_drops=self.sample["tx_drops"] if self.sample else None,
                    rx_gaps=self.gaps, duplicates=self.duplicates,
                    crc_errors=self.parser.crc_errors,
                    header_errors=self.parser.header_errors,
                    invalid_payloads=self.invalid_payloads,
                    dropped_bytes=self.parser.dropped_bytes,
                    found=sample["found"] if sample else None,
                    expected=len(proto.NODES),
                    nodes=sample["nodes"] if sample else proto.unknown_nodes(),
                    error=self.error)



def read_usb(session, lock, stop):
    import serial
    while not stop.is_set():
        error = None
        try:
            # Explicit port only. Do not probe other serial devices.
            device = serial.Serial(port=None, baudrate=115200, timeout=0.05,
                                   write_timeout=0.1, rtscts=False, dsrdtr=False, xonxoff=False)
            device.dtr = False
            device.rts = False
            device.port = session.port
            with device:
                with lock:
                    session.connection(True)
                while not stop.is_set():
                    with lock:
                        request = session.tick()
                        reopen = session.should_reopen()
                    if reopen:
                        raise serial.SerialException("No v16 handshake; reopening COM")
                    if request is not None and device.write(request) != len(request):
                        raise serial.SerialException("Partial USB request write")
                    data = device.read(min(max(device.in_waiting, 1), 1024))
                    with lock:
                        session.feed(data)
        except (serial.SerialException, OSError) as exc:
            error = str(exc)
        finally:
            with lock:
                session.connection(False, error)
        stop.wait(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("VER002_SERIAL_PORT"),
                        help="CoreS3 COM port (or VER002_SERIAL_PORT)")
    parser.add_argument("--bind", default="0.0.0.0", help="Hub bind address")
    parser.add_argument("--listen-port", type=int, default=8794, help="Hub Socket.IO port")
    parser.add_argument("--console", action="store_true",
                        help="decode snapshots in terminal instead of starting Hub bridge")
    args = parser.parse_args()
    if not args.port:
        parser.error("Specify --port COMx or VER002_SERIAL_PORT")
    try:
        import serial  # noqa: F401
        if not args.console:
            from flask import Flask, jsonify
            from flask_socketio import SocketIO, emit
    except ImportError:
        parser.error("Install dependencies: python -m pip install -r atom-rt/tools/requirements.txt")

    session = Session(args.port)
    lock = threading.Lock()
    stop = threading.Event()

    def get_state():
        with lock:
            return session.snapshot()

    if not args.console:
        app = Flask("ver002_bridge")
        sio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

        @app.get("/api/ver002/status")
        def status():
            return jsonify(get_state())

        @sio.on("connect")
        def on_connect():
            emit("ver002/state", get_state())

        # No command handlers and no legacy recording/control endpoints.
        def publish():
            while not stop.wait(0.25):
                sio.emit("ver002/state", get_state())

    worker = threading.Thread(target=read_usb, args=(session, lock, stop), daemon=True)
    worker.start()
    print(f"Ver_002 USB v16, read-only, {args.port}", flush=True)
    try:
        if args.console:
            last = None
            while not stop.wait(0.25):
                state = get_state()
                key = (state["session"], state["seq"], state["linked"], state["bus_state"], state["error"])
                if key != last:
                    print(state, flush=True)
                    last = key
        else:
            sio.start_background_task(publish)
            print(f"Hub bridge: Socket.IO {args.bind}:{args.listen_port}", flush=True)
            sio.run(app, host=args.bind, port=args.listen_port, allow_unsafe_werkzeug=True,
                    use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join(timeout=2)


if __name__ == "__main__":
    main()
