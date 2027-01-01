"""Optional Sim streams. All serialization and time matching run on the take writer."""
from collections import deque
import logging

STREAMS = ("sim_telemetry", "sim_events", "comparison")
FILES = tuple(s + ".jsonl" for s in STREAMS)
MAX_LAG_NS = 150_000_000


class SimCapture:
    def __init__(self, take, encode):
        self.encode = encode
        self.take = take
        self.real = deque(maxlen=128)
        self.handles = {}
        self.counts = dict.fromkeys(STREAMS, 0)
        self.failed = False

    def observe(self, seq, stamp):
        # Only rows successfully written to telemetry.jsonl can become references.
        self.real.append((seq, stamp - self.take.start_ns))

    def _write(self, stream, t_ns, data):
        self.handles[stream].write(self.encode(dict(t_ns=t_ns, data=data)))
        self.counts[stream] += 1

    def append(self, item, stamp):
        if self.failed:
            return
        try:
            if not self.handles:
                for name in STREAMS:
                    self.handles[name] = (self.take.path / (name + ".jsonl")).open("x", encoding="utf-8")
            t_ns = stamp - self.take.start_ns
            event, sample = item
            if event:
                self._write("sim_events", t_ns, event)
            if sample:
                self._sample(sample, t_ns)
        except Exception:
            self._fail()

    def _sample(self, sample, t_ns):
        packet = sample["packet"]
        # received_ns is the Isaac process monotonic sample time on the main PC.
        # measured_ns is PhysX elapsed time and must never be used as wall time.
        aligned = packet["received_ns"] - sample["offset_ns"] - self.take.start_ns
        match = None
        if not 0 <= aligned <= t_ns:
            reason = "outside_window"
        elif t_ns - aligned > 500_000_000:
            reason = "stale_sim"
        else:
            match = next(((seq, t) for seq, t in reversed(self.real)
                          if 0 <= aligned - t <= MAX_LAG_NS), None)
            reason = None if match else "no_recent_usb"
        key = dict(connection=sample["connection"], revision=packet["revision"], sim_seq=packet["seq"])
        self._write("sim_telemetry", t_ns, dict(sample, aligned_t_ns=aligned))
        self._write("comparison", t_ns, dict(
            **key, aligned_t_ns=aligned, real_seq=match[0] if match else None,
            real_t_ns=match[1] if match else None, lag_ns=aligned-match[1] if match else None,
            unmatched=reason, sync_mode=packet.get("sync_mode"), selected=sample["selected"]))

    def _fail(self):
        logging.exception("Sim recording unavailable; continuing USB take")
        self.failed = True
        self.take.meta["sim_record_error"] = True

    def flush(self):
        if not self.failed:
            try:
                for handle in self.handles.values():
                    handle.flush()
            except OSError:
                self._fail()

    def close(self):
        for handle in self.handles.values():
            try:
                handle.close()
            except OSError:
                self._fail()
        self.handles.clear()
