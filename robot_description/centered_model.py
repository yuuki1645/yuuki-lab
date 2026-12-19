"""Read the exported model without changing it. No Kit dependencies."""
import hashlib
import math
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from hub_link import LIMITS, MODEL, joint_names

HERE = Path(__file__).resolve().parent
PACKAGE = "BipedAssembly2_description"
ROOT = HERE.parent / "fusion-urdf-export" / "Ver_002" / MODEL / PACKAGE
SOURCE = ROOT / "urdf" / "BipedAssembly2.urdf"
CLEARANCE = 0.20


def transform(node):
    origin = node.find("origin")
    mat = np.eye(4)
    if origin is None:
        return mat
    mat[:3, 3] = np.fromstring(origin.get("xyz", "0 0 0"), sep=" ")
    r, p, y = np.fromstring(origin.get("rpy", "0 0 0"), sep=" ")
    cr, cp, cy = np.cos([r, p, y])
    sr, sp, sy = np.sin([r, p, y])
    mat[:3, :3] = [
        [cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
        [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr],
        [-sp, cp*sr, cp*cr],
    ]
    return mat


def mesh_path(mesh):
    return ROOT / mesh.attrib["filename"].removeprefix(f"package://{PACKAGE}/")


def foot_bottom(root, foot):
    parents = {j.find("child").get("link"): j for j in root.findall("joint")}
    collision = root.find(f"link[@name='{foot}']/collision")
    pose = transform(collision)
    while foot != "base_link":
        joint = parents[foot]
        pose = transform(joint) @ pose
        foot = joint.find("parent").get("link")
    mesh = collision.find("geometry/mesh")
    data = mesh_path(mesh).read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    faces = np.frombuffer(data, dtype="V12,(3,3)<f4,V2", offset=84, count=count)
    vertices = faces["f1"].reshape(-1, 3) * np.fromstring(mesh.get("scale", "1 1 1"), sep=" ")
    return float(np.min(vertices @ pose[2, :3] + pose[2, 3]))


def prepare():
    root = ET.parse(SOURCE).getroot()
    limits = {j.get("name"): j.find("limit") for j in root.findall("joint")}
    if set(limits) != set(joint_names()):
        raise ValueError("Unexpected PR1_centered joints")
    for name, expected in zip(joint_names(), LIMITS):
        actual = [math.degrees(float(limits[name].get(k))) for k in ("lower", "upper")]
        if not np.allclose(actual, expected, atol=0.0001):
            raise ValueError(f"{name}: URDF limits changed {actual}")
    bottoms = [foot_bottom(root, side + "_Foot") for side in ("L", "R")]
    if abs(bottoms[0] - bottoms[1]) > 0.001 or not -1.5 < min(bottoms) < -0.3:
        raise ValueError(f"Check foot frames and mesh scale: {bottoms}")
    missing = []
    for link in root.findall("link"):
        visual = link.find("visual")
        if not mesh_path(visual.find("geometry/mesh")).is_file():
            missing.append(link.get("name"))
            collision = link.find("collision")
            visual.clear()
            visual.extend(list(collision))
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    digest = hashlib.sha256(xml)
    for mesh in root.iter("mesh"):
        digest.update(mesh_path(mesh).read_bytes())
    cache = HERE / ".usd_centered" / digest.hexdigest()[:16]
    cache.mkdir(parents=True, exist_ok=True)
    urdf = cache / SOURCE.name
    if not urdf.exists() or urdf.read_bytes() != xml:
        urdf.write_bytes(xml)
    print(f"{MODEL} soles={bottoms}, clearance={CLEARANCE} m, STL visuals={missing}")
    return urdf, cache / "usd", CLEARANCE - min(bottoms)
