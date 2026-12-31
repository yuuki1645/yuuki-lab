"""Exercise Ver_002 diagnostics with PhysX and policy joints in different orders."""

import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import torch
except ImportError:
    torch = None

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("hip_roll", "hip_pitch", "knee_pitch", "ankle_pitch", "ankle_roll")
JOINTS = [f"{side}_{kind}" for kind in KINDS for side in ("left", "right")]
ACTIONS = tuple(f"{side}_{kind}" for side in ("right", "left") for kind in KINDS)
IDS = [JOINTS.index(name) for name in ACTIONS]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


diag = load(ROOT / "scripts/diagnose_ver002_physics.py")
hub = load(next((ROOT / "source").rglob("hub_torque.py")))


class OrderTest(unittest.TestCase):
    def test_action_destinations(self):
        report = dict(joints=JOINTS, action_order=ACTIONS)
        diag.validate_joint_order(report, IDS, ACTIONS)
        with self.assertRaisesRegex(RuntimeError, "joint IDs"):
            diag.validate_joint_order(report, slice(None), ACTIONS)
        with self.assertRaisesRegex(RuntimeError, "action order"):
            diag.validate_joint_order(dict(report, action_order=JOINTS), slice(None), ACTIONS)

    def test_duplicate_or_missing_physical_joint(self):
        for names in (JOINTS[:-1], JOINTS[:-1] + [JOINTS[0]]):
            with self.assertRaisesRegex(RuntimeError, "physical joint names"):
                diag.validate_joint_order(dict(joints=names, action_order=ACTIONS), IDS, ACTIONS)


@unittest.skipUnless(torch, "requires torch")
class TraceTest(unittest.TestCase):
    def setUp(self):
        def sample(width, start):
            return torch.arange(2 * width, dtype=torch.float32).reshape(2, width) + start

        self.data = NS(
            root_pos_w=NS(torch=sample(3, 0)),
            root_link_lin_vel_w=NS(torch=sample(3, 5)),
            joint_pos=NS(torch=sample(10, 10)),
            joint_vel=NS(torch=sample(10, 20)),
            applied_torque=NS(torch=sample(10, -5)),
        )
        self.robot = NS(data=self.data, actuators={}, joint_names=JOINTS)
        self.base = NS(scene={"robot": self.robot})
        self.term = NS(processed_actions=sample(10, 40))
        self.pressure = lambda base: (sample(8, 50), sample(8, 60))

    def test_env0_csv_by_joint_name(self):
        report = dict(joints=JOINTS, action_order=ACTIONS, step_dt=1 / 30)
        trace = diag.trace_row(self.base, self.term, self.pressure, {}, torch)
        with tempfile.TemporaryDirectory() as tmp:
            diag.save_trace(Path(tmp), report, [trace], torch)
            with (Path(tmp) / "env0.csv").open(encoding="utf-8", newline="") as stream:
                row = next(csv.DictReader(stream))
        for i, joint in enumerate(JOINTS):
            self.assertEqual(float(row[f"q_rad_{joint}"]), 10 + i)
            self.assertEqual(float(row[f"qd_rad_s_{joint}"]), 20 + i)
            self.assertEqual(float(row[f"estimated_torque_nm_{joint}"]), i - 5)
            self.assertEqual(float(row[f"target_rad_{joint}"]), 40 + ACTIONS.index(joint))
        self.assertEqual(float(row["raw_kg_L_TL"]), 50)
        self.assertEqual(float(row["kg_R_BR"]), 67)

    def test_reject_shifted_columns_even_when_total_width_matches(self):
        self.data.applied_torque.torch = torch.zeros(2, 9)
        self.term.processed_actions = torch.zeros(2, 11)
        with self.assertRaisesRegex(RuntimeError, "applied_torque trace shape"):
            diag.trace_row(self.base, self.term, self.pressure, {}, torch)

    def test_hub_torque_in_requested_order_with_actuator_dict(self):
        self.assertEqual(hub.estimated_torque_nm(self.robot, ACTIONS), [i - 5 for i in IDS])


