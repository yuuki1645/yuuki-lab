"""Ver_002 をリセットし、短時間の物理ステップと観測を確認する。学習しない。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from isaaclab.app import AppLauncher

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--num_envs", type=int, default=2)
parser.add_argument("--steps", type=int, default=20)
AppLauncher.add_app_launcher_args(parser)
args = parser.parse_args()
if args.num_envs < 1 or args.steps < 1:
    parser.error("num_envs and steps must be positive")


def main() -> str:
    import gymnasium as gym
    import torch
    import yuuki_isaac_lab.tasks  # noqa: F401
    from yuuki_isaac_lab.assets.robots.yuuki_legs.ver002_geometry import FOOT_NAMES, JOINT_NAMES, MODEL
    from yuuki_isaac_lab.tasks.manager_based.biped_walk.biped_walk_ver002_env_cfg import BipedWalkVer002EnvCfg
    from yuuki_isaac_lab.tasks.manager_based.biped_walk.mdp.rewards import feet_lateral_gap_m
    from yuuki_isaac_lab.tasks.manager_based.biped_walk.ver002_physics import verify_tgs_stage

    from isaaclab.managers import SceneEntityCfg

    cfg = BipedWalkVer002EnvCfg()
    cfg.scene.num_envs = args.num_envs
    if args.device:
        cfg.sim.device = args.device
    env = gym.make("YuukiLab-BipedWalk-Ver002-v0", cfg=cfg)
    try:
        base = env.unwrapped
        if not verify_tgs_stage(base.sim.stage, cfg.sim):
            raise RuntimeError("Ver_002 smoke requires the default TGS external forces setting ON")
        robot = base.scene["robot"]
        assert set(robot.joint_names) == set(JOINT_NAMES), robot.joint_names
        # action term が実際に名前順を守っているか確認する。
        assert tuple(base.action_manager.get_term("joint_pos")._joint_names) == JOINT_NAMES
        assert set(robot.body_names) >= set(FOOT_NAMES), robot.body_names
        sensor = base.scene.sensors["contact_forces"]
        assert sorted(sensor.body_names) == sorted(FOOT_NAMES), sensor.body_names
        assert len(robot.body_names) == 11, robot.body_names
        from pxr import Usd, UsdPhysics
        prim = base.sim.stage.GetPrimAtPath("/World/envs/env_0/Robot")
        feet = set()
        for child in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
            for name in ("newton:selfCollisionEnabled", "physxArticulation:enabledSelfCollisions"):
                attr = child.GetAttribute(name)
                if attr and attr.HasValue() and bool(attr.Get()):
                    raise RuntimeError("self collision is unexpectedly enabled")
            if child.HasAPI(UsdPhysics.CollisionAPI):
                feet.update(name for name in FOOT_NAMES if name in str(child.GetPath()).split("/"))
        assert feet == set(FOOT_NAMES), feet

        obs, _ = env.reset()
        foot_ref = SceneEntityCfg("robot", body_names=list(FOOT_NAMES), preserve_order=True)
        foot_ref.resolve(base.scene)
        centers = cfg.rewards.feet_apart.params["centers_link"]
        gap = feet_lateral_gap_m(base, foot_ref, centers_link=centers)
        assert bool(torch.allclose(gap, torch.full_like(gap, .210), atol=.002)), gap
        # 実際のリンク姿勢を使い、左右で同じつま先左への荷重が得られるか確認。
        from yuuki_isaac_lab.tasks.manager_based.biped_walk.mdp.feet import _sole_load

        from isaaclab.utils.math import quat_apply
        sole_pos = robot.data.body_link_pos_w.torch[:, foot_ref.body_ids, :]
        sole_quat = robot.data.body_link_quat_w.torch[:, foot_ref.body_ids, :]
        frames = sole_pos.new_tensor(cfg.observations.policy.foot_kg.params["foot_frames"])
        center, forward, left, up = (frames[:, i, :].unsqueeze(0).expand_as(sole_pos) for i in range(4))
        point = sole_pos + quat_apply(sole_quat, center + .15*forward + .085*left)
        force = quat_apply(sole_quat, 10.0*up)
        # フィルタの2個目は無接触（0 N、位置は NaN）。
        force_w = torch.stack((force, torch.zeros_like(force)), dim=2)
        point_w = torch.stack((point, torch.full_like(point, float("nan"))), dim=2)
        total, cop_x, cop_y = _sole_load(force_w, point_w, sole_pos, sole_quat,
                                           cfg.observations.policy.foot_kg.params["foot_frames"])
        for sample, target in ((total, 10.), (cop_x, .15), (cop_y, .085)):
            assert torch.allclose(sample, torch.full_like(sample, target), atol=1e-4), sample
        assert obs["policy"].shape[-1] == 38, obs["policy"].shape
        assert obs["critic"].shape[-1] == 14, obs["critic"].shape
        assert base.action_manager.total_action_dim == 10
        action = torch.zeros(env.action_space.shape, device=base.device)
        term = base.action_manager.get_term("joint_pos")
        for sign, idx in ((-1, 0), (1, 1)):
            term.process_actions(torch.full_like(action, 100. * sign))
            limits = torch.tensor([cfg.actions.joint_pos.clip[n][idx] for n in JOINT_NAMES], device=base.device)
            torch.testing.assert_close(term.processed_actions, limits.expand_as(action))
        term.process_actions(action)
        assert torch.isfinite(obs["policy"]).all() and torch.isfinite(obs["critic"]).all()
        contact_seen = False
        peak_kg = 0.0
        for step in range(args.steps):
            obs, reward, terminated, truncated, _ = env.step(action)
            assert torch.isfinite(obs["policy"]).all() and torch.isfinite(obs["critic"]).all()
            assert torch.isfinite(reward).all()
            assert not bool(terminated.any() or truncated.any()), f"reset at step {step+1}"
            load = obs["policy"][:, 16:24]
            assert bool((load >= 0).all() and (load <= 2.0 + 1e-6).all())
            contact_seen |= bool((load.sum(dim=-1) > .02).all())
            peak_kg = max(peak_kg, float(load.sum(dim=-1).mean()))
        if args.steps >= 10:
            assert contact_seen, "no detectable foot contact after falling to the ground"
        root_z = float(robot.data.root_pos_w.torch[:, 2].mean())
        if args.steps >= 20:
            assert abs(root_z - (cfg.scene.robot.init_state.pos[2] - .01)) < .05, root_z
        return (
            f"model={MODEL} feet={sorted(feet)} gap={float(gap.mean()):.4f} m "
            f"root_z={root_z:.4f} m peak_load={peak_kg:.3f} kg"
        )
    finally:
        env.close()


if __name__ == "__main__":
    from ver002_check import run_check

    result = Path(os.environ.get("TEMP", "."), "smoke_biped_walk_ver002.txt")
    run_check("smoke", lambda: AppLauncher(args), main, result)
