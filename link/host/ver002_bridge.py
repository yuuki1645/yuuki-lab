#!/usr/bin/env python3
"""CoreS3 USB v16 read-only bridge -> Robotics Hub, Socket.IO :8794.

This is the only process opening the selected COM port. Only HELLO_REQUEST and PING can be sent over USB; recording commands act on PC disk only.
"""
from __future__ import annotations

from collections import deque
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
        self.events = deque(maxlen=5000)
        self.event_seq = 0
        self._reset_link()

    def event(self, message):
        self.event_seq += 1
        self.events.append(time.strftime("%H:%M:%S") + " " + message)

    def _reset_link(self):
        self.boot = None
        self.bus_state = None
        self.sample = None
        self.sample_at = None
        self.sample_wall = None
        self.last_ack = None
        self.last_sent = None
        self.pending = None
        self.lost_at = self.clock()
        self.rtt_ms = None
        self.gaps = 0
        self.duplicates = 0

    def connection(self, opened, error=None):
        if opened != self.usb_open or error != self.error:
            self.event("USB open" if opened else "USB closed: " + str(error or "stopped"))
        self.usb_open = opened
        self.error = error
        self.parser = proto.FrameParser()
        self.invalid_payloads = 0
        self._reset_link()

    def _lose(self, reason):
        self._reset_link()
        self.error = reason
        self.event(reason)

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
                    self.event("HELLO: CoreS3 RS485 " + self.bus_state)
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
                    prior = {n["id"]: (n["status"], n["error"]) for n in self.sample["nodes"]} if self.sample else {}
                    for n in s["nodes"]:
                        if prior.get(n["id"]) != (n["status"], n["error"]):
                            self.event(f'RS485 ID {n["id"]}: {n["status"]} error={n["error"]}')
                    self.sample, self.sample_at = s, now
                    self.sample_wall = time.time()
            except (ValueError, struct_error):
                self.invalid_payloads += 1

    def snapshot(self):
        now = self.clock()
        linked = (self.usb_open and self.last_ack is not None
                  and now - self.last_ack < STALE_SECONDS)
        fresh = (linked and self.sample_at is not None
                 and now - self.sample_at < STALE_SECONDS)
        sample = self.sample if fresh else None
        state = dict(protocol=proto.VERSION, mode="read_only", port=self.port,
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
                    error=self.error, events={"seq": self.event_seq, "lines": list(self.events)})
        state["frame"] = proto.m5_frame(state, self.sample_wall)
        return state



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
    parser.add_argument("--recordings", type=Path, help="Optional local recordings directory")
    args = parser.parse_args()
    if not args.port:
        parser.error("Specify --port COMx or VER002_SERIAL_PORT")
    try:
        import serial  # noqa: F401
        if not args.console:
            from flask import Flask, jsonify
            from flask_socketio import SocketIO, emit
            from flask_cors import CORS
    except ImportError:
        parser.error("Install dependencies: python -m pip install -r link/host/requirements.txt")

    session = Session(args.port)
    lock = threading.Lock()
    stop = threading.Event()

    def get_state():
        with lock:
            return session.snapshot()

    if not args.console:
        from m5_record_store import M5RecordStore
        from ver002_record_api import register_record_routes
        from policy_trace import register_routes
        store = M5RecordStore(args.recordings)
        app = Flask("ver002_bridge")
        CORS(app)
        record_lock = threading.Lock()
        record_session = None
        record_error = None
        def record_status():
            return {**store.status(), "error": record_error}
        def start_record(body):
            nonlocal record_session, record_error
            with record_lock:
                state = get_state()
                if not state["streaming"]:
                    return {"ok": False, "error": "CoreS3 telemetry unavailable"}
                if not isinstance(body, dict):
                    return {"ok": False, "error": "bad request"}
                if not all(isinstance(body.get(k, ""), str) for k in ("name", "notes")):
                    return {"ok": False, "error": "bad name or notes"}
                record_error = None
                row = store.start(name=body.get("name", ""), notes=body.get("notes", ""),
                                  port=args.port, atom_name="CoreS3", mode="read_only",
                                  hello="USB v16 full feedback")
                record_session = state["session"]
                return row
        def stop_record():
            with record_lock:
                return store.stop()
        register_record_routes(app, store, start_record, stop_record)
        register_routes(app)
        sio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

        @app.get("/api/ver002/status")
        def status():
            return jsonify(get_state())

        @sio.on("connect")
        def on_connect():
            emit("ver002/state", get_state())
            emit("m5/record", record_status())

        # Disk-only whitelist. No motor, calibration or USB passthrough.
        @sio.on("m5/cmd")
        def on_cmd(body):
            if not isinstance(body, dict):
                return
            if body.get("op") == "record_start":
                result = start_record(body)
                if not result.get("ok"):
                    emit("m5/record", {**record_status(), "error": result.get("error")})
            elif body.get("op") == "record_stop":
                stop_record()

        def publish():
            nonlocal record_error
            while not stop.wait(0.25):
                state = get_state()
                try:
                    with record_lock:
                        if store.is_recording():
                            if not state["streaming"] or state["session"] != record_session:
                                store.stop("USB telemetry interrupted")
                                record_error = "USB telemetry interrupted; recording stopped"
                            else:
                                store.append(state["frame"])
                except OSError as exc:
                    record_error = str(exc)
                    try:
                        stop_record()
                    except OSError:
                        pass
                sio.emit("ver002/state", state)
                sio.emit("m5/record", record_status())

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
        if not args.console:
            stop_record()


if __name__ == "__main__":
    main()
