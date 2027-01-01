"""Ver_002 USB v19, distinct from the existing ver14/15 message payloads.

The shared wire framing/CRC comes from usb_frame. Fixed-size messages
allow immediate rejection of invalid lengths; read boundaries are irrelevant.
"""
from __future__ import annotations

import struct
from usb_frame import MAGIC, FRAME_OVERHEAD, crc16, encode_frame

VERSION = 19
HELLO, SNAPSHOT, ACK = 0x20, 0x21, 0x22
HELLO_REQUEST, PING = 0xA0, 0xA1
RIGHT_TEST = 4
CONTROL = 0xA5
OPS = dict(arm=1, zero=2, plus=3, minus=4, stop=5, lease=6, target=7)
FULL_FEEDBACK = 2
FOOT_FEEDBACK = 8
CAPABILITIES = RIGHT_TEST | FULL_FEEDBACK | FOOT_FEEDBACK
NO_POSITION = 0xFFFF
JOINT_NAMES = ("hip_roll", "hip_pitch", "knee_pitch", "ankle_pitch", "ankle_roll")
NODES = [
    (base + i + 1, "servo", offset + i, f"{side}_{name}")
    for side, base, offset in (("right", 10, 0), ("left", 20, 5))
    for i, name in enumerate(JOINT_NAMES)
] + [(19, "foot", 0, "right_foot"), (29, "foot", 1, "left_foot")]
STATUSES = ("ok", "timeout", "device_error", "invalid_reply", "unknown")
BUS_STATES = ("ready", "grove_error", "checksum_error")
REQUEST_STRUCT = struct.Struct("<BI")
HELLO_STRUCT = struct.Struct("<5B3I")
ACK_STRUCT = struct.Struct("<3B2I")
SNAP_HEADER = struct.Struct("<B6I")
NODE_STRUCT = struct.Struct("<3BHHBHHH4B")
CONTROL_STRUCT = struct.Struct("<BIIIBBH")
DRIVE_STRUCT = struct.Struct("<I5B5H")
DRIVE_MODES = ("idle", "holding", "moving", "fault")
FAULTS = ("none", "lease", "feedback", "range", "not_stationary", "register", "following", "rejected", "timeout")
FOOT_STRUCT = struct.Struct("<4H4HB")
DRIVE_OFFSET = SNAP_HEADER.size + NODE_STRUCT.size * len(NODES)
SNAP_SIZE = DRIVE_OFFSET + DRIVE_STRUCT.size + 2 * FOOT_STRUCT.size
RESPONSE_SIZES = {HELLO: HELLO_STRUCT.size, ACK: ACK_STRUCT.size, SNAPSHOT: SNAP_SIZE}


def request_frame(command: int, request_id: int) -> bytes:
    if command not in (HELLO_REQUEST, PING):
        raise ValueError("Only HELLO and PING are enabled")
    return encode_frame(command, REQUEST_STRUCT.pack(VERSION, request_id))


def control_frame(request_id, boot, session, op, mask=0, target=0):
    if (op not in OPS or (op == "arm" and mask not in (1,2,4,8,16,31)) or
            (op == "target" and (mask not in (1,2,4,8,16) or not 0 <= target <= 4095)) or
            (op not in ("arm","target") and mask != 0) or (op != "target" and target != 0)):
        raise ValueError("Invalid right-leg control")
    return encode_frame(CONTROL, CONTROL_STRUCT.pack(VERSION, request_id, boot, session, OPS[op], mask, target))


