"""Opt-in comparison sampling, independent of the manual Hub frame."""
import math
import time

import numpy as np

from ver002_sync import sync_now_ns
from ver002_compare import IDS, SIDES, foot, frame, joint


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


def contact_summary(contacts):
    if contacts is None:
        return {s: foot() for s in SIDES}
    feet = {}
    for side, (load, points, weights) in zip(SIDES, contacts, strict=True):
        if not math.isfinite(load) or load < 0:
            feet[side] = foot()
            continue
        cop = None
        if load > 0:
            xyz = np.average(points, weights=weights, axis=0)
            if np.isfinite(xyz).all():
                cop = xyz.tolist()
        feet[side] = foot(load, cop, load > 0)
    return feet


def read_speeds(robot, mapping):
    try:
        row = robot.get_dof_velocities().numpy().reshape(-1)
        return [math.degrees(row[mapping[i]]) if math.isfinite(row[mapping[i]]) else None
                for i in range(len(IDS))]
    except (AttributeError, RuntimeError, IndexError, NotImplementedError):
        return [None] * len(IDS)


def sample(clock, revision, measured, goals, speeds, efforts, contacts, xyz, quat,
           linear, angular, com, config):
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
    return frame("sim", seq, measured_ns, received_ns, rows, contact_summary(contacts),
                 clock="physx", revision=revision, real_time_factor=rate, base=base,
                 com_world_m=com.tolist(), config=config, unsupported=missing)
