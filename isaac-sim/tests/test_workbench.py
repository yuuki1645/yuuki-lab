import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import numpy as np

SIM = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SIM), str(SIM.parent / "robot_description")]

from hub_link import MODEL, joint_names
from isaac_hub_bridge import Bridge
from isaac_hub_play import _start_physics, _configure, _import_urdf, _read_torque_nm
from workbench import (CROUCH, UPRIGHT, Geometry, capture, checked, load_pose,
                       reset_robot, save_pose, targets)
from yuuki_panel import hull, pressure, Overlays


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.mapping = {i: 9-i for i in range(10)}
        self.g = Geometry()

    def test_flat_and_crouch(self):
        self.assertAlmostEqual(self.g.height(UPRIGHT), .7704, places=5)
        self.assertLess(self.g.height(CROUCH), self.g.height(UPRIGHT))
        for pose in (CROUCH, UPRIGHT, (0, -50, 40, 0, 0) + UPRIGHT[:5]):
            frames, _ = self.g.frames(np.radians(pose), (0, 0, self.g.height(pose)))
            lowest = min((self.g.vertices[k] @ m[2,:3] + m[2,3]).min() for k,m in frames.items())
            self.assertAlmostEqual(lowest, .002)

    def test_com_and_pivots(self):
        f, p = self.g.frames(UPRIGHT)
        moved, pivots = self.g.frames(UPRIGHT, (1,2,3), (0,0,0,1))
        rotate = [-1,-1,1]
        np.testing.assert_allclose(self.g.com(moved), self.g.com(f)*rotate + [1,2,3])
        np.testing.assert_allclose(pivots, p*rotate + [1,2,3])

    def test_reset(self):
        for fixed in (True, False):
            robot = Mock()
            q = reset_robot(robot, self.mapping, CROUCH, fixed, self.g.height(CROUCH))
            np.testing.assert_allclose(q, np.radians(CROUCH[::-1]))
            for setter in (robot.set_dof_positions, robot.set_dof_position_targets):
                np.testing.assert_allclose(setter.call_args.args[0], [q])
            np.testing.assert_array_equal(robot.set_dof_velocities.call_args.args[0], np.zeros((1,10)))
            self.assertEqual(robot.set_world_poses.called, not fixed)
            self.assertEqual(robot.set_velocities.called, not fixed)
            if not fixed:
                for values in robot.set_velocities.call_args.kwargs.values():
                    np.testing.assert_array_equal(values, np.zeros((1,3)))

    def test_pose_storage(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"pose.json"
            save_pose(CROUCH, path)
            self.assertEqual(load_pose(path), CROUCH)
            path.write_text(json.dumps(dict(model=MODEL, names=joint_names()[::-1], deg=CROUCH)))
            with self.assertRaises(ValueError):
                load_pose(path)
        for bad in (None, [0]*9, [False]*10, [float('nan')]*10, [999]*10):
            with self.assertRaises(ValueError):
                checked(bad)
        self.assertEqual(capture([0,0,-.0001]+[0]*7), UPRIGHT)

    def test_reset_synchronizes_bridge_once(self):
        sent = []
        bridge = Bridge()
        bridge.set_emitters(None, sent.append)
        frame = dict(op="joints", model=MODEL, rad=[0]*10, revision=1, manual_deg=CROUCH,
                     torque_nm=[4.9]*10, torque_source="projected")
        bridge.on_isaac_line(json.dumps(frame))
        self.assertEqual(bridge.snapshot()["frame"]["cmd"], list(CROUCH))
        bridge.on_hub_cmd(dict(op="joint", ch=1, deg=-15, model=MODEL))
        bridge.on_isaac_line(json.dumps(frame))
        self.assertEqual(bridge.snapshot()["frame"]["cmd"][1], -15)
        self.assertIsNone(targets(sent[-1], self.mapping, 2))
        self.assertAlmostEqual(targets(sent[-1], self.mapping, 1)[8], np.radians(-15))
        bridge.on_isaac_line(json.dumps(dict(frame, revision=2, manual_deg=UPRIGHT)))
        self.assertEqual(bridge.snapshot()["frame"]["cmd"], list(UPRIGHT))
        self.assertIsNone(targets(dict(sent[-1], rad=[999]*10), self.mapping, 1))

    def test_import_modes(self):
        from dataclasses import replace
        with TemporaryDirectory() as tmp:
            model = _configure()
            for fixed in (True, False):
                config = Mock()
                importer = Mock()
                importer.return_value.import_urdf.return_value = "robot.usd"
                _import_urdf(importer, lambda: config, replace(model, usd_cache=Path(tmp)), fixed)
                self.assertIs(config.fix_base, fixed)

    def test_reporters_before_play_on_each_stage(self):
        for mode, accessor in (("fixed", "CreateThresholdAttr"),
                               ("free", "CreatePhysxContactReportThresholdAttr")):
            stage, timeline = Mock(), Mock()
            events = []
            timeline.play.side_effect = lambda: events.append("play")
            paths = [f"/World/mount/robot/{mode}/{side}_Foot" for side in "LR"]
            def body(path):
                prim = Mock()
                prim.GetName.return_value = path.split("/")[-1]
                prim.GetPath.return_value = path
                prim.HasAPI.return_value = True
                return prim
            stage.Traverse.return_value = [body(paths[1]), body(paths[0]), body("/Other/L_Foot")]
            def apply(prim):
                report = Mock(spec=[accessor])
                getattr(report, accessor).return_value.Set.side_effect = (
                    lambda value: events.append((prim.GetPath(), value)) or True)
                return report
            api = Mock()
            api.Apply.side_effect = apply
            self.assertEqual(_start_physics(stage, timeline, object(), api), tuple(paths))
            self.assertEqual(events, [(paths[0], 0.), (paths[1], 0.), "play"])

    def test_no_contact_view_for_missing_feet(self):
        stage, timeline, api = Mock(), Mock(), Mock()
        stage.Traverse.return_value = []
        self.assertEqual(_start_physics(stage, timeline, object(), api), ())
        timeline.play.assert_called_once()
        api.Apply.assert_not_called()

    def test_contacts(self):
        pts = [(0,0,0), (1,0,0), (1,1,0), (0,1,0), (.5,.5,0)]
        self.assertEqual(len(hull(pts+pts)), 4)
        self.assertFalse(hull([(0,0,0), (1,0,0), (2,0,0)]))
        def tensor(a):
            t = Mock()
            t.numpy.return_value = np.asarray(a)
            return t
        data = list(map(tensor, [[[99],[1],[2],[3],[4]], pts, [], [], [[2]], [[1]]]))
        force, active, _ = pressure(data)
        self.assertEqual(force, 3)
        np.testing.assert_array_equal(active, pts[1:3])
        robot = Mock()
        robot.get_dof_projected_joint_forces.return_value = tensor([range(10)])
        effort = _read_torque_nm(robot, self.mapping)
        self.assertEqual(effort, list(range(9,-1,-1)))
        overlay = Overlays.__new__(Overlays)
        overlay.draw = Mock()
        overlay._paint(np.zeros(3), np.zeros((10,3)), effort, self.g.limits, [pressure(data)])
        self.assertEqual(len(overlay.draw.draw_points.call_args.args[0]), 7)
