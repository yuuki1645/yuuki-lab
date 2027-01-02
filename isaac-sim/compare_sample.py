"""Opt-in comparison sampling, independent of the manual Hub frame."""
import math
import time

import numpy as np

from ver002_sync import sync_now_ns
from ver002_compare import IDS, SIDES, foot, frame, joint
from sole_pressure import PLATE_HALF_X_M, PLATE_HALF_Y_M, distribute_newtons


def sole_loads(load, cop, sole):
    """Unclipped vertical-load equivalent, not simulated DF9 output.
    A CoP outside the support rectangle has no exact nonnegative solution.
    """
    if load == 0:
        return distribute_newtons([], PLATE_HALF_X_M, PLATE_HALF_Y_M)
    if cop is None:
        return None
    x, y, _ = sole[:3, :3].T @ (np.asarray(cop) - sole[:3, 3])
    a, b = PLATE_HALF_X_M, PLATE_HALF_Y_M
    if not np.isfinite([x, y]).all() or abs(x) > a + 1e-5 or abs(y) > b + 1e-5:
        return None
    x, y = float(np.clip(x, -a, a)), float(np.clip(y, -b, b))
    # Existing equal-stiffness support solver (not the clipped sensor adapter).
    result = distribute_newtons([(x, y, load)], a, b)
    mx = sum((1 if k.startswith("top") else -1) * a * v for k, v in result.items())
    my = sum((1 if k.endswith("left") else -1) * b * v for k, v in result.items())
    if (not math.isclose(sum(result.values()), load, rel_tol=1e-5, abs_tol=1e-6)
            or not math.isclose(mx, load*x, abs_tol=max(1e-6, load*a*1e-5))
            or not math.isclose(my, load*y, abs_tol=max(1e-6, load*b*1e-5))):
        return None
    return result


class PhysicsClock:
    """One epoch per pose reset. Never count paused wall time as physics."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.elapsed = 0.
        self.seq = 0
        self.resume()

    def resume(self):
        self.anchor = sync_now_ns()
        self.start = self.elapsed

    def step(self, dt):
        self.elapsed += float(dt)

    def pace(self):
        # Cap only a faster-than-wall simulation. Never fabricate missing steps.
        ahead = self.elapsed - self.start - (sync_now_ns() - self.anchor) / 1e9
        if ahead > 0:
            time.sleep(min(ahead, 0.05))

    def sample(self):
        now = sync_now_ns()
        self.seq += 1
        rate = (self.elapsed - self.start) * 1e9 / (now - self.anchor) if now > self.anchor else None
        return self.seq, round(self.elapsed * 1e9), now, rate


def contact_summary(contacts, sole_frames=None):
    if contacts is None:
        return {s: foot() for s in SIDES}
    feet = {}
    for i, (side, (load, points, weights)) in enumerate(zip(SIDES, contacts, strict=True)):
        if not math.isfinite(load) or load < 0:
            feet[side] = foot()
            continue
        cop = None
        if load > 0:
            xyz = np.average(points, weights=weights, axis=0)
            if np.isfinite(xyz).all():
                cop = xyz.tolist()
        feet[side] = foot(load, cop, load > 0)
        if sole_frames is not None:
            feet[side]["corner_normal_n"] = sole_loads(load, cop, sole_frames[i])
    return feet


def read_speeds(robot, mapping):
    try:
        row = robot.get_dof_velocities().numpy().reshape(-1)
        return [math.degrees(row[mapping[i]]) if math.isfinite(row[mapping[i]]) else None
                for i in range(len(IDS))]
    except (AttributeError, RuntimeError, IndexError, NotImplementedError):
        return [None] * len(IDS)


def sample(clock, revision, measured, goals, speeds, efforts, contacts, xyz, quat,
           linear, angular, com, config, sole_frames=None):
    seq, measured_ns, received_ns, rate = clock.sample()
    rows = [joint(i, math.degrees(rad), goal, speed_deg_s=speed, torque_nm=effort)
            for i, (rad, goal, speed, effort) in enumerate(
                zip(measured, goals, speeds, efforts, strict=True))]
    base = dict(position_m=xyz.tolist(), orientation_wxyz=quat.tolist(),
                linear_m_s=linear.tolist(), angular_rad_s=angular.tolist())
    missing = ["target_deg"]
    if all(v is None for v in efforts):
        missing.append("torque_nm")
    if all(v is None for v in speeds):
        missing.append("speed_deg_s")
    if contacts is None:
        missing.extend(["normal_n", "cop_world_m", "contact"])
    return frame("sim", seq, measured_ns, received_ns, rows, contact_summary(contacts, sole_frames),
                 clock="physx", revision=revision, real_time_factor=rate, base=base,
                 com_world_m=com.tolist(), config=config, unsupported=missing)
