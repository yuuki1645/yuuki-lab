import json
import unittest
from types import SimpleNamespace

from isaac_hub_bridge import Bridge
from isaac_hub_play import _read_torque_nm
from hub_link import JOINT_COUNT


class TorqueTests(unittest.TestCase):
    def test_projected_order(self):
        class Row(list):
            ndim = 1

        row = Row(range(JOINT_COUNT))
        robot = SimpleNamespace(get_dof_projected_joint_forces=lambda: SimpleNamespace(numpy=lambda: row))
        self.assertEqual(_read_torque_nm(robot, row[::-1]), row[::-1])
        self.assertEqual(_read_torque_nm(object(), row), [None] * JOINT_COUNT)

    def test_frame_and_reset(self):
        bridge = Bridge()
        msg = {"op": "joints", "rad": [0] * JOINT_COUNT}
        values = [-2.5, 0, None, 1.25] + [0] * (JOINT_COUNT - 4)

        def send(**fields):
            bridge.on_isaac_line(json.dumps({**msg, **fields}))
            return bridge.snapshot()["frame"]

        for source in ("projected", "estimated"):
            frame = send(torque_source=source, torque_nm=values)
            self.assertEqual(frame["torque_nm"], values)
            self.assertEqual(frame["torque_source"], source)
            bridge.mark_isaac(False)
            self.assertNotIn("torque_nm", bridge.snapshot()["frame"])
        self.assertIsNone(send(torque_source="estimated", torque_nm=[1])["torque_nm"])
        self.assertNotIn("torque_nm", send())
