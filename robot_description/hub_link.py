"""Ver_002 manual playback. Logical channels are not RS485 IDs."""
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

_REPO = Path(__file__).resolve().parents[1]
_CONFIG = json.loads((_REPO / "config/ver002_model.json").read_text(encoding="utf-8"))
MODEL = _CONFIG["model_id"]
SOURCE = _REPO / _CONFIG["urdf"]
ROOT = SOURCE.parent.parent
PACKAGE = ROOT.name
NEUTRAL_DEG = 0.0

# Socket.IO（Hub）と、Isaac プロセスとの TCP。実機の :8794 とは分ける。
HUB_PORT = 8795
ISAAC_TCP_PORT = 8796
ISAAC_TCP_HOST = "127.0.0.1"

JOINTS: tuple[tuple[str, str], ...] = (
    ("right_hip_roll", "右 股ロール"),
    ("right_hip_pitch", "右 股ピッチ"),
    ("right_knee_pitch", "右 ひざ"),
    ("right_ankle_pitch", "右 かかとピッチ"),
    ("right_ankle_roll", "右 かかとロール"),
    ("left_hip_roll", "左 股ロール"),
    ("left_hip_pitch", "左 股ピッチ"),
    ("left_knee_pitch", "左 ひざ"),
    ("left_ankle_pitch", "左 かかとピッチ"),
    ("left_ankle_roll", "左 かかとロール"),
)

JOINT_COUNT = len(JOINTS)
RIGHT_COUNT = 5

def joint_names() -> list[str]:
    return [name for name, _ in JOINTS]


def read_limits(root):
    joints = root.findall("joint")
    by_name = {j.get("name"): j for j in joints}
    if len(joints) != JOINT_COUNT or set(by_name) != set(joint_names()):
        raise ValueError(f"Unexpected {MODEL} joints")
    result = []
    for name in joint_names():
        joint = by_name[name]
        limits = joint.findall("limit")
        if joint.get("type") != "revolute" or len(limits) != 1:
            raise ValueError(f"Missing revolute limit: {name}")
        lo, hi = (float(limits[0].get(k, "nan")) for k in ("lower", "upper"))
        if not (math.isfinite(lo) and math.isfinite(hi) and lo <= 0 <= hi and lo < hi):
            raise ValueError(f"Invalid limits: {name}")
        # Exporter rounds radians to six decimals. Restore whole-degree endpoints.
        def degrees(value):
            deg = math.degrees(value)
            return round(deg) if abs(deg - round(deg)) < 0.00003 else deg
        result.append((degrees(lo), degrees(hi)))
    return tuple(result)


LIMITS = read_limits(ET.parse(SOURCE).getroot())


def valid_target(ch, deg):
    if type(ch) is not int or not 0 <= ch < JOINT_COUNT:
        return False
    lo, hi = LIMITS[ch]
    return type(deg) in (int, float) and lo <= deg <= hi


def joint_deg_to_rad(ch, deg):
    if not valid_target(ch, deg):
        raise ValueError((ch, deg))
    return math.radians(deg)


def joint_rad_to_deg(ch, rad):
    # Feedback can overshoot the target. Do not hide that by clipping it.
    return math.degrees(rad)
