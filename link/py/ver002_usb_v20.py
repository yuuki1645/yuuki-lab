"""CoreS3 v20 wire codec. No serial I/O or automatic protocol negotiation."""
import math
import struct
import ver002_imu as imu

from usb_frame import encode_frame
import ver002_usb_proto as v19
from ver002_limits import COMMAND as LIMITS, COMMAND_DEG, HOLD, HOLD_DEG

VERSION = 20
CONTROL, TARGETS = 0xA6, 0xA7
OPS = dict(v19.OPS, targets=8, hold=9, resume=10)
ALL = 0x3FF
UNIFIED_CONTROL = 32
SPLIT_LIMITS = 64
LIMIT_MARGINS = 128
PROTECTIVE_HOLD = 1
DRIVE_MODES = v19.DRIVE_MODES + ("protective_hold",)
# Frozen historical profile (caps=122), not derived from mutable current limits.
PREVIOUS_COMMAND_DEG = ((-20, 45), (-110, 30), (0, 110), (-20, 90), (-30, 20)) * 2
PREVIOUS_HOLD_DEG = ((-20, 45), (-110, 30), (-45, 111), (-20, 90), (-30, 20)) * 2
PREVIOUS_FEEDBACK_DEG = ((-20, 45), (-110, 30), (-46, 113), (-20, 90), (-30, 20)) * 2
PREVIOUS_HOLD = tuple((math.ceil(2048 + low*4096/360), math.floor(2048 + high*4096/360))
                      for low, high in PREVIOUS_HOLD_DEG)
FAULTS = v19.FAULTS + ("hold_range", "feedback_range", "ramp_range", "step_size",
                       "reserved_13", "reserved_14")  # Decode older v20 fault frames.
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
    elif op not in (set(v19.OPS) | {"hold", "resume"}) or target or (op == "arm") != bool(mask):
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


def decode_drive(snapshot, *, legacy=False, previous_limits=False):
    if len(snapshot) != SNAP_SIZE or snapshot[0] != VERSION:
        raise ValueError("expected v20 snapshot")
    req, mode, mask, pending, fault, ch, *targets = DRIVE_STRUCT.unpack_from(
        snapshot, v19.DRIVE_OFFSET)
    if ((mask | pending) & ~ALL or mode >= len(DRIVE_MODES)
            or fault >= len(FAULTS) or (ch >= 10 and ch != 255)):
        raise ValueError("invalid drive state")
    active = mode in (1, 2, 4)
    if active and (not mask or pending or fault):
        raise ValueError("inconsistent active state")
    for i,value in enumerate(targets):
        if active and mask & (1 << i):
            # A pre-existing hold is not an external movement request.
            low, high = (2048, 3527) if legacy and i % 5 == 2 else (PREVIOUS_HOLD if legacy or previous_limits else HOLD)[i]
            if not low <= value <= high:
                raise ValueError("invalid held endpoint")
        elif value != v19.NO_POSITION:
            raise ValueError("unexpected target")
    return dict(request_id=req, mode=DRIVE_MODES[mode], mask=mask,
                unconfirmed=pending, fault=FAULTS[fault], fault_ch=None if ch == 255 else ch,
                targets=[None if x == v19.NO_POSITION else x for x in targets])


BASE_CAPS = v19.FULL_FEEDBACK | v19.FOOT_FEEDBACK
JOINT_CONTROL = 16
USB_TX = 0x27
USB_PROGRESS = 0x28
SCHEDULE = 0x29
FAULT_EVIDENCE = 0x2a
SERVO_CONFIG, TRACKING = 0x2b, 0x2c
CONFIG_STRUCT = struct.Struct("<BIIIBBB31s")
TRACKING_STRUCT = struct.Struct("<BIIHH20HIBBH")
EVIDENCE_STRUCT = struct.Struct("<B8I19H15B")
EVIDENCE_CAUSES = ("original", "goal_mismatch", "hard_following", "goal_mismatch_and_hard_following",
                   "sustained_lag", "hold_range", "feedback_range", "ramp_range", "step_size",
                   "deadline", "not_stationary", "register_read", "register_write",
                   "settings_readback", "off_readback")
SCHEDULE_STRUCT = struct.Struct("<B6I2H3B")
PROGRESS_STRUCT = struct.Struct("<B4IH2B")
TX_GROUPS = ("control", "snapshot", "timing", "feedback", "arm", "imu", "usb_tx")
TX_STRUCT = struct.Struct("<B5I2H" + "3I"*len(TX_GROUPS))
ARM_TIMING = 0x26
ARM_STRUCT = struct.Struct("<B5I6HB" + "4HB"*10)
FEEDBACK_FAULT = 0x25
FEEDBACK_STRUCT = struct.Struct("<B6I10B3H3BH")
FEEDBACK_REASONS = ("communication_error", "servo_status_error", "undervoltage",
                    "overvoltage", "overtemperature", "overcurrent",
                    "torque_mismatch", "unexpected_torque_on")
