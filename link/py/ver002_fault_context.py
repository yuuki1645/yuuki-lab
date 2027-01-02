"""Extract the 5 s before / 2 s after a recorded fault, without changing a take.
Run: python link/py/ver002_fault_context.py PATH_TO_TAKE [--event-id ID]
"""
import argparse
import json
from pathlib import Path


def rows(folder, name):
    path = folder / (name + ".jsonl")
    if path.is_file():
        with path.open(encoding="utf-8") as f:
            for line in f:
                yield json.loads(line)


def signed_delta(value, reference):
    return ((value-reference+2**31) % 2**32)-2**31


def extract(folder, event_id=None):
    folder = Path(folder)
    evidence = [r for r in rows(folder, "events") if r["data"].get("event") == "fault_evidence"]
    # Diagnostics is a redundant copy; recover if the event stream was dropped.
    keys = {(r["data"]["boot_id"], r["data"]["event_id"]) for r in evidence}
    for row in rows(folder, "diagnostics"):
        d = row["data"]
        if d.get("event") == "fault_evidence" and (d["boot_id"], d["event_id"]) not in keys:
            evidence.append(row)
            keys.add((d["boot_id"], d["event_id"]))
    evidence.sort(key=lambda r:r["t_ns"])
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None
    for row in evidence:
        d = row["data"]
        if event_id is not None and d["event_id"] != event_id:
            continue
        # A take belongs to one boot. Match the carrying snapshot exactly, not
        # the arrival time of a potentially retransmitted diagnostic.
        ref = next((r for r in rows(folder,"telemetry") if r["data"]["seq"] == d["seq"]), None)
        telemetry, imu, timing = [], [], []
        if ref is not None:
            at = d["detected_uptime_ms"]
            ref_data = ref["data"]
            host_est = ref["t_ns"]-signed_delta(ref_data["uptime_ms"],at)*1_000_000
            for r in rows(folder,"telemetry"):
                delta = signed_delta(r["data"]["uptime_ms"],at)
                if -5000 <= delta <= 2000 and abs(r["t_ns"]-host_est) <= 15_000_000_000:
                    telemetry.append(dict(offset_ms=delta, **r))
            seqs = {r["data"]["seq"] for r in telemetry}
            for r in rows(folder,"diagnostics"):
                data = r["data"]
                if data.get("kind") in ("timing","schedule") and data.get("boot_id")==d["boot_id"] and data.get("seq") in seqs:
                    timing.append(r)
            # micros() wraps independently of millis(); host window prevents
            # matching a sample from a different 71-minute wrap.
            for r in rows(folder,"imu"):
                data = r["data"]
                if data.get("boot_id") != d["boot_id"] or abs(r["t_ns"]-host_est)>15_000_000_000:
                    continue
                delta = signed_delta(data["device_us"], (at*1000) % 2**32)/1000
                if -5000 <= delta <= 2000:
                    imu.append(dict(offset_ms=delta, **r))
        def coverage(seq):
            return dict(count=len(seq), first_offset_ms=seq[0]["offset_ms"] if seq else None,
                        last_offset_ms=seq[-1]["offset_ms"] if seq else None)
        yield dict(fault=d, requested_window_ms=[-5000,2000], carrying_snapshot_found=ref is not None,
                   telemetry_coverage=coverage(telemetry), imu_coverage=coverage(imu),
                   manifest=manifest, telemetry=telemetry, imu=imu, timing=timing)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("take", type=Path)
    parser.add_argument("--event-id", type=int)
    args=parser.parse_args()
    print(json.dumps(list(extract(args.take,args.event_id)),ensure_ascii=True,indent=2))


if __name__ == "__main__":
    main()