class FrameParser:
    """Bounded streaming parser. Resync within the same read on bad CRC/length."""

    def __init__(self, sizes=RESPONSE_SIZES):
        self.sizes = sizes
        self.buffer = bytearray()
        self.last_byte = None
        self.dropped_bytes = 0
        self.crc_errors = 0
        self.header_errors = 0
        self.rx_bytes = 0
        self.rx_reads = 0
        self.partial_timeouts = 0
        self.timeout_bytes = 0
        self.crc_by_type = {}

    def _discard(self, count):
        del self.buffer[:count]
        self.dropped_bytes += count

    def feed(self, data: bytes, now: float) -> list[tuple[int, bytes]]:
        if self.buffer and self.last_byte is not None and now - self.last_byte >= 0.2:
            self.partial_timeouts += 1
            self.timeout_bytes += len(self.buffer)
            self._discard(len(self.buffer))
        if data:
            self.rx_reads += 1
            self.rx_bytes += len(data)
            self.last_byte = now
        out = []
        # Serial reads are bounded by the caller; process in blocks even if
        # another caller supplies an arbitrarily long chunk.
        for start in range(0, len(data), 512):
            self.buffer.extend(data[start:start + 512])
            while self.buffer:
                idx = self.buffer.find(MAGIC)
                if idx < 0:
                    keep = int(self.buffer[-1] == MAGIC[0])
                    self._discard(len(self.buffer) - keep)
                    break
                if idx:
                    self._discard(idx)
                if len(self.buffer) < 5:
                    break
                msg = self.buffer[2]
                size = self.buffer[3] | self.buffer[4] << 8
                if self.sizes.get(msg) != size:
                    self.header_errors += 1
                    self._discard(1)
                    continue
                total = FRAME_OVERHEAD + size
                if len(self.buffer) < total:
                    break
                received_crc = int.from_bytes(self.buffer[total - 2:total], "little")
                if crc16(self.buffer[2:total - 2]) != received_crc:
                    self.crc_errors += 1
                    self.crc_by_type[msg] = self.crc_by_type.get(msg, 0) + 1
                    self._discard(1)
                    continue
                out.append((msg, bytes(self.buffer[5:total - 2])))
                del self.buffer[:total]
        return out


def decode_hello(payload):
    version, caps, state, count, joints, boot, req, session = HELLO_STRUCT.unpack(payload)
    if (version != VERSION or caps != CAPABILITIES or state >= len(BUS_STATES)
            or count != len(NODES) or joints != 10):
        raise ValueError("Incompatible v19 HELLO")
    return {"boot_id": boot, "request_id": req, "session": session, "bus_state": BUS_STATES[state]}


def decode_ack(payload):
    version, command, result, boot, req = ACK_STRUCT.unpack(payload)
    if version != VERSION or result > 2:
        raise ValueError("Invalid v19 ACK")
    return {"command": command, "result": result, "boot_id": boot, "request_id": req}


def unknown_nodes():
    return [dict(id=i, kind=k, ch=c, name=n, status="unknown", error=None,
                 raw=None, delta_deg=None, goal_raw=None, goal_deg=None,
                 volt=None, amp=None, watt=None, current_raw=None, speed_raw=None,
                 load_raw=None, temp_c=None, torque=None, moving=None,
                 servo_status=None) for i, k, c, n in NODES]


def _decode_drive(payload):
    request_id, mode, mask, unconfirmed, fault, ch, *targets = DRIVE_STRUCT.unpack_from(payload, DRIVE_OFFSET)
    if (mode >= len(DRIVE_MODES) or mask not in (0,1,2,4,8,16,31) or
            unconfirmed & ~31 or fault >= len(FAULTS) or ch not in (0,1,2,3,4,255) or
            any(v != NO_POSITION and v > 4095 for v in targets)):

        raise ValueError("Invalid right-leg state")
    return dict(request_id=request_id, mode=DRIVE_MODES[mode], mask=mask,
                 unconfirmed=unconfirmed, fault=FAULTS[fault], fault_ch=None if ch == 255 else ch,
                 targets=[None if v == NO_POSITION else v for v in targets])


def decode_snapshot(payload):
    return decode_samples(payload, VERSION, DRIVE_STRUCT.size, _decode_drive)


