"""Check the Ver_002 spawn and shutdown contracts without Kit or a GPU."""

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
FEET = ("L_Foot", "R_Foot")


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contact = load(next((ROOT / "source").rglob("ver002_contact.py")))
check = load(ROOT / "scripts/ver002_check.py")


class ContactTest(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        self.root = Mock()
        self.root.GetPath.return_value = "/World/source/Robot"
        self.prims = {}
        self.rigid_api = object()
        self.body("Geometry/base_link")
        self.left = self.body("Geometry/base_link/L_Ankle/L_Foot")
        self.right = self.body("R_Ankle/R_Foot")
        self.visual = self.body("Geometry/base_link/L_Ankle/L_Foot/L_Foot", rigid=False)
        self.activate = Mock(side_effect=self.apply)

    def body(self, suffix, rigid=True):
        prim = Mock()
        path = f"{self.root.GetPath()}/{suffix}"
        prim.GetPath.return_value = path
        prim.GetName.return_value = suffix.split("/")[-1]
        prim.HasAPI.side_effect = lambda api: rigid and api is self.rigid_api
        prim.GetAppliedSchemas.return_value = []
        self.prims[path] = prim
        return path

    def apply(self, path, threshold, stage):
        self.assertIs(stage, self.root.GetStage())
        self.assertEqual(threshold, 0.0)
        self.prims[path].GetAppliedSchemas.return_value = ["PhysxContactReportAPI"]

    def enable(self):
        def traverse(root):
            self.assertIs(root, self.root)
            return iter(self.prims.values())

        modules = {
            "pxr": NS(Usd=NS(PrimRange=traverse), UsdPhysics=NS(RigidBodyAPI=self.rigid_api)),
            "isaaclab.sim.schemas.schemas": NS(activate_contact_sensors=self.activate),
        }
        with patch.dict(sys.modules, modules), redirect_stdout(self.log):
            contact.enable_foot_reports(self.root, FEET)

    def test_nested_rigid_feet_only(self):
        self.enable()
        self.assertEqual([call.args[0] for call in self.activate.call_args_list], [self.left, self.right])
        self.assertIn("Rigid bodies found: 3", self.log.getvalue())
        self.assertIn(self.left, self.log.getvalue())
        self.assertIn("Contact reporter count: 2", self.log.getvalue())

    def test_missing_rigid_foot_with_same_name_visual(self):
        del self.prims[self.left]
        with self.assertRaisesRegex(RuntimeError, "L_Foot, found 0"):
            self.enable()
        self.activate.assert_not_called()

    def test_duplicate_rigid_foot(self):
        self.body("duplicate/R_Foot")
        with self.assertRaisesRegex(RuntimeError, "R_Foot, found 2"):
            self.enable()
        self.activate.assert_not_called()

    def test_activation_without_schema(self):
        self.activate.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "PhysxContactReportAPI missing.*L_Foot"):
            self.enable()

    def test_stale_visual_reporter(self):
        self.prims[self.visual].GetAppliedSchemas.return_value = ["PhysxContactReportAPI"]
        with self.assertRaisesRegex(RuntimeError, "Unexpected foot contact reporter paths"):
            self.enable()


class CheckTest(unittest.TestCase):
    def test_failure_before_kit_exit(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(err):
            result = Path(tmp) / "result.txt"
            result.write_text("Ver_002 smoke OK", encoding="utf-8")

            def fail():
                self.assertEqual(result.read_text(encoding="utf-8").strip(), "Ver_002 smoke RUNNING")
                raise RuntimeError("missing reporter")

            def shutdown():
                message = result.read_text(encoding="utf-8")
                self.assertIn("Ver_002 smoke FAILED", message)
                self.assertNotIn("smoke OK", message)
                self.assertIn("RuntimeError: missing reporter", err.getvalue())
                raise SystemExit(0)

            with self.assertRaises(SystemExit) as caught:
                check.run_check("smoke", lambda: NS(app=NS(close=shutdown)), fail, result)
            self.assertEqual(caught.exception.code, 1)

    def test_success_replaces_stale_failure(self):
        launcher = Mock()
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            result = Path(tmp) / "result.txt"
            result.write_text("old failure", encoding="utf-8")
            check.run_check("smoke", lambda: launcher, lambda: "details", result)
            self.assertEqual(result.read_text(encoding="utf-8"), "Ver_002 smoke OK: details\n")
            self.assertEqual(log.getvalue(), result.read_text(encoding="utf-8"))
            launcher.app.close.assert_called_once()

    def test_diagnostic_failure_reraises(self):
        launcher = Mock()
        with redirect_stderr(io.StringIO()) as err, self.assertRaisesRegex(RuntimeError, "reset"):
            check.run_check("diagnose upright", lambda: launcher, Mock(side_effect=RuntimeError("reset")))
        self.assertIn("Ver_002 diagnose upright FAILED", err.getvalue())
        launcher.app.close.assert_called_once()
