"""Shared simulation-only protocol. All times are monotonic, in ns."""
import ipaddress
from hub_link import MODEL, joint_names, valid_target

NS = "/sim-sync"
MAX_AGE = 500_000_000
NAMES = joint_names()
ACTIONS = ("preview", "follow", "align", "reset")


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
    base = packet["base"]
    _, x, y, _ = base["orientation_wxyz"]
    return base["position_m"][2] < .45 or 1 - 2*(x*x + y*y) < .5


def valid_command(msg, revision, now):
    return (isinstance(msg, dict) and msg.get("op") == "sim_sync"
            and msg.get("model") == MODEL and msg.get("names") == NAMES
            and msg.get("action") in ACTIONS and msg.get("revision") == revision
            and type(msg.get("sent_ns")) is int and 0 <= now - msg["sent_ns"] <= MAX_AGE
            and valid_pose(msg.get("deg")))