def decode_samples(payload, expected_version, drive_size, decode_drive):
    version, boot, seq, uptime, period, scan, drops = SNAP_HEADER.unpack_from(payload)
    if version != expected_version or len(payload) != DRIVE_OFFSET + drive_size + 2 * FOOT_STRUCT.size:
        raise ValueError("Incompatible snapshot")
    nodes = unknown_nodes()
    for idx, (expected, kind, ch, name) in enumerate(NODES):
        (node_id, status, error, raw, goal, volt, curr, speed, load,
         temp, torque, moving, servo_status) = NODE_STRUCT.unpack_from(
            payload, SNAP_HEADER.size + idx * NODE_STRUCT.size)
        if node_id != expected or status >= len(STATUSES):
            raise ValueError("Invalid snapshot node contract")
        if (error != 0) != (status == 2):
            raise ValueError("Invalid device error")
        node = nodes[idx]
        node.update(status=STATUSES[status], error=error)
        if status == 0 and kind == "servo":
            if raw > 4095:
                raise ValueError("Invalid servo position")
            # Same units as previous SM105BL implementation. A target register
            # is not a live command if torque is off or the value is invalid.
            v = volt / 10.0
            a = curr * 0.0065
            node.update(raw=raw, delta_deg=(raw - 2048) * 360 / 4096,
                        goal_raw=goal,
                        goal_deg=(goal - 2048) * 360 / 4096 if torque == 1 and goal <= 4095 else None,
                        volt=v, amp=a, watt=v * a, current_raw=curr,
                        speed_raw=speed, load_raw=load, temp_c=temp,
                        torque=torque, moving=moving, servo_status=servo_status)
        elif raw != NO_POSITION or any((goal, volt, curr, speed, load, temp, torque, moving, servo_status)):
            raise ValueError("Unexpected feedback for missing/foot node")
    drive = decode_drive(payload)
    for side in range(2):
        node = nodes[10 + side]
        *values, saturated = FOOT_STRUCT.unpack_from(payload, DRIVE_OFFSET + drive_size + side * FOOT_STRUCT.size)
        mv, grams = values[:4], values[4:]
        if node["status"] != "ok":
            if any(values) or saturated:
                raise ValueError("Unexpected foot feedback for missing node")
            continue
        if (any(v > 5500 for v in mv) or any(g > 2000 for g in grams)
                or saturated & ~15 or any(saturated & (1 << i) and grams[i] != 2000 for i in range(4))):
            raise ValueError("Invalid foot feedback")
        node.update(foot_mv=mv, foot_grams=grams, foot_saturated_mask=saturated)
    return dict(drive=drive, boot_id=boot, seq=seq, uptime_ms=uptime, period_us=period or None,
                scan_us=scan, tx_drops=drops, nodes=nodes,
                found=sum(n["status"] == "ok" for n in nodes))


def m5_frame(state, timestamp):
    """One canonical display/record frame, shared by all Hub tabs.

    Legacy recording/Isaac field names are retained as a data schema only.
    No external encoder, I2C meter or simulated sensor data is generated.
    """
    if not state["streaming"]:
        return None
    joints = {n["ch"]: n for n in state["nodes"] if n["kind"] == "servo"}
    def joint_values(key):
        return [joints[i].get(key) for i in range(10)]
    def foot_sample(side):
        n = state["nodes"][10 + side]
        if n["status"] != "ok" or "foot_grams" not in n:
            return None
        grams, mv, saturated = n["foot_grams"], n["foot_mv"], n["foot_saturated_mask"]
        return dict(ok=True, seq=state["seq"], mask=15, force_kg=sum(grams) / 1000,
                    corners={name: dict(force_kg=grams[i] / 1000, voltage_v=mv[i] / 1000,
                                        saturated=bool(saturated & (1 << i)))
                             for i, name in enumerate(("top_left", "top_right", "bottom_right", "bottom_left"))})
    drive = state["drive"]
    active = drive and drive["mode"] in ("holding", "moving")
    return dict(t=timestamp, seq=state["seq"],
                period_us=state["period_us"] or 0, loop_us=state["scan_us"],
                sense_us=state["scan_us"], jitter_us=0, overrun=False,
                cmd=joint_values("goal_deg"), corr=joint_values("delta_deg"),
                raw=[None]*10, unwrap=[None]*10,
                as_ok=[joints[i]["status"] == "ok" for i in range(10)],
                mag=[], agc=[], volt=joint_values("volt"),
                amp=joint_values("amp"), watt=joint_values("watt"),
                ina_ok=[], i2c_err=0, servo_ok=state["found"] == 12,
                mode=("joint_control" if state.get("protocol")==20 else "right_test") if active else "read_only",
                out_mask=drive["mask"] if active else 0, foot=foot_sample(0), foot_left=foot_sample(1),
                rs485_protocol=state.get("protocol", VERSION),
                rs485_timing=state.get("timing"),
                rs485_drive=drive,
                rs485_nodes=state["nodes"])
