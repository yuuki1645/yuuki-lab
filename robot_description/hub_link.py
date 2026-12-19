"""PR1_centered manual playback. Logical channels are not RS485 IDs."""
import math

MODEL = "PR1_centered"
NEUTRAL_DEG = 0.0
LIMITS = ((-20, 45), (-110, 30), (0, 130), (-20, 90), (-30, 20)) * 2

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
