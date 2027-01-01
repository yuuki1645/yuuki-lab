"""Shared simulation-only protocol. All times are monotonic, in ns."""
import ipaddress
import math
import time
from hub_link import MODEL, joint_names, valid_target

NS = "/sim-sync"
MAX_AGE = 500_000_000
NAMES = joint_names()
MEASURED = ("preview", "align")
PRESETS = {"reset": (0.,) * 10, "crouch": (0., -12., 24., -12., 0.) * 2}
ACTIONS = (*MEASURED, "follow", *PRESETS)
LEVEL = (1., 0., 0., 0.)


def sync_now_ns():
    """Main PC clock shared by Kit and bridge (Windows QPC even on Python 3.12).

    The USB host keeps its own recording clock and estimates the offset to this one.
    """
    return time.perf_counter_ns()


def expiry_detail(msg, now, stage):
    """Keep signed age in ns. Negative means future, not slow delivery."""
    sent = msg.get("sent_ns")
    if type(sent) is not int:
        return {}
    return dict(age_ns=now - sent, limit_ns=MAX_AGE, stage=stage)


def valid_rotation(q):
    return (isinstance(q, (list, tuple)) and len(q) == 4
            and all(type(x) in (int, float) and -1.001 <= x <= 1.001 for x in q)
            and math.isclose(math.hypot(*q), 1., abs_tol=1e-5))


def lan_ip(value):
    addr = ipaddress.IPv4Address(str(value))
    if not any(addr in ipaddress.ip_network(n) for n in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.1/32")):
        raise ValueError("Use a private IPv4 address")
    return str(addr)


def valid_pose(values):
    return (isinstance(values, list) and len(values) == len(NAMES)
            and all(valid_target(i, v) for i, v in enumerate(values)))


def fallen(packet):
    # Upright body's Z axis projected onto world Z. Only a Sim comparison gate.
    if packet.get("pose_held") is True:
        return False
    base = packet["base"]
    _, x, y, _ = base["orientation_wxyz"]
    return base["position_m"][2] < .45 or 1 - 2*(x*x + y*y) < .5


def command_issue(msg, revision, now):
    if (not isinstance(msg, dict) or msg.get("op") != "sim_sync"
            or msg.get("model") != MODEL or msg.get("names") != NAMES
            or msg.get("action") not in ACTIONS or not valid_pose(msg.get("deg"))):
        return "schema"
    if msg.get("revision") != revision:
        return "session"
    if type(msg.get("sent_ns")) is not int or not 0 <= now - msg["sent_ns"] <= MAX_AGE:
        return "expired"
    if "command_id" in msg and msg["command_id"] != str(msg["sent_ns"]):
        return "schema"
    if msg["action"] in MEASURED and not valid_rotation(msg.get("orientation_wxyz", LEVEL)):
        return "imu"
    return None


def valid_command(msg, revision, now):
    return command_issue(msg, revision, now) is None
