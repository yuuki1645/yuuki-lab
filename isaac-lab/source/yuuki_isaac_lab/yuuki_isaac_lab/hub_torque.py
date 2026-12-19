"""Optional actuator telemetry for the first displayed environment."""

import math


def estimated_torque_nm(robot, names):
    """Read in Hub order, accepting both ProxyArray and torch tensors."""
    try:
        effort = getattr(getattr(robot, "actuators", None), "applied_effort", None)
        if effort is None:
            effort = robot.data.applied_torque
        row = getattr(effort, "torch", effort)[0].detach().cpu().tolist()
        by_name = dict(zip(robot.joint_names, row, strict=True))
        return [
            float(by_name[name]) if name in by_name and math.isfinite(by_name[name]) else None
            for name in names
        ]
    except (AttributeError, IndexError, TypeError, ValueError, RuntimeError, NotImplementedError):
        return [None] * len(names)
