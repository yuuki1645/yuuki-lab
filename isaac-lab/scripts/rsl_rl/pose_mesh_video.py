"""Lightweight, headless rendering of actual simulated link poses using CAD collision STL.

No simulation steps, RTX/Replicator, or artificial motion are involved.
"""
from __future__ import annotations

from pathlib import Path
import struct
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw


def rotation_xyzw(q):
    q = np.asarray(q, dtype=float)
    n = np.linalg.norm(q)
    if not np.isfinite(n) or n < 1e-8:
        raise ValueError("Invalid simulated link quaternion")
    x, y, z, w = q / n
    return np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)],
    ])


def origin_transform(origin):
    if origin is None:
        return np.eye(3), np.zeros(3)
    r, p, y = map(float, origin.get("rpy", "0 0 0").split())
    cr, sr = np.cos(r), np.sin(r)
    cp, sp = np.cos(p), np.sin(p)
    cy, sy = np.cos(y), np.sin(y)
    return np.array([
        [cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
        [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr],
        [-sp, cp*sr, cp*cr],
    ]), np.array(list(map(float, origin.get("xyz", "0 0 0").split())))


def stl_triangles(path):
    binary = Path(path).read_bytes()
    if len(binary) < 84:
        raise ValueError(f"Invalid STL: {path}")
    count = struct.unpack_from("<I", binary, 80)[0]
    if not count or len(binary) != 84 + count*50:
        raise ValueError(f"Expected binary STL: {path}")
    rows = np.frombuffer(binary, dtype=np.dtype([("normal", "<f4", (3,)),
                         ("tri", "<f4", (3, 3)), ("attr", "<u2")]), offset=84, count=count)
    return rows["tri"].astype(float)


def load_meshes(urdf, description):
    """Use the *prepared* URDF, including its corrected pelvis origin and scales."""
    description = Path(description).resolve()
    prefix = "package://BipedAssembly2_description/"
    root = ET.parse(urdf).getroot()
    materials = {}
    for material in root.findall("material"):
        color = material.find("color")
        if color is not None:
            materials[material.get("name")] = np.array(list(map(float, color.get("rgba").split()))[:3])*255
    result = {}
    for link in root.findall("link"):
        name = link.get("name")
        material = link.find("visual/material")
        color = materials.get(material.get("name") if material is not None else "", np.array([190,190,190]))
        parts = []
        for collision in link.findall("collision"):
            mesh = collision.find("geometry/mesh")
            uri = mesh.get("filename", "") if mesh is not None else ""
            if not uri.startswith(prefix):
                raise ValueError(f"Expected Ver_002 collision STL for {name}")
            path = (description / uri[len(prefix):]).resolve()
            if not path.is_relative_to(description):
                raise ValueError("Mesh path outside description")
            scale = np.array(list(map(float, mesh.get("scale", "1 1 1").split())))
            rotation, translation = origin_transform(collision.find("origin"))
            parts.append((stl_triangles(path)*scale) @ rotation.T + translation)
        if not parts:
            raise ValueError(f"No collision mesh for {name}")
        result[name] = (np.concatenate(parts), color)
    if len(result) != 11 or "base_link" not in result:
        raise ValueError("Expected Ver_002 11 link meshes")
    return result


class MeshRenderer:
    """Orthographic camera follows the pelvis horizontally; ground stays in world coordinates."""
    width, height = 640, 480

    def __init__(self, meshes):
        self.meshes = meshes
        view = np.array([1.7, -1.6, 0.95])
        self.view = view/np.linalg.norm(view)
        self.right = np.cross([0., 0., 1.], self.view)
        self.right /= np.linalg.norm(self.right)
        self.up = np.cross(self.view, self.right)
        self.scale = 385.
        self.light = np.array([0.3, -0.5, 0.8])
        self.light /= np.linalg.norm(self.light)

    def render(self, poses):
        if set(poses) != set(self.meshes):
            raise ValueError("Simulation body names do not match the Ver_002 mesh set")
        root = np.asarray(poses["base_link"][0], dtype=float)
        if root.shape != (3,) or not np.isfinite(root).all():
            raise ValueError("Invalid simulated base pose")
        target = np.array([root[0], root[1], 0.36])

        def project(vertices):
            delta = vertices - target
            return np.stack((320 + self.scale*(delta @ self.right),
                             243 - self.scale*(delta @ self.up)), axis=-1)

        im = Image.new("RGB", (self.width, self.height), (37, 48, 63))
        draw = ImageDraw.Draw(im)
        gx, gy = np.floor(root[:2]*5)/5
        span = 1.6
        for n in range(-8, 9):
            for a, b in (
                ([gx+n*.2, gy-span, 0.], [gx+n*.2, gy+span, 0.]),
                ([gx-span, gy+n*.2, 0.], [gx+span, gy+n*.2, 0.]),
            ):
                pix = project(np.array([a,b]))
                draw.line([tuple(p) for p in pix], fill=(82, 99, 117), width=1)
        faces, colors = [], []
        for name, (triangles, color) in self.meshes.items():
            pos, quat = poses[name]
            pos = np.asarray(pos, dtype=float)
            if pos.shape != (3,) or not np.isfinite(pos).all():
                raise ValueError(f"Invalid link position: {name}")
            world = triangles @ rotation_xyzw(quat).T + pos
            normals = np.cross(world[:,1]-world[:,0], world[:,2]-world[:,0])
            length = np.linalg.norm(normals, axis=1)
            shade = 0.48 + 0.52*np.abs((normals @ self.light)/np.maximum(length, 1e-12))
            faces.append(world)
            colors.append(np.clip(shade[:,None]*color, 0, 255).astype(np.uint8))
        faces = np.concatenate(faces)
        colors = np.concatenate(colors)
        pixels = project(faces)
        # Farther polygons first; low-poly convex CAD collision parts.
        depth = faces.mean(axis=1) @ self.view
        for i in np.argsort(depth):
            draw.polygon([tuple(p) for p in pixels[i]], fill=tuple(map(int, colors[i])))
        draw.rectangle((0,0,640,32), fill=(23,32,44))
        draw.text((12,10), "VER_002  |  ENV 0  |  SIMULATED LINK POSES / CAD", fill=(232,237,243))
        draw.text((12,452), f"Base x={root[0]:.2f} m   y={root[1]:.2f} m   z={root[2]:.2f} m", fill=(232,237,243))
        return np.asarray(im, dtype=np.uint8)


class PoseMeshCamera:
    def __init__(self, env):
        from yuuki_isaac_lab.assets.robots.yuuki_legs.ver002_geometry import DESCRIPTION
        self.robot = env.scene["robot"]
        self.origin = env.scene.env_origins[0].detach().cpu().numpy()
        meshes = load_meshes(env.cfg.scene.robot.spawn.asset_path, DESCRIPTION)
        names = list(self.robot.body_names)
        if not set(meshes).issubset(names):
            raise RuntimeError(f"Missing body poses: {sorted(set(meshes) - set(names))}")
        self.names = list(meshes)
        self.indices = [names.index(name) for name in self.names]
        self.renderer = MeshRenderer(meshes)

    def render(self):
        # Isaac Lab 3 returns xyzw quaternions and link frame (not COM) transforms.
        positions = self.robot.data.body_link_pos_w.torch[0, self.indices, :].detach().cpu().numpy()
        quats = self.robot.data.body_link_quat_w.torch[0, self.indices, :].detach().cpu().numpy()
        poses = dict(zip(self.names, zip(positions-self.origin, quats)))
        return self.renderer.render(poses)

    def close(self):
        pass