FEEDBACK_PHASES = ("idle", "preflight", "before_goal", "verify_goal", "refresh",
                   "holding", "moving", "protective_hold")
TIMING = 0x23
TIMING_STRUCT = struct.Struct("<B8I10H")
SIZES = {**v19.RESPONSE_SIZES, v19.SNAPSHOT: SNAP_SIZE, TIMING: TIMING_STRUCT.size,
         USB_TX: TX_STRUCT.size, USB_PROGRESS: PROGRESS_STRUCT.size, SCHEDULE: SCHEDULE_STRUCT.size, ARM_TIMING: ARM_STRUCT.size, imu.FRAME: imu.BATCH.size, FEEDBACK_FAULT: FEEDBACK_STRUCT.size, FAULT_EVIDENCE: EVIDENCE_STRUCT.size, SERVO_CONFIG: CONFIG_STRUCT.size, TRACKING: TRACKING_STRUCT.size}


class FrameParser(v19.FrameParser):
    def __init__(self):
        super().__init__(SIZES)


def request_frame(command, request_id):
    if command not in (v19.HELLO_REQUEST, v19.PING):
        raise ValueError("unknown request")
    return encode_frame(command, v19.REQUEST_STRUCT.pack(VERSION, request_id))


def decode_hello(payload):
    version, caps, state, count, joints, boot, req, session = v19.HELLO_STRUCT.unpack(payload)
    if (version != VERSION or caps not in (BASE_CAPS, BASE_CAPS | JOINT_CONTROL,
                                          BASE_CAPS | JOINT_CONTROL | UNIFIED_CONTROL,
                                          BASE_CAPS | JOINT_CONTROL | UNIFIED_CONTROL | SPLIT_LIMITS,
                                          BASE_CAPS | JOINT_CONTROL | UNIFIED_CONTROL | SPLIT_LIMITS | LIMIT_MARGINS,
                                          BASE_CAPS | JOINT_CONTROL | UNIFIED_CONTROL | SPLIT_LIMITS | LIMIT_MARGINS | PROTECTIVE_HOLD)
            or state >= len(v19.BUS_STATES) or count != len(v19.NODES) or joints != 10):
        raise ValueError("incompatible v20 HELLO")
    return dict(boot_id=boot, request_id=req, session=session, bus_state=v19.BUS_STATES[state],
                control=bool(caps & LIMIT_MARGINS), split_limits=bool(caps & SPLIT_LIMITS), protective_hold=bool(caps & PROTECTIVE_HOLD))


def decode_ack(payload):
    version, command, result, boot, req = v19.ACK_STRUCT.unpack(payload)
    if version != VERSION or result > 2:
        raise ValueError("invalid v20 ACK")
    return dict(command=command, result=result, boot_id=boot, request_id=req)


def decode_snapshot(payload, *, legacy=False, previous_limits=False):
    return v19.decode_samples(payload, VERSION, DRIVE_STRUCT.size,
                              lambda data: decode_drive(data, legacy=legacy, previous_limits=previous_limits))


def decode_schedule(payload):
    version, boot, seq, control, foot, publish, sweeps, right, left, fast, reads, deferred = SCHEDULE_STRUCT.unpack(payload)
    if version != VERSION or fast > 1 or deferred > 3 or reads > 8 or (not fast and deferred):
        raise ValueError("invalid schedule diagnostic")
    return dict(boot_id=boot, seq=seq, control_us=control, foot_path_us=foot,
                publish_us=publish, completed_sweeps=sweeps, fast=bool(fast),
                foot_reads=reads, foot_deferred_mask=deferred,
                foot_age_ms=[None if age == 65535 else age for age in (right, left)])


def decode_timing(payload):
    version, boot, seq, period, peak, timeouts, latency, stop, detail, *ages = TIMING_STRUCT.unpack(payload)
    if version != VERSION:
        raise ValueError("invalid timing")
    return dict(boot_id=boot, seq=seq, control_ms=period, peak_control_ms=peak,
                bus_failures=timeouts, peak_transaction_us=latency,
                stop_ms=None if stop == 0xffffffff else stop, age_ms=ages,
                fault_detail=detail if detail < 2**31 else detail - 2**32)


