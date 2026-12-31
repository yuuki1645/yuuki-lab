"""CPU tests for the Ver_002 solver defaults and diagnostic overrides."""

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


physics = load(next((ROOT / "source").rglob("ver002_physics.py")))
diag = load(ROOT / "scripts/diagnose_ver002_physics.py")
suite = load(ROOT / "scripts/verify_ver002_physics.py")


class TgsTest(unittest.TestCase):
    def test_missing_backend_uses_task_default(self):
        original = NS(physics=None, dt=1 / 120, render_interval=4)
        factory = Mock(return_value=NS(solver_type=1, enable_external_forces_every_iteration=False))
        with patch.dict(sys.modules, {"isaaclab_physx.physics.physx_manager_cfg": NS(PhysxCfg=factory)}):
            sim = physics.ver002_sim_cfg(original)
        self.assertIsNone(original.physics)
        self.assertTrue(sim.physics.enable_external_forces_every_iteration)
        self.assertEqual((sim.dt, sim.render_interval), (1 / 120, 4))

    def test_off_is_local_to_one_diagnostic(self):
        original = NS(
            physics=NS(
                solver_type=1, enable_external_forces_every_iteration=False, enable_stabilization=False
            )
        )
        first, second = (NS(sim=physics.ver002_sim_cfg(original)) for _ in range(2))
        diag.configure_tgs(first, "off")
        diag.configure_tgs(second, "default")
        self.assertFalse(first.sim.physics.enable_external_forces_every_iteration)
        self.assertTrue(second.sim.physics.enable_external_forces_every_iteration)
        self.assertFalse(original.physics.enable_external_forces_every_iteration)
        self.assertFalse(second.sim.physics.enable_stabilization)
        with self.assertRaisesRegex(RuntimeError, "TGS"):
            physics.ver002_sim_cfg(NS(physics=NS(solver_type=0)))

    def test_stage_must_match_even_without_override(self):
        stage = Mock()
        attrs = {"physxScene:solverType": "TGS", "physxScene:enableExternalForcesEveryIteration": True}
        stage.GetPrimAtPath.return_value.GetAttribute.side_effect = lambda name: NS(Get=lambda: attrs[name])
        sim = physics.ver002_sim_cfg(NS(physics_prim_path="/physicsScene", physics=NS(solver_type=1)))
        self.assertTrue(physics.verify_tgs_stage(stage, sim))
        attrs["physxScene:enableExternalForcesEveryIteration"] = False
        with self.assertRaisesRegex(RuntimeError, "USD"):
            physics.verify_tgs_stage(stage, sim)
        diag.configure_tgs(NS(sim=sim), "off")
        self.assertFalse(physics.verify_tgs_stage(stage, sim))
        attrs["physxScene:solverType"] = "PGS"
        with self.assertRaisesRegex(RuntimeError, "PGS"):
            physics.verify_tgs_stage(stage, sim)

    def test_suite_keeps_comparisons_and_shift_override(self):
        static = [(pose, mode) for pose in ("upright", "crouch") for mode in ("off", "on")]
        shifts = ["forward", "backward", "left", "right"]
        self.assertEqual(list(suite.suite_cases("tgs")), static)
        self.assertEqual(list(suite.suite_cases("all")), static + [(p, "on") for p in shifts])
        self.assertEqual(list(suite.suite_cases("shift", "off")), [(p, "off") for p in shifts])
