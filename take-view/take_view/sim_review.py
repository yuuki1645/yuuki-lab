"""Read PR #57 streams without changing the experiment. No USB or network I/O."""
from array import array
from collections import deque
import math

from take_view import ver002
from ver002_sim_analysis import Report


def read(folder, counts):
    report = Report()
    times, channels = array("d"), {}
    real = iter(ver002.records(folder, "telemetry"))
    recent = deque(maxlen=128)
    following = next(real, None)
    streams = (ver002.records(folder, name) for name in ("sim_telemetry", "comparison"))
    previous = None
    for raw, ref in zip(*streams, strict=True):
        _, _, received, sample = raw
        pair = ref[3]
        packet = sample["packet"]
        stamp = sample["aligned_t_ns"]
        key = (sample["connection"], packet["revision"])
        if (received != ref[2] or stamp != pair["aligned_t_ns"]
                or key != (pair["connection"], pair["revision"]) or packet["seq"] != pair["sim_seq"]
                or sample["selected"] != pair["selected"] or packet.get("sync_mode") != pair["sync_mode"]):
            raise ValueError("Inconsistent Sim pair")
        while following and following[2] <= received:
            recent.append((round(following[2]*1e9), following[3]))
            following = next(real, None)
        usb = None
        if pair["real_seq"] is not None:
            t = pair["real_t_ns"]
            usb = next((data for at, data in reversed(recent) if at == t and data["seq"] == pair["real_seq"]), None)
            if usb is None or pair["lag_ns"] != stamp-t or not 0 <= stamp-t <= 150_000_000 or pair["unmatched"]:
                raise ValueError("Invalid real reference")
        elif pair["real_t_ns"] is not None or pair["lag_ns"] is not None:
            raise ValueError("Partial real reference")
        row = report.add(stamp/1e9, sample, pair, usb)
        # Keep invalid alignments in the report but do not plot them at a false time.
        if not 0 <= stamp <= round(received*1e9):
            continue
        t = stamp/1e9
        if times and (key != previous or t-times[-1] > .5) and t > times[-1]:
            times.append((t + times[-1])/2)
            for col in channels.values():
                col.append(math.nan)
        times.append(t)
        for name, value in row.items():
            if name not in channels:
                channels[name] = array("d")
            channels[name].append(math.nan if value is None else value)
        previous = key
    n = 0
    for n, _, t, event in ver002.records(folder, "sim_events"):
        report.event(t, event)
    if (n != counts["sim_events"] or report.n != counts["sim_telemetry"]
            or report.n != counts["comparison"]):
        raise ValueError("Sim stream count mismatch")
    if any(t < times[i] for i, t in enumerate(times[1:])):
        order = sorted(range(len(times)), key=times.__getitem__)
        times = array("d", (times[i] for i in order))
        channels = {name: array("d", (col[i] for i in order)) for name, col in channels.items()}
    return report, times, channels