def decode_usb_tx(payload):
    version, boot, seq, drops, accepted, short, capacity, minimum, *counts = TX_STRUCT.unpack(payload)
    if version != VERSION or not capacity or minimum > capacity:
        raise ValueError("invalid USB TX report")
    frames = {}
    for i, name in enumerate(TX_GROUPS):
        attempts, refused, incomplete = counts[3*i:3*i+3]
        frames[name] = dict(attempts=attempts, refused=refused, incomplete=incomplete)
    return dict(boot_id=boot, seq=seq, tx_drops=drops, accepted_bytes=accepted,
                short_writes=short, capacity=capacity, min_free=minimum, frames=frames)


def decode_usb_progress(payload):
    version, boot, kicks, stalls, max_stall, pending, init_core, loop_core = PROGRESS_STRUCT.unpack(payload)
    if version != VERSION or init_core not in (0, 1) or loop_core not in (0, 1):
        raise ValueError("invalid USB progress report")
    return dict(boot_id=boot, kicks=kicks, stalls=stalls, max_stall_ms=max_stall,
                pending_bytes=pending, usb_init_core=init_core, loop_core=loop_core)


def decode_arm_timing(payload):
    (version, boot, seq, request, duration, age, mask, transactions, refreshes, writes,
     readback_mask, deadline, completed, *values) = ARM_STRUCT.unpack(payload)
    if (version != VERSION or not 0 < mask <= ALL or readback_mask & ~mask or not deadline
            or completed > 1 or (completed and readback_mask != mask)
            or writes + refreshes > transactions or (age and age < deadline)):
        raise ValueError("invalid arm timing")
    axes = []
    for ch in range(10):
        if mask & (1 << ch):
            speed, limit, read_ms, peak, acc = values[5*ch:5*ch+5]
            settings = (dict(speed=speed, torque_limit=limit, acceleration=acc)
                        if readback_mask & (1 << ch) else None)
            axes.append(dict(channel=ch, servo_id=v19.NODES[ch][0], settings_raw=settings,
                             last_read_ms=read_ms, max_gap_ms=peak))
    return dict(boot_id=boot, seq=seq, arm_request_id=request, arm_ms=duration,
                completed=bool(completed), mask=mask, arm_transactions=transactions,
                refresh_reads=refreshes, setting_writes=writes, axes=axes,
                deadline_ms=deadline, deadline_age_ms=age or None)


def decode_feedback_fault(payload):
    """Firmware reason bits are authoritative. Never infer a cause from later telemetry."""
    (version, boot, seq, event, request, at, elapsed, ch, phase, bits, expected, status,
     error, servo_status, torque, dv, temp, current, position, goal,
     min_dv, max_dv, max_temp, max_current) = FEEDBACK_STRUCT.unpack(payload)
    if (version != VERSION or ch >= 10 or phase >= len(FEEDBACK_PHASES)
            or status > 5 or expected > 1 or not bits or min_dv > max_dv
            or (status != 0 and bits != 1) or (status == 0 and (bits & 1 or position > 4095))
            or (phase == 0) != bool(bits & 128)):
        raise ValueError("invalid feedback diagnostic")
    measurement = None
    if status in (0, 4):
        if position > 4095:
            raise ValueError("invalid feedback position")
        measurement = dict(position_raw=position, position_deg=(position-2048)*360/4096,
                           goal_raw=goal, goal_deg=(goal-2048)*360/4096 if goal <= 4095 else None,
                           current_raw=current, current_a=round(current*.0065, 4),
                           voltage_dv=dv, voltage_v=dv/10, temperature_c=temp,
                           servo_status=servo_status, torque=torque)
    node = v19.NODES[ch]
    specific = {4: "feedback_deadline_exceeded", 5: "bus_transaction_failed"}.get(status)
    reasons = [specific] if specific else [r for i, r in enumerate(FEEDBACK_REASONS) if bits & (1 << i)]
    return dict(event="servo_fault", fault="feedback", boot_id=boot, seq=seq,
                event_id=event, request_id=request, detected_uptime_ms=at,
                elapsed_since_arm_ms=elapsed if phase else None,
                channel=ch, servo_id=node[0], joint=node[3], phase=FEEDBACK_PHASES[phase],
                reason_mask=bits, reasons=reasons,
                probe_status=specific or v19.STATUSES[status], device_error=error, expected_torque=expected,
                measurement=measurement, action="torque_off",
                threshold=dict(voltage_min_v=min_dv/10, voltage_max_v=max_dv/10,
                               temperature_max_c=max_temp, current_raw_max=max_current,
                               current_a_max=round(max_current*.0065, 4)))

