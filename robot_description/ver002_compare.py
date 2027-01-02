"""Ver_002 comparison wire format. No Kit, USB or control dependencies."""
import math

from hub_link import MODEL, joint_names

SCHEMA = "ver002_compare_v1"
EVENT = "sim/compare/v1"
IDS = (11, 12, 13, 14, 15, 21, 22, 23, 24, 25)
SIDES = ("left", "right")
NAMES = tuple(joint_names())


def number(value):
    if value is None:
        return None
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("Expected a finite measurement or null")
    return value


def joint(ch, actual_deg, goal_deg, *, target_deg=None, speed_deg_s=None, torque_nm=None):
    return dict(ch=ch, id=IDS[ch], name=NAMES[ch], actual_deg=number(actual_deg),
                goal_deg=number(goal_deg), target_deg=number(target_deg),
                speed_deg_s=number(speed_deg_s), torque_nm=number(torque_nm))


def foot(force_n=None, cop_world_m=None, contact=None):
    return dict(normal_n=number(force_n), cop_world_m=cop_world_m, contact=contact)


def frame(source, seq, measured_ns, received_ns, joints, feet, **extra):
    if source not in ("real", "sim") or [j["id"] for j in joints] != list(IDS):
        raise ValueError("Invalid source or joint order")
    if set(feet) != set(SIDES):
        raise ValueError("Expected left and right feet")
    for stamp in (seq, measured_ns, received_ns):
        if type(stamp) is not int or stamp < 0:
            raise ValueError("Invalid sample sequence or timestamp")
    loads = [feet[s]["normal_n"] for s in SIDES]
    total = None if None in loads else sum(loads)
    return dict(schema=SCHEMA, model=MODEL, source=source, seq=seq,
                measured_ns=measured_ns, received_ns=received_ns,
                joints=joints, feet=feet, total_normal_n=total,
                left_fraction=loads[0] / total if total else None, **extra)


def from_take(data, received_ns, *, model):
    """Adapt a ver002_take_v1 telemetry row's data (not the m5 compatibility frame)."""
    if model != MODEL:
        raise ValueError("Model mismatch")
    joints = []
    for ch, (node, expected) in enumerate(zip(data["joints"], IDS, strict=True)):
        if node["id"] != expected or node["ch"] != ch:
            raise ValueError("Servo ID/channel mismatch")
        ok = node["status"] == "ok" and node["error"] == 0
        j = joint(ch, node["actual_deg"] if ok else None,
                  node["goal_deg"] if ok and node["torque"] == 1 else None,
                  target_deg=node["target_deg"])
        j.update(status=node["status"], error=node["error"])
        joints.append(j)
    by_id = {f["id"]: f for f in data["feet"]}
    if len(data["feet"]) != 2 or set(by_id) != {19, 29}:
        raise ValueError("Foot ID mismatch")
    feet = {}
    for side, node_id in zip(SIDES, (29, 19)):
        f = by_id[node_id]
        grams = f["foot_grams"]
        valid = (f["status"] == "ok" and f["error"] == 0 and f["foot_saturated_mask"] == 0
                 and isinstance(grams, list) and len(grams) == 4
                 and all(number(v) is not None and v >= 0 for v in grams))
        feet[side] = foot(sum(grams) * 0.00980665 if valid else None)
        feet[side].update(status=f["status"], saturated_mask=f["foot_saturated_mask"])
    return frame("real", data["seq"], data["uptime_ms"] * 1_000_000, received_ns,
                 joints, feet, clock="cores3_uptime", unsupported=[
                     "speed_deg_s", "torque_nm", "cop_world_m", "contact", "base", "com_world_m"])


def valid_corner_loads(foot_data):
    """Optional display field. Old/invalid extensions never affect Sim control."""
    keys = {"top_left", "top_right", "bottom_left", "bottom_right"}
    try:
        corners = foot_data.get("corner_normal_n")
        load = number(foot_data["normal_n"])
        if load is None or not isinstance(corners, dict) or set(corners) != keys:
            return None
        if any(number(v) is None or v < 0 for v in corners.values()):
            return None
        if not math.isclose(sum(corners.values()), load, rel_tol=1e-5, abs_tol=1e-6):
            return None
        return corners
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def valid_sim(data, revision):
    """Reject mixed revisions, incomplete layouts and non-JSON numeric values."""
    import json
    try:
        if (not isinstance(data, dict) or data["schema"] != SCHEMA or data["model"] != MODEL
                or data["source"] != "sim" or data["clock"] != "physx"
                or type(revision) is not int or data["revision"] != revision
                or set(data["feet"]) != set(SIDES) or data["config"]["base"] != "free"):
            return False
        for k in ("seq", "measured_ns", "received_ns"):
            if type(data[k]) is not int or data[k] < 0:
                return False
        for i, (j, expected) in enumerate(zip(data["joints"], IDS, strict=True)):
            if (j["id"], j["ch"], j["name"]) != (expected, i, NAMES[i]):
                return False
            if number(j["actual_deg"]) is None or number(j["goal_deg"]) is None:
                return False
            number(j["speed_deg_s"])
            number(j["torque_nm"])
        base = data["base"]
        for key, size in (("position_m", 3), ("orientation_wxyz", 4),
                          ("linear_m_s", 3), ("angular_rad_s", 3)):
            if len(base[key]) != size or any(number(v) is None for v in base[key]):
                return False
        if len(data["com_world_m"]) != 3 or any(number(v) is None for v in data["com_world_m"]):
            return False
        for side in SIDES:
            f = data["feet"][side]
            load = number(f["normal_n"])
            cop = f["cop_world_m"]
            if load is not None and load < 0:
                return False
            if f["contact"] is not (None if load is None else load > 0):
                return False
            if cop is not None and (not load or len(cop) != 3 or any(number(v) is None for v in cop)):
                return False
        json.dumps(data, allow_nan=False)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return True
