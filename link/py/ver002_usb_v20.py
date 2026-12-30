"""Staged v20 wire codec. No serial I/O or automatic protocol negotiation."""
import struct

from usb_frame import encode_frame
import ver002_usb_proto as v19

VERSION = 20
CONTROL, TARGETS = 0xA6, 0xA7
OPS = dict(v19.OPS, targets=8)
ALL = 0x3FF
LIMITS = ((1821, 2560), (797, 2389), (2048, 3527), (1821, 3072), (1707, 2275)) * 2
CONTROL_STRUCT = struct.Struct("<BIIIBHH")
TARGETS_STRUCT = struct.Struct("<BIIIBH10H")
DRIVE_STRUCT = struct.Struct("<IBHHBB10H")
SNAP_SIZE = v19.DRIVE_OFFSET + DRIVE_STRUCT.size + 2 * v19.FOOT_STRUCT.size


def _check(ch, value):
    low, high = LIMITS[ch]
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid joint target")


def control_frame(request_id, boot, session, op, mask=0, target=0):
    if type(mask) is not int or not 0 <= mask <= ALL or type(target) is not int:
        raise ValueError("invalid mask or target")
    if op == "target":
        if not mask or mask & (mask - 1):
            raise ValueError("single joint required")
        _check(mask.bit_length() - 1, target)
    elif op not in v19.OPS or target or (op == "arm") != bool(mask):
        raise ValueError("invalid control")
    return encode_frame(CONTROL, CONTROL_STRUCT.pack(
        VERSION, request_id, boot, session, OPS[op], mask, target))


def targets_frame(request_id, boot, session, positions):
    """One atomic endpoint update. Keys are joint channels, never servo IDs."""
    if not positions:
        raise ValueError("empty selection")
    mask = 0
    values = [v19.NO_POSITION] * 10
    for ch, value in positions.items():
        if type(ch) is not int or not 0 <= ch < 10:
            raise ValueError("invalid channel")
        _check(ch, value)
        mask |= 1 << ch
        values[ch] = value
    return encode_frame(TARGETS, TARGETS_STRUCT.pack(
        VERSION, request_id, boot, session, OPS["targets"], mask, *values))


def decode_drive(snapshot):
    if len(snapshot) != SNAP_SIZE or snapshot[0] != VERSION:
        raise ValueError("expected v20 snapshot")
    req, mode, mask, pending, fault, ch, *targets = DRIVE_STRUCT.unpack_from(
        snapshot, v19.DRIVE_OFFSET)
    if ((mask | pending) & ~ALL or mode >= len(v19.DRIVE_MODES)
            or fault >= len(v19.FAULTS) or (ch >= 10 and ch != 255)):
        raise ValueError("invalid drive state")
    return dict(request_id=req, mode=v19.DRIVE_MODES[mode], mask=mask,
                unconfirmed=pending, fault=v19.FAULTS[fault], fault_ch=ch, targets=targets)