def decode_fault_evidence(payload):
    """Independent, optional first-fault evidence. No inference from post-OFF values."""
    (version, boot, seq, event, request, at, age, lag, value, mask, off_mask,
     target, commanded, position, goal, speed, load, current, limit, follow, pause,
     stall, deadline, low, high, expected, setting_speed, step_limit, ch, fault, cause, phase, source, status,
     error, torque, dv, temp, servo_status, moving, addr, size, acc) = EVIDENCE_STRUCT.unpack(payload)
    if (version != VERSION or event == 0 or ch not in (*range(10), 255)
            or not 0 < fault < 13 or cause >= len(EVIDENCE_CAUSES) or phase >= len(FEEDBACK_PHASES)
            or source > 2 or status > 3 or mask & ~ALL or off_mask & ~ALL
            or (ch == 255 and source) or (source == 0 and age != 0xffffffff)
            or (source and status == 0 and position > 4095)
            or (source == 2 and age == 0xffffffff)
            or (source and status != 0 and age != 0xffffffff)
            or any(x != 65535 and x > 4095 for x in (target, commanded, low, high))
            or ((low == 65535) != (high == 65535)) or low > high
            or size not in (0, 1, 2) or (addr == 255) != (size == 0)
            or not 0 < pause < follow or not stall or not deadline or not step_limit):
        raise ValueError("invalid fault evidence")
    name = EVIDENCE_CAUSES[cause]
    if ((1 <= cause <= 4 and (FAULTS[fault] != "following" or ch == 255 or
                              source == 0 or status != 0 or commanded == 65535))
            or (cause == 4 and (source != 2 or lag < stall or lag == 0xffffffff))
            or (cause in (5,6,7,8) and FAULTS[fault] != name)
            or (cause == 9 and FAULTS[fault] not in ("timeout", "feedback"))
            or (cause == 10 and FAULTS[fault] != "not_stationary")
            or (cause >= 11 and FAULTS[fault] != "register")):
        raise ValueError("inconsistent fault evidence")
    def deg(raw):
        return (raw-2048)*360/4096 if raw <= 4095 else None
    measurement = None
    if source and status == 0:
        measurement = dict(position_raw=position, position_deg=deg(position), goal_raw=goal,
                           goal_deg=deg(goal), speed_raw=speed, load_raw=load,
                           current_raw=current, current_a=round(current*.0065,4),
                           voltage_v=dv/10, temperature_c=temp, torque=torque,
                           servo_status=servo_status, moving=moving, torque_limit_raw=limit,
                           acceleration_raw=acc, setting_speed_raw=setting_speed)
    error_raw = position-commanded if measurement is not None and commanded <= 4095 else None
    if cause in (1, 2, 3, 4):
        mismatch, hard = goal != commanded, abs(error_raw) > follow
        if ((cause == 1 and (not mismatch or hard)) or (cause == 2 and (mismatch or not hard))
                or (cause == 3 and not (mismatch and hard))
                or (cause == 4 and (mismatch or hard or abs(error_raw) <= pause))):
            raise ValueError("inconsistent following evidence")
    return dict(event="fault_evidence", boot_id=boot, seq=seq, event_id=event,
                request_id=request, detected_uptime_ms=at, fault=FAULTS[fault], cause=name,
                channel=None if ch==255 else ch, servo_id=None if ch==255 else v19.NODES[ch][0],
                joint=None if ch==255 else v19.NODES[ch][3], phase=FEEDBACK_PHASES[phase],
                measurement_source=("none","trigger_reply","cached_reply")[source],
                probe_status=v19.STATUSES[status] if source else None,
                device_error=error if source else None,
                sample_age_ms=None if age==0xffffffff else age,
                lag_ms=None if lag==0xffffffff else lag, value_raw=value,
                selected_mask=mask, off_required_mask=off_mask, action="torque_off",
                target_raw=None if target==65535 else target, target_deg=deg(target),
                commanded_raw=None if commanded==65535 else commanded, commanded_deg=deg(commanded),
                error_raw=error_raw, error_deg=None if error_raw is None else error_raw*360/4096,
                measurement=measurement, register=None if addr==255 else dict(address=addr, size=size, expected_raw=expected),
                threshold=dict(follow_counts=follow, pause_counts=pause, stall_ms=stall, deadline_ms=deadline, step_counts=step_limit,
                               range_low_raw=None if low==65535 else low, range_high_raw=None if high==65535 else high))


