"""Ver_002 kinematics and reset logic. All public poses use Hub order."""
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np

from centered_model import SOURCE, transform, mesh_path
from hub_link import JOINT_COUNT, LIMITS, MODEL, joint_names, valid_target

from ver002_sync import LEVEL, PRESETS

UPRIGHT = PRESETS["reset"]
CROUCH = PRESETS["crouch"]
SAVE_PATH = Path(__file__).parent / ".local" / "initial.json"


def checked(degrees):
    if not isinstance(degrees, (tuple, list)) or len(degrees) != JOINT_COUNT:
        raise ValueError("Expected ten angles")
    if not all(valid_target(i, v) for i, v in enumerate(degrees)):
        raise ValueError("Angle outside URDF limits")
    return tuple(degrees)


def capture(radians):
    if len(radians) != JOINT_COUNT or not all(map(math.isfinite, radians)):
        raise ValueError("Invalid measurement")
    # A drive can overshoot a limit by a fraction of a degree.
    return checked([min(hi, max(lo, math.degrees(a)))
                    for a, (lo, hi) in zip(radians, LIMITS)])


def save_pose(degrees, path=SAVE_PATH):
    data = dict(model=MODEL, names=joint_names(), deg=checked(degrees))
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def load_pose(path=SAVE_PATH):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("model") != MODEL or data.get("names") != joint_names():
        raise ValueError("Wrong model or joint order")
    return checked(data.get("deg"))


def rotation(axis, angle):
    x, y, z = axis / np.linalg.norm(axis)
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle)*skew + (1-math.cos(angle))*(skew @ skew)


class Geometry:
    def __init__(self):
        root = ET.parse(SOURCE).getroot()
        self.joints = []
        names = joint_names()
        self.limits = np.zeros(JOINT_COUNT)
        for j in root.findall("joint"):
            i = names.index(j.get("name"))
            self.limits[i] = float(j.find("limit").get("effort"))
            self.joints.append((i, j.find("parent").get("link"), j.find("child").get("link"),
                                transform(j), np.fromstring(j.find("axis").get("xyz"), sep=" ")))
        self.masses = {}
        self.vertices = {}
        for link in root.findall("link"):
            name = link.get("name")
            mass = float(link.find("inertial/mass").get("value"))
            self.masses[name] = mass, transform(link.find("inertial"))[:, 3]
            collision = link.find("collision")
            mesh = collision.find("geometry/mesh")
            faces = np.fromfile(mesh_path(mesh), dtype="V12,(3,3)<f4,V2", offset=84)
            points = faces["f1"].reshape(-1, 3) * np.fromstring(mesh.get("scale", "1 1 1"), sep=" ")
            mat = transform(collision)
            self.vertices[name] = np.unique(points, axis=0) @ mat[:3, :3].T + mat[:3, 3]
        self.mass = sum(m for m, _ in self.masses.values())
        # Sole axes: neutral robot +X forward, +Y left, +Z up.
        # Fusion exports mirrored foot link frames; derive the basis from the URDF.
        neutral, _ = self.frames([0.] * JOINT_COUNT)
        self.sole_local = {}
        for name in ("L_Foot", "R_Foot"):
            r = neutral[name][:3, :3]
            pts = self.vertices[name] @ r.T
            low = pts[pts[:, 2] <= pts[:, 2].min() + .002]
            center = (low.min(axis=0) + low.max(axis=0)) / 2
            center[2] = low[:, 2].min()
            sole = np.eye(4)
            sole[:3, :3] = r.T
            sole[:3, 3] = r.T @ center
            self.sole_local[name] = sole

    def sole_frames(self, frames):
        return [frames[name] @ self.sole_local[name] for name in ("L_Foot", "R_Foot")]

    def frames(self, angles, xyz=(0., 0., 0.), wxyz=(1., 0., 0., 0.)):
        base = np.eye(4)
        base[:3, 3] = xyz
        axis = np.asarray(wxyz[1:])
        n = np.linalg.norm(axis)
        if n > 1e-9:
            base[:3, :3] = rotation(axis, 2*math.atan2(n, wxyz[0]))
        frames = {"base_link": base}
        pivots = np.zeros((JOINT_COUNT, 3))
        # Fusion emits parents before their children.
        for i, parent, child, origin, axis in self.joints:
            mat = frames[parent] @ origin
            mat[:3, :3] = mat[:3, :3] @ rotation(axis, angles[i])
            frames[child] = mat
            pivots[i] = mat[:3, 3]
        return frames, pivots

    def com(self, frames):
        return sum(m * (frames[k] @ p)[:3] for k, (m, p) in self.masses.items()) / self.mass

    def height(self, degrees, wxyz=LEVEL):
        frames, _ = self.frames(np.radians(checked(degrees)), wxyz=wxyz)
        # Leave 2 mm above the floor, even for asymmetric captured poses.
        return 0.002 - min(np.min(self.vertices[k] @ f[2, :3] + f[2, 3]) for k, f in frames.items())


def reset_robot(robot, mapping, degrees, fixed, height, wxyz=LEVEL):
    pose = np.radians(checked(degrees))
    q = np.zeros((1, JOINT_COUNT), dtype=np.float32)
    for channel, dof in mapping.items():
        q[0, dof] = pose[channel]
    if not fixed:
        zero = np.zeros((1, 3), dtype=np.float32)
        robot.set_world_poses(positions=[[0., 0., float(height)]], orientations=[list(wxyz)])
        robot.set_velocities(linear_velocities=zero, angular_velocities=zero)
    robot.set_dof_positions(q)
    robot.set_dof_velocities(np.zeros_like(q))
    robot.set_dof_position_targets(q)
    return q[0].tolist()


def targets(msg, mapping, revision):
    if not isinstance(msg, dict) or msg.get("op") != "targets" or msg.get("model") != MODEL:
        return None
    if msg.get("names") != joint_names() or msg.get("revision") != revision:
        return None
    values = msg.get("rad")
    if not isinstance(values, list) or len(values) != JOINT_COUNT:
        return None
    result = [0.] * JOINT_COUNT
    for i, dof in mapping.items():
        a = values[i]
        lo, hi = LIMITS[i]
        if type(a) not in (int, float) or not math.radians(lo) <= a <= math.radians(hi):
            return None
        result[dof] = a
    return result
