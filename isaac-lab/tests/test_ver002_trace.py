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