def decode_servo_config(payload):
    version, boot, session, uptime, ch, status, error, raw = CONFIG_STRUCT.unpack(payload)
    if (version != VERSION or ch >= 10 or status > 3 or
            (status == 2) != bool(error) or (status != 0 and any(raw))):
        raise ValueError("invalid servo config")
    def word(addr):
        return int.from_bytes(raw[addr-9:addr-7], "little")
    def byte(addr):
        return raw[addr-9]
    # Preserve uninterpreted bytes even where a firmware/manual variant may
    # assign a different semantic meaning. No assumption about gain scaling.
    settings = dict(min_position_raw=word(9), max_position_raw=word(11),
                    max_temp_raw=byte(13), max_voltage_raw=byte(14),
                    min_voltage_raw=byte(15), max_torque_raw=word(16),
                    phase_raw=byte(18), unload_condition_raw=byte(19),
                    led_condition_raw=byte(20), position_p_raw=byte(21),
                    position_d_raw=byte(22), position_i_raw=byte(23),
                    startup_force_raw=byte(24), integral_limit_raw=byte(25),
                    cw_deadband_raw=byte(26), ccw_deadband_raw=byte(27),
                    protection_current_raw=word(28), resolution_raw=byte(30),
                    offset_raw=word(31), mode_raw=byte(33),
                    overload_hold_raw=byte(34), overload_time_raw=byte(35),
                    overload_threshold_raw=byte(36), speed_p_raw=byte(37),
                    current_protection_time_raw=byte(38), speed_i_raw=byte(39)) if status == 0 else None
    return dict(boot_id=boot, session=session, acquired_uptime_ms=uptime,
                channel=ch, servo_id=v19.NODES[ch][0],
                status=("ok","timeout","device_error","invalid_reply")[status],
                error=error, register_start=9, registers=list(raw) if status == 0 else None,
                settings=settings)


def decode_tracking(payload):
    version, boot, seq, valid, paused, *rest = TRACKING_STRUCT.unpack(payload)
    goals, ages = rest[:10], rest[10:20]
    event, ch, fault_valid, fault_goal = rest[20:]
    if (version != VERSION or (valid | paused) & ~ALL or
            any(g and not valid & (1 << i) for i,g in enumerate(goals)) or
            any(a and not paused & (1 << i) for i,a in enumerate(ages)) or
            ch not in (*range(10),255) or fault_valid > 1 or
            (not event and (ch != 255 or fault_valid or fault_goal)) or
            (fault_valid and ch == 255)):
        raise ValueError("invalid tracking diagnostics")
    return dict(boot_id=boot, seq=seq, valid_mask=valid, paused_mask=paused,
                goals67=goals, lag_ages_ms=ages, fault_event_id=event or None,
                fault_channel=None if ch == 255 else ch,
                fault_internal_goal_raw=fault_goal if fault_valid else None)


def tracking_rows(diag, sample):
    """Enrich only the matching snapshot, without changing control/freshness."""
    drive = sample["drive"]
    if (diag["paused_mask"] & ~drive["mask"] or
            (diag["fault_event_id"] is not None and
             (drive["mode"] != "fault" or drive["fault_ch"] != diag["fault_channel"]))):
        raise ValueError("inconsistent tracking state")
    rows = []
    for ch, node in enumerate(sample["nodes"][:10]):
        valid = bool(diag["valid_mask"] & (1 << ch))
        if valid != (node["status"] == "ok"):
            raise ValueError("inconsistent tracking sample")
        if not valid:
            continue
        pos, goal, internal = node["raw"], node["goal_raw"], diag["goals67"][ch]
        # ± values are raw sign, not physical torque or normalized PWM.
        error = goal-pos if 0 <= goal <= 4095 else None
        inner_error = internal-pos if 0 <= internal <= 4095 else None
        rows.append(dict(channel=ch, servo_id=node["id"], position_raw=pos,
                         final_target_raw=drive["targets"][ch],
                         goal_raw=goal, internal_goal_raw=internal,
                         position_error_raw=error, position_error_deg=None if error is None else error*360/4096,
                         internal_error_raw=inner_error,
                         current_raw=node["current_raw"], current_A=node["amp"],
                         speed_raw=node["speed_raw"], load_raw=node["load_raw"],
                         load_magnitude_raw=node["load_raw"] & 0x3ff if node["load_raw"] <= 0x7ff else None,
                         load_direction_bit=(node["load_raw"] >> 10) & 1 if node["load_raw"] <= 0x7ff else None,
                         torque=node["torque"], voltage_V=node["volt"],
                         paused=bool(diag["paused_mask"] & (1 << ch)),
                         lag_ms=diag["lag_ages_ms"][ch]))
    return rows
