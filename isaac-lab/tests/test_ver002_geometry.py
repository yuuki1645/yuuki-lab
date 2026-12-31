"""CPU / 標準 Python だけで実行: python -m unittest discover -s isaac-lab/tests -p test_ver002_geometry.py"""

from __future__ import annotations

import importlib.util
import math
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

# パッケージ __init__ は Isaac の環境を要求するため、この純粋モジュールだけ読む。
MODULE = (Path(__file__).resolve().parents[1] / "source" / "yuuki_isaac_lab" /
          "yuuki_isaac_lab" / "assets" / "robots" / "yuuki_legs" / "ver002_geometry.py")
spec = importlib.util.spec_from_file_location("ver002_geometry", MODULE)
geometry = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = geometry
spec.loader.exec_module(geometry)


def close_vec(test, left, right, places=5):
    for a, b in zip(left, right):
        test.assertAlmostEqual(a, b, places=places)


class Ver002GeometryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.description = Path(self.tmp.name) / geometry.PACKAGE_NAME
        # Git clone と同じ、DAE なしの状態を再現する（ローカルに DAE があってもコピーしない）。
        for path in geometry.DESCRIPTION.rglob("*"):
            if path.suffix in (".urdf", ".stl"):
                target = self.description / path.relative_to(geometry.DESCRIPTION)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        self.source = self.description / "urdf" / "BipedAssembly2.urdf"
        self.cache = Path(self.tmp.name) / "cache"
        self.robot = ET.parse(self.source).getroot()

    def test_v14_asset_and_cache(self):
        self.assertEqual(geometry.MODEL, "BipedAssembly2_v14")
        self.assertEqual(geometry.CACHE_DIR.name, geometry.MODEL)
        self.assertEqual(geometry.EXPERIMENT_NAME, "yuuki_biped_walk_ver002_v14")
        asset = geometry.prepare_asset(self.description, self.cache)
        self.assertAlmostEqual(asset.geometry.mass_kg, 5.040997, places=6)
        self.source.unlink()
        with self.assertRaises(FileNotFoundError):
            geometry.prepare_asset(self.description, self.cache)

    def test_reject_invalid_or_stale_mass(self):
        mass = self.robot.find("link/inertial/mass")
        for value in ("nan", "inf", "0", "-1", "6.2"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, geometry.MODEL):
                mass.set("value", value)
                geometry.measure(self.robot, self.description)

    def test_command_bounds(self):
        import json
        g = geometry.measure(self.robot, self.description)
        bounds = geometry.command_limits(g)
        self.assertEqual(tuple(bounds), geometry.JOINT_NAMES)
        expected = [(-17, 42), (-107, 27), (0, 110), (-17, 87), (-27, 17)] * 2
        for (name, lo, hi), pair in zip(g.joint_limits, expected, strict=True):
            close_vec(self, bounds[name], tuple(map(math.radians, pair)))
            self.assertTrue(lo <= bounds[name][0] <= 0 <= bounds[name][1] <= hi)
        specs = json.loads((geometry.REPO_ROOT / "config/ver002_joint_limits.json").read_text())
        path = self.cache.with_suffix(".json")
        for bad in (None, [0, 131], [-1, 110], [1, 100], [0, float("nan")], [0, 0]):
            specs["knee_pitch"]["command"] = bad
            path.write_text(json.dumps(specs))
            with self.assertRaisesRegex(ValueError, "right_knee_pitch"):
                geometry.command_limits(g, path)

    def test_geometry_and_axes(self):
        g = geometry.measure(self.robot, self.description)
        self.assertAlmostEqual(g.sole_below_origin_m, .76840, places=5)
        self.assertAlmostEqual(g.feet_gap_m, .210, places=5)
        self.assertAlmostEqual(g.plate_width_m, .170, places=5)
        self.assertAlmostEqual(g.plate_length_m, .300, places=5)
        self.assertEqual(g.root_shift_m, (0., 0., 0.))
        self.assertEqual(len(g.joint_limits), 10)
        self.assertTrue(all(lo <= 0 <= hi for _,lo,hi in g.joint_limits))
        self.assertEqual(
            geometry.JOINT_NAMES[:5],
            ("right_hip_roll", "right_hip_pitch", "right_knee_pitch", "right_ankle_pitch", "right_ankle_roll"),
        )

    def test_fusion_directions_and_hub_contract(self):
        import runpy
        hub = runpy.run_path(str(geometry.REPO_ROOT / "robot_description" / "hub_link.py"))
        self.assertEqual(geometry.SOURCE_URDF, hub["SOURCE"])
        self.assertEqual(geometry.DESCRIPTION.parent.name, hub["MODEL"])
        self.assertEqual(tuple(hub["joint_names"]()), geometry.JOINT_NAMES)
        asset = geometry.prepare_asset(self.description, self.cache)
        robot = ET.parse(asset.urdf).getroot()
        poses = geometry.zero_poses(robot)
        for ch, (name, lo, hi) in enumerate(asset.geometry.joint_limits):
            joint = robot.find(f"joint[@name='{name}']")
            child = joint.find("child").get("link")
            rot, pos = poses[child]
            axis = geometry._apply(rot, geometry._vec(joint.find("axis").get("xyz")))
            side = 1 if name.startswith("left") else -1
            with self.subTest(joint=name):
                self.assertGreater(side * pos[1], 0)
                close_vec(self, axis, (0, 1, 0) if name.endswith("pitch") else (side, 0, 0))
                close_vec(self, (math.degrees(lo), math.degrees(hi)), hub["LIMITS"][ch], places=3)
                self.assertGreater(hub["joint_deg_to_rad"](ch, 5), 0)

    def test_asymmetric_fusion_limits(self):
        import runpy
        hub = runpy.run_path(str(geometry.REPO_ROOT / "robot_description" / "hub_link.py"))
        knee = self.robot.find("joint[@name='left_knee_pitch']/limit")
        knee.set("upper", f"{math.radians(120):.6f}")
        ET.ElementTree(self.robot).write(self.source)
        limits = hub["read_limits"](self.robot)
        self.assertEqual(limits[7][1], 120)
        self.assertEqual(limits[2], hub["LIMITS"][2])
        asset = geometry.prepare_asset(self.description, self.cache)
        for ch, (name, lo, hi) in enumerate(asset.geometry.joint_limits):
            self.assertEqual(name, hub["joint_names"]()[ch])
            close_vec(self, (math.degrees(lo), math.degrees(hi)), limits[ch], places=3)
        for value in ("inf", "nan", "-1"):
            knee.set("upper", value)
            with self.assertRaises(ValueError):
                hub["read_limits"](self.robot)
            with self.assertRaises(ValueError):
                geometry.measure(self.robot, self.description)

    def test_reject_pre_centered_pitch_convention(self):
        for side in ("left", "right"):
            for kind in ("hip_pitch", "ankle_pitch"):
                name = f"{side}_{kind}"
                robot = ET.parse(self.source).getroot()
                robot.find(f"joint[@name='{name}']/axis").set("xyz", "0 0 -1")
                with self.subTest(joint=name), self.assertRaisesRegex(ValueError, name):
                    geometry.measure(robot, self.description)

    def test_foot_frames_project_both_feet_consistently(self):
        g = geometry.measure(self.robot, self.description)
        poses = geometry.zero_poses(self.robot)
        for name, frame in zip(geometry.FOOT_NAMES, g.foot_frames):
            center, forward, left, up = frame
            R, pos = poses[name]
            close_vec(self, geometry._apply(R, forward), (1,0,0))
            close_vec(self, geometry._apply(R, left), (0,1,0))
            close_vec(self, geometry._apply(R, up), (0,0,1))
            c = geometry._add(pos, geometry._apply(R, center))
            self.assertAlmostEqual(c[2], -g.sole_below_origin_m, places=5)
            # つま先左の作用点をローカルへ戻しても、左右とも (+x,+y)。
            for x,y in ((.15,.085),(.15,-.085),(-.15,.085),(-.15,-.085)):
                local = geometry._apply(geometry._transpose(R), (x,y,0.))
                self.assertAlmostEqual(sum(a*b for a,b in zip(local,forward)), x, places=6)
                self.assertAlmostEqual(sum(a*b for a,b in zip(local,left)), y, places=6)

    def test_centered_asset_preserves_every_link_relative_pose_and_inertia(self):
        original = self.source.read_bytes()
        asset = geometry.prepare_asset(self.description, self.cache)
        self.assertEqual(self.source.read_bytes(), original)
        rebased = ET.parse(asset.urdf).getroot()
        old = geometry.zero_poses(self.robot)
        new = geometry.zero_poses(rebased)
        shift = asset.geometry.root_shift_m
        for name, (rot,pos) in old.items():
            if name == "base_link":
                continue
            close_vec(self, new[name][1], geometry._sub(pos,shift))
            for a,b in zip(rot,new[name][0]):
                close_vec(self,a,b)
        for link in self.robot.findall("link"):
            n = rebased.find(f"link[@name='{link.get('name')}']")
            self.assertEqual(link.find("inertial/mass").attrib, n.find("inertial/mass").attrib)
            self.assertEqual(link.find("inertial/inertia").attrib, n.find("inertial/inertia").attrib)
        old_inertia = self.robot.find("link[@name='base_link']/inertial/origin")
        new_inertia = rebased.find("link[@name='base_link']/inertial/origin")
        close_vec(
            self, geometry._vec(new_inertia.get("xyz")), geometry._sub(geometry._vec(old_inertia.get("xyz")), shift)
        )
        for joint in rebased.findall("joint"):
            self.assertEqual(
                joint.find("limit").attrib, self.robot.find(f"joint[@name='{joint.get('name')}']/limit").attrib
            )

    def test_collision_visual_fallback_and_cache(self):
        asset = geometry.prepare_asset(self.description,self.cache)
        self.assertEqual(len(asset.missing_visuals),11)
        derived = ET.parse(asset.urdf).getroot()
        self.assertEqual(len(derived.findall("link")),11)
        for link in derived.findall("link"):
            vis = link.find("visual/geometry/mesh")
            collision = link.find("collision/geometry/mesh")
            self.assertEqual(vis.attrib,collision.attrib)
            self.assertEqual(link.find("visual/origin").attrib,link.find("collision/origin").attrib)
            self.assertTrue(geometry._mesh_path(vis,self.description).is_file())
        self.assertEqual(geometry.prepare_asset(self.description,self.cache).urdf,asset.urdf)
        # DAE を置いた場合にだけ元の visual が選ばれ、キャッシュも変わる。
        vis = self.robot.find("link[@name='L_Foot']/visual/geometry/mesh")
        path = geometry._mesh_path(vis,self.description)
        path.write_text("<COLLADA/>",encoding="utf-8")
        changed = geometry.prepare_asset(self.description,self.cache)
        self.assertNotEqual(changed.urdf,asset.urdf)
        self.assertNotIn("L_Foot",changed.missing_visuals)
        self.assertEqual(ET.parse(changed.urdf).find("link[@name='L_Foot']/visual/geometry/mesh").attrib,vis.attrib)

    def test_bad_axis_or_limit_rejected(self):
        axis = self.robot.find("joint[@name='left_hip_roll']/axis")
        axis.set("xyz","0 0 -1")
        with self.assertRaisesRegex(ValueError,"rotation axis"):
            geometry.measure(self.robot,self.description)
        axis.set("xyz","0 0 1")
        self.robot.find("joint[@name='left_hip_roll']/limit").set("effort","16.2")
        with self.assertRaisesRegex(ValueError,"limits"):
            geometry.measure(self.robot,self.description)

    def test_missing_collision_rejected(self):
        path = geometry._mesh_path(self.robot.find("link[@name='R_Foot']/collision/geometry/mesh"),self.description)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            geometry.prepare_asset(self.description,self.cache)


if __name__ == "__main__":
    unittest.main()