@unittest.skipUnless(torch, "requires torch")
class PhysicsTest(unittest.TestCase):
    def test_substeps_after_update_and_restore_on_failure(self):
        class Scene(dict):
            def update(self, dt):
                self["robot"].data.joint_pos.torch.add_(dt)

        data = NS(
            **{
                name: NS(torch=torch.zeros(2, width))
                for name, width in [
                    ("root_link_pos_w", 3),
                    ("root_link_lin_vel_w", 3),
                    ("joint_pos", 10),
                    ("joint_vel", 10),
                    ("joint_pos_target", 10),
                    ("applied_torque", 10),
                ]
            }
        )
        scene = Scene(robot=NS(data=data))
        samples = []
        with self.assertRaisesRegex(RuntimeError, "one scene update"):
            with diag.record_substeps(NS(scene=scene, physics_dt=1 / 120), samples, torch):
                for _ in range(4):
                    scene.update(dt=1 / 120)
                scene.update(dt=1 / 30)
        scene.update(dt=1 / 120)
        self.assertEqual(len(samples), 5)
        self.assertEqual(samples[0][3].item(), 0.0)
        self.assertAlmostEqual(samples[-1][3].item(), 1 / 30)

    def test_upright_and_crouch_velocity_bias(self):
        for pose in ("upright", "crouch"):
            report = dict(
                joints=JOINTS,
                steps=150,
                dt=1 / 120,
                decimation=4,
                joint_stiffness=[80.0] * 10,
                joint_damping=[2.0] * 10,
                joint_effort_limits=[4.9] * 10,
            )
            samples = torch.zeros(601, 46)
            target = torch.tensor(diag.pose_degrees(pose)).deg2rad()
            samples[:, 26:36] = target[[ACTIONS.index(j) for j in JOINTS]]
            samples[:, 3:13] = samples[:, 26:36]
            if pose == "crouch":
                samples[:, 15] = 0.0144
                samples[:, 16 + 5] = -0.23
                samples[:, 36 + 5] = 0.46
            with tempfile.TemporaryDirectory() as tmp:
                diag.save_physics(Path(tmp), report, list(samples), torch)
                with (Path(tmp) / "physics_env0.csv").open(encoding="utf-8") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 600)
                self.assertEqual(float(rows[-1]["seconds"]), 5.0)
                self.assertAlmostEqual(
                    float(rows[-1]["target_rad_right_knee_pitch"]), 0.0 if pose == "upright" else 0.41887902
                )
            stats = report["physics_env0_second_half"]
            self.assertAlmostEqual(stats["root_velocity_error_rms_mps"], 0.0 if pose == "upright" else 0.0144)
            self.assertAlmostEqual(stats["torque_minus_pd_pre_rms_nm"]["right_knee_pitch"], 0.0)
            self.assertAlmostEqual(
                stats["torque_minus_pd_fd_rms_nm"]["right_knee_pitch"], 0.0 if pose == "upright" else 0.46
            )

    def test_weight_transfer_requires_both_com_and_load(self):
        for pose, axis, sign in (("forward", 0, 1), ("backward", 0, -1), ("left", 1, 1), ("right", 1, -1)):
            report = dict(pose=pose, step_dt=1 / 30, body_mass=[5.0])
            records, com = torch.zeros(150, 62), torch.zeros(150, 3)
            records[:, -16:-8] = 0.625
            com[60:, axis] = sign * 0.02
            diag.summarize_support(report, list(records), list(com), torch)
            self.assertFalse(report["support_env0"]["direction_ok"])
            weights = [1, 1, -1, -1] * 2 if axis == 0 else [1] * 4 + [-1] * 4
            records[60:, -16:-8] += sign * 0.1 * torch.tensor(weights)
            diag.summarize_support(report, list(records), list(com), torch)
            self.assertTrue(report["support_env0"]["direction_ok"])
            diag.summarize_support(report, list(records), list(-com), torch)
            self.assertFalse(report["support_env0"]["direction_ok"])

    def test_tgs_override_is_explicit(self):
        cfg = NS(sim=NS(physics=NS(solver_type=1, enable_external_forces_every_iteration=False)))
        for mode, value in (("on", True), ("default", True), ("off", False)):
            diag.configure_tgs(cfg, mode)
            self.assertIs(cfg.sim.physics.enable_external_forces_every_iteration, value)


class SuiteTest(unittest.TestCase):
    def test_static_regression(self):
        suite = load(ROOT / "scripts/verify_ver002_physics.py")
        report = dict(
            pose="crouch",
            enable_external_forces_every_iteration=False,
            resets=0,
            finite=True,
            environments_with_contact=2,
            steps=150,
            decimation=4,
            dt=1 / 120,
            physics_env0_second_half=dict(
                root_velocity_error_rms_mps=0.015,
                joint_velocity_error_rms_rad_s={"knee": 0.23},
                torque_minus_pd_pre_rms_nm={"knee": 0.0},
                torque_minus_pd_fd_rms_nm={"knee": 0.46},
                torque_peak_nm={"knee": 0.28},
                joint_position_error_rms_rad={"knee": 0.009},
            ),
            support_env0=dict(mean_mass_error_kg=0.001),
            env0_second_half=dict(drift_m=0.00007, saturation_fraction=0.0),
        )
        self.assertEqual(suite.summarize(report, "crouch", "off")["velocity_error_mm_s"], 15.0)
        with self.assertRaisesRegex(ValueError, "TGS"):
            suite.summarize(report, "crouch", "on")
        report["env0_second_half"]["drift_m"] = 0.01
        with self.assertRaisesRegex(ValueError, "regression"):
            suite.summarize(report, "crouch", "off")

    def test_false_zero_exit(self):
        from unittest.mock import patch

        suite = load(ROOT / "scripts/verify_ver002_physics.py")
        with tempfile.TemporaryDirectory() as tmp, patch.object(suite.subprocess, "run") as run:
            run.return_value.returncode = 0
            with self.assertRaisesRegex(RuntimeError, "run.log"):
                suite.run_case(Path(tmp) / "isaaclab.bat", Path(tmp), "upright", "off")
