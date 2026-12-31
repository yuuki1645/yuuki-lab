"""CPU verification against the independent Isaac Sim / Hub reference."""

import importlib.util
import sys
import unittest
from pathlib import Path

try:
    import torch
except ImportError:
    torch = None

ROOT = Path(__file__).resolve().parents[2]


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


@unittest.skipUnless(torch, "requires torch")
class PressureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sole = module(next((ROOT / "isaac-lab/source").rglob("sole_corners.py")))
        cls.ref = module(ROOT / "robot_description/sole_pressure.py")

    def test_usb_order_and_units(self):
        grams = torch.eye(8) * 1000
        expected = torch.eye(8)[:, [4, 5, 7, 6, 0, 1, 3, 2]]
        torch.testing.assert_close(self.sole.usb_grams_to_policy_kg(grams), expected)
        with self.assertRaises(ValueError):
            self.sole.usb_grams_to_policy_kg(grams[:, :4])

    def test_deadzone_and_saturation(self):
        values = torch.tensor([0.0, 0.019, 0.021, 1.0, 2.0, 3.0])
        torch.testing.assert_close(
            self.sole.to_kg(values * 9.81), torch.tensor([0.0, 0.0, 0.021, 1.0, 2.0, 2.0])
        )

    def test_grid_against_hub(self):
        # Includes edge, off-plate, center, toe, heel and lateral loads.
        for force in (0.0, 1.0, 25.0, 50.0):
            rows = [(x * 0.015, y * 0.0085, force) for x in range(-12, 13) for y in range(-12, 13)]
            x, y, f = torch.tensor(rows).T
            got = self.sole.corner_newtons(f, x, y, 0.150, 0.085)
            ref = [self.ref.distribute_newtons([row], 0.150, 0.085) for row in rows]
            expected = torch.tensor([[v[k] for k in self.ref.CORNER_KEYS] for v in ref])
            torch.testing.assert_close(got, expected, atol=1e-5, rtol=1e-5)
            torch.testing.assert_close(got.sum(-1), f)

    def test_single_support(self):
        forces = torch.tensor([[49.0, 0.0], [0.0, 49.0]])
        zeros = torch.zeros_like(forces)
        corners = self.sole.corner_newtons(forces, zeros, zeros, 0.15, 0.085).reshape(2, 2, 4)
        torch.testing.assert_close(corners, (forces / 4).unsqueeze(-1).expand_as(corners))

    def test_reset_and_step_invalidate_pressure(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock, patch

        # Identity rotations isolate the cache and channel logic from Kit.
        math_utils = NS(quat_apply_inverse=lambda quat, value: value)
        reset = Mock()
        stubs = {
            "isaaclab": NS(utils=NS(math=math_utils)),
            "isaaclab.utils": NS(math=math_utils),
            "isaaclab.utils.math": math_utils,
            "isaaclab.managers": NS(SceneEntityCfg=NS),
            "isaaclab.envs.mdp": NS(reset_scene_to_default=reset),
            "_test.sole_corners": self.sole,
            "warp": NS(to_torch=lambda array: array),
        }
        path = next((ROOT / "isaac-lab/source").rglob("biped_walk/mdp/feet.py"))
        spec = importlib.util.spec_from_file_location("_test.feet", path)
        feet = importlib.util.module_from_spec(spec)

        class Scene(dict):
            pass

        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(feet)
            force = torch.zeros(2, 2, 1, 3)
            force[:, 0, 0, 2] = 9.81
            points = torch.zeros_like(force)
            points[:, 1] = float("nan")
            data = NS(force_matrix_w=NS(torch=force), contact_pos_w=NS(torch=points))
            robot = NS(
                body_link_pos_w=NS(torch=torch.zeros(2, 2, 3)), body_link_quat_w=NS(torch=torch.ones(2, 2, 4))
            )
            scene = Scene(robot=NS(data=robot))
            # PhysX packed rows are (environment, body, floor), with arbitrary starts.
            loads = torch.tensor([1.0, 1.0, 4.0, 4.0, 5.0])
            point_buffer = torch.tensor(
                [
                    [-0.15, 0.085, 0.0],
                    [-0.15, -0.085, 0.0],
                    [0.15, 0.085, 0.0],
                    [0.15, -0.085, 0.0],
                    [0.0, -0.085, 0.0],
                ]
            )
            counts = torch.tensor([[4], [0], [1], [0]], dtype=torch.int32)
            starts = torch.tensor([[0], [-1], [4], [-1]], dtype=torch.int32)
            get_data = Mock(return_value=(loads, point_buffer, None, None, counts, starts))
            scene.sensors = {
                "floor": NS(
                    data=data,
                    contact_view=NS(get_contact_data=get_data),
                    cfg=NS(max_contact_data_count_per_prim=4),
                )
            }
            env = NS(scene=scene, common_step_counter=0, physics_dt=1 / 120)

            def cfg(name):
                return NS(name=name, body_names=["L_Foot", "R_Foot"], body_ids=slice(None))

            frames = (((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),) * 2
            args = (env, cfg("floor"), cfg("robot"), frames)
            sample = feet.foot_corner_kg(*args)
            torch.testing.assert_close(sample.sum(-1), torch.ones(2))
            self.assertIs(sample, feet.foot_corner_kg(*args))
            get_data.assert_called_once_with(dt=1 / 120)
            torch.testing.assert_close(sample[0, :4], torch.tensor([0.4, 0.4, 0.1, 0.1]))
            torch.testing.assert_close(sample[1, :4], torch.tensor([0.0, 0.5, 0.0, 0.5]))
            # Reordering bodies must happen after the packed contact lookup.
            reverse = NS(name="floor", body_names=["R_Foot", "L_Foot"], body_ids=[1, 0])
            swapped = feet.foot_corner_kg(env, reverse, args[2], frames)
            torch.testing.assert_close(swapped[:, 4:], sample[:, :4])
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                feet._unpack_floor_contacts(force, loads, point_buffer, counts, starts, 3)
            # Reset clears the filtered force; the raw view may still hold old contacts.
            force[0] = 0.0
            feet.reset_ver002_scene(env, [0])
            reset.assert_called_once_with(env, [0], reset_joint_targets=False)
            torch.testing.assert_close(feet.foot_corner_kg(*args).sum(-1), torch.tensor([0.0, 1.0]))
            env.common_step_counter += 1
            force.zero_()
            self.assertEqual(feet.foot_corner_kg(*args).sum().item(), 0.0)

    def test_trace_fields_and_summary(self):
        import csv
        import tempfile

        diag = module(ROOT / "isaac-lab/scripts/diagnose_ver002_physics.py")
        names = [f"joint_{i}" for i in range(10)]
        report = dict(joints=names, action_order=names[::-1], step_dt=1 / 30)
        values = torch.zeros(62)
        values[3] = 0.021
        values[-16:-8] = 1.0
        values[-8:] = 0.75
        with tempfile.TemporaryDirectory() as tmp:
            diag.save_trace(Path(tmp), report, [values] * 3, torch)
            with (Path(tmp) / "env0.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 3)
            self.assertEqual(float(rows[0]["kg_R_BR"]), 0.75)
        summary = report["env0_second_half"]
        self.assertAlmostEqual(summary["speed_rms_mps"], 0.021)
        self.assertEqual(summary["raw_mean_kg"], 8.0)
        self.assertEqual(summary["measured_mean_kg"], 6.0)
