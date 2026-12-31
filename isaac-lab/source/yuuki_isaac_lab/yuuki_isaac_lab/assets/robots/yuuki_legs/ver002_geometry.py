"""Ver_002 の CAD 出力を変更せず、Isaac 用の形状と足裏座標を用意する。

標準ライブラリだけで実行可能。全関節 0 の順運動学と衝突 STL を正本にする。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import struct
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

FOOT_NAMES = ("L_Foot", "R_Foot")
JOINT_NAMES = tuple(
    f"{side}_{kind}"
    for side in ("right", "left")
    for kind in ("hip_roll", "hip_pitch", "knee_pitch", "ankle_pitch", "ankle_roll")
)
EFFORT_NM = 4.9
VELOCITY_RAD_S = 6.3
REPO_ROOT = Path(__file__).resolve().parents[7]
_CONFIG = json.loads((REPO_ROOT / "config/ver002_model.json").read_text(encoding="utf-8"))
MODEL = _CONFIG["model_id"]
EXPERIMENT_NAME = _CONFIG["experiment_name"]
EXPECTED_MASS_KG = _CONFIG["expected_mass_kg"]
SOURCE_URDF = REPO_ROOT / _CONFIG["urdf"]
DESCRIPTION = SOURCE_URDF.parent.parent
PACKAGE_NAME = DESCRIPTION.name
CACHE_DIR = REPO_ROOT / "isaac-lab" / "outputs" / "ver002_asset" / MODEL

Vec = tuple[float, float, float]
Mat = tuple[Vec, Vec, Vec]
IDENTITY: Mat = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))


def _vec(value: str) -> Vec:
    return tuple(map(float, value.split()))


def _apply(r: Mat, v: Vec) -> Vec:
    return tuple(sum(a*b for a, b in zip(row, v)) for row in r)


def _transpose(r: Mat) -> Mat:
    return tuple(zip(*r))


def _mul(a: Mat, b: Mat) -> Mat:
    return tuple(_apply(_transpose(b), row) for row in a)


def _add(a: Vec, b: Vec) -> Vec:
    return tuple(x+y for x, y in zip(a, b))


def _sub(a: Vec, b: Vec) -> Vec:
    return tuple(x-y for x, y in zip(a, b))


def _pose(origin: ET.Element | None) -> tuple[Mat, Vec]:
    if origin is None:
        return IDENTITY, (0., 0., 0.)
    r, p, y = _vec(origin.get("rpy", "0 0 0"))
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    rot = ((cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr),
           (sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr),
           (-sp, cp*sr, cp*cr))
    return rot, _vec(origin.get("xyz", "0 0 0"))


def zero_poses(robot: ET.Element) -> dict[str, tuple[Mat, Vec]]:
    """URDF のリンクフレーム（全関節 0、base_link が原点）。"""
    poses = {"base_link": (IDENTITY, (0., 0., 0.))}
    pending = list(robot.findall("joint"))
    while pending:
        count = len(pending)
        for joint in pending[:]:
            parent = joint.find("parent").get("link")
            if parent not in poses:
                continue
            child = joint.find("child").get("link")
            if child in poses:
                raise ValueError(f"duplicate link parent: {child}")
            pr, pt = poses[parent]
            r, t = _pose(joint.find("origin"))
            poses[child] = (_mul(pr, r), _add(pt, _apply(pr, t)))
            pending.remove(joint)
        if count == len(pending):
            raise ValueError("Ver_002 joint tree is disconnected")
    if set(poses) != {link.get("name") for link in robot.findall("link")}:
        raise ValueError("Ver_002 contains disconnected links")
    return poses


def _mesh_path(mesh: ET.Element, description: Path) -> Path:
    uri = mesh.get("filename", "")
    prefix = f"package://{PACKAGE_NAME}/"
    if not uri.startswith(prefix):
        raise ValueError(f"Unexpected Ver_002 mesh URI: {uri}")
    path = (description / uri[len(prefix):]).resolve()
    if not path.is_relative_to(description.resolve()):
        raise ValueError(f"Mesh outside description: {uri}")
    return path


def _binary_stl_points(path: Path) -> list[Vec]:
    data = path.read_bytes()
    if len(data) < 84:
        raise ValueError(f"Invalid STL: {path}")
    count = struct.unpack_from("<I", data, 80)[0]
    if count == 0 or len(data) != 84 + count*50:
        raise ValueError(f"Expected binary STL: {path}")
    points = []
    for index in range(count):
        row = struct.unpack_from("<12fH", data, 84 + index*50)
        points.extend((row[3:6], row[6:9], row[9:12]))
    return points


def _link_collision_points(link: ET.Element, description: Path) -> list[Vec]:
    points = []
    for collision in link.findall("collision"):
        mesh = collision.find("geometry/mesh")
        if mesh is None:
            raise ValueError("Expected exported STL collision mesh")
        scale = _vec(mesh.get("scale", "1 1 1"))
        r, t = _pose(collision.find("origin"))
        for point in _binary_stl_points(_mesh_path(mesh, description)):
            points.append(_add(t, _apply(r, tuple(a*b for a, b in zip(point, scale)))))
    if not points:
        raise ValueError(f"No collision vertices in {link.get('name')}")
    return points


@dataclass(frozen=True)
class Geometry:
    # (center, forward, left, up), in each foot link frame; in L/R order.
    foot_frames: tuple[tuple[Vec, Vec, Vec, Vec], ...]
    mass_kg: float
    sole_below_origin_m: float
    plate_length_m: float
    plate_width_m: float
    feet_gap_m: float
    root_shift_m: Vec
    joint_limits: tuple[tuple[str, float, float], ...]


def measure(robot: ET.Element, description: Path) -> Geometry:
    poses = zero_poses(robot)
    links = {link.get("name"): link for link in robot.findall("link")}
    joints = {joint.get("name"): joint for joint in robot.findall("joint")}
    if (
        len(robot.findall("joint")) != 10
        or set(joints) != set(JOINT_NAMES)
        or len(links) != 11
        or len(robot.findall("link")) != 11
    ):
        raise ValueError("Expected Ver_002 11 links / 10 joints")
    masses = []
    for name, link in links.items():
        nodes = link.findall("inertial/mass")
        mass = float(nodes[0].get("value", "nan")) if len(nodes) == 1 else math.nan
        if not math.isfinite(mass) or mass <= 0:
            raise ValueError(f"{MODEL}: expected one positive mass for {name}")
        masses.append(mass)
    mass_kg = math.fsum(masses)
    if not math.isclose(mass_kg, EXPECTED_MASS_KG, abs_tol=0.001):
        raise ValueError(f"{MODEL}: expected {EXPECTED_MASS_KG} kg, got {mass_kg} kg")
    limits = {}
    for name, joint in joints.items():
        limit = joint.find("limit")
        if joint.get("type") != "revolute" or limit is None or len(joint.findall("limit")) != 1:
            raise ValueError(f"Missing revolute limits: {name}")
        lower, upper = float(limit.get("lower", "nan")), float(limit.get("upper", "nan"))
        limits[name] = (lower, upper)
        if (
            not (math.isfinite(lower) and math.isfinite(upper) and lower <= 0 <= upper and lower < upper)
            or not math.isclose(float(limit.get("effort")), EFFORT_NM)
            or not math.isclose(float(limit.get("velocity")), VELOCITY_RAD_S)
        ):
            raise ValueError(f"Unexpected Ver_002 limits: {name}")
        # Fusion BipedAssembly2, zero pose in pelvis coordinates (+X forward, +Y left).
        # Compare physical axes after composing parent rotations, not local URDF xyz.
        expected = (0., 1., 0.)
        if name.endswith("roll"):
            expected = (1. if name.startswith("left") else -1., 0., 0.)
        axis = _apply(poses[joint.find("child").get("link")][0], _vec(joint.find("axis").get("xyz")))
        if max(abs(a-b) for a,b in zip(axis,expected)) > 1e-5:
            raise ValueError(f"Unexpected Ver_002 rotation axis: {name}: {axis}")
    hip_l, hip_r = (poses[joints[f"{side}_hip_roll"].find("child").get("link")][1] for side in ("left","right"))
    if not (hip_l[1] > 0 > hip_r[1]) or abs(hip_l[1] + hip_r[1]) > 1e-5:
        raise ValueError("Expected centered Fusion pelvis, +Y left and -Y right")
    shift = (0., 0., 0.)
    frames, bounds, centers = [], [], []
    for name in FOOT_NAMES:
        rot, pos = poses[name]
        pts = [_add(pos, _apply(rot, pt)) for pt in _link_collision_points(links[name], description)]
        low = tuple(min(p[i] for p in pts) for i in range(3))
        high = tuple(max(p[i] for p in pts) for i in range(3))
        center = ((low[0]+high[0])/2, (low[1]+high[1])/2, low[2])
        inverse = _transpose(rot)
        frames.append((_apply(inverse, _sub(center, pos)), _apply(inverse, (1.,0.,0.)),
                       _apply(inverse, (0.,1.,0.)), _apply(inverse, (0.,0.,1.))))
        bounds.append((low, high))
        centers.append(center)
    lengths = [hi[0]-lo[0] for lo,hi in bounds]
    widths = [hi[1]-lo[1] for lo,hi in bounds]
    heights = [lo[2] for lo,hi in bounds]
    gap = centers[0][1]-centers[1][1]
    # 現行 DF9 の位置と報酬はこの足板寸法を仮定する。異なるモデルなら黙って流用しない。
    if max(abs(length-.300) for length in lengths) > 1e-4 or max(abs(width-.170) for width in widths) > 1e-4:
        raise ValueError("Ver_002 sole dimensions changed; update pressure/reward geometry")
    if abs(heights[0]-heights[1]) > 1e-4 or abs(gap-.210) > 1e-4:
        raise ValueError("Ver_002 zero stance is not level with 40 mm clearance")
    return Geometry(tuple(frames), mass_kg, -min(heights), lengths[0], widths[0], gap, shift,
                    tuple((name, *limits[name]) for name in JOINT_NAMES))


@dataclass(frozen=True)
class PreparedAsset:
    urdf: Path
    usd_dir: Path
    geometry: Geometry
    missing_visuals: tuple[str, ...]


def prepare_asset(description: Path = DESCRIPTION, cache_dir: Path = CACHE_DIR) -> PreparedAsset:
    """原本は変更しない。Fusion の原点と回転軸を保った派生 URDF を生成する。

    DAE は Git 管理外。無いメッシュのみ同じ姿勢・スケールの衝突 STL で表示する。
    """
    source = description / "urdf" / SOURCE_URDF.name
    robot = ET.parse(source).getroot()
    geometry = measure(robot, description)
    missing = []
    fingerprint = hashlib.sha256()
    for link in robot.findall("link"):
        for collision in link.findall("collision"):
            mesh = collision.find("geometry/mesh")
            path = _mesh_path(mesh, description)
            fingerprint.update(path.read_bytes())
        for index, visual in enumerate(link.findall("visual")):
            # Give the imported visual its own leaf name, distinct from the body.
            visual.set("name", f"visual_{link.get('name')}_{index}")
            mesh = visual.find("geometry/mesh")
            path = _mesh_path(mesh, description)
            if path.is_file() and path.stat().st_size:
                stat = path.stat()
                fingerprint.update(f"{path}:{stat.st_size}:{stat.st_mtime_ns}".encode())
                continue
            collision = link.find("collision")
            if len(link.findall("collision")) != 1:
                raise ValueError(f"Cannot substitute visual for {link.get('name')}")
            missing.append(link.get("name"))
            for tag in ("origin", "geometry"):
                element = visual.find(tag)
                if element is not None:
                    visual.remove(element)
                visual.append(copy.deepcopy(collision.find(tag)))
    # ROS2 制御はシミュレータ側のアクチュエータ設定に任せる。
    for control in robot.findall("ros2_control"):
        robot.remove(control)
    data = ET.tostring(robot, encoding="utf-8", xml_declaration=True)
    fingerprint.update(data)
    asset_dir = cache_dir / fingerprint.hexdigest()
    asset_dir.mkdir(parents=True, exist_ok=True)
    output = asset_dir / SOURCE_URDF.name
    if not output.exists() or output.read_bytes() != data:
        with tempfile.NamedTemporaryFile(dir=asset_dir, delete=False) as handle:
            handle.write(data)
            tmp = Path(handle.name)
        try:
            os.replace(tmp, output)
        finally:
            tmp.unlink(missing_ok=True)
    return PreparedAsset(output, asset_dir / "usd", geometry, tuple(missing))


def command_limits(geometry: Geometry, path: Path = REPO_ROOT / "config/ver002_joint_limits.json"):
    """Validate hardware command targets, keeping URDF joint stops independent."""
    specs = json.loads(path.read_text(encoding="utf-8"))
    if tuple(name for name, _, _ in geometry.joint_limits) != JOINT_NAMES:
        raise ValueError("Ver_002 joint order changed")
    limits = {}
    for name, lower, upper in geometry.joint_limits:
        kind = name.split("_", 1)[1]
        bounds = specs.get(kind, {}).get("command")
        if not isinstance(bounds, list) or len(bounds) != 2 or not all(
            type(v) in (int, float) and math.isfinite(v) for v in bounds
        ):
            raise ValueError(f"{name}: invalid command limits {bounds}")
        lo, hi = map(math.radians, bounds)
        # Fusion rounds URDF radians to six decimal places (notably knee zero).
        if not (lower - 1e-6 <= lo <= 0 <= hi <= upper + 1e-6 and lo < hi):
            raise ValueError(f"{name}: command limits {bounds} incompatible with URDF")
        limits[name] = (max(lo, lower), min(hi, upper))
    return limits
