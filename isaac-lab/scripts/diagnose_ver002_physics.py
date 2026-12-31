"""Record v14 USD, runtime parameters and pressure traces without training."""

import argparse
import csv
import json
import math
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from unittest.mock import patch


def inventory(base, cfg):
    from pxr import Usd, UsdPhysics

    root = base.sim.stage.GetPrimAtPath("/World/envs/env_0/Robot")
    prims = []
    for prim in Usd.PrimRange(root, Usd.TraverseInstanceProxies()):
        prims.append(
            dict(
                path=str(prim.GetPath()),
                type=prim.GetTypeName(),
                rigid=prim.HasAPI(UsdPhysics.RigidBodyAPI),
                collision=prim.HasAPI(UsdPhysics.CollisionAPI),
                articulation=prim.HasAPI(UsdPhysics.ArticulationRootAPI),
                report="PhysxContactReportAPI" in prim.GetAppliedSchemas(),
            )
        )
    robot = base.scene["robot"]
    data = robot.data
    fields = (
        "body_mass",
        "body_com_pos_b",
        "body_com_quat_b",
        "body_inertia",
        "joint_pos_limits",
        "joint_effort_limits",
        "joint_vel_limits",
        "joint_stiffness",
        "joint_damping",
    )
    physical = {name: getattr(data, name).torch[0].detach().cpu().tolist() for name in fields}
    return dict(
        prims=prims,
        bodies=robot.body_names,
        joints=robot.joint_names,
        sensor_bodies=base.scene.sensors["contact_forces"].body_names,
        action_order=base.action_manager.get_term("joint_pos")._joint_names,
        command_rad=cfg.actions.joint_pos.clip,
        **physical,
    )


def validate_joint_order(report, joint_ids, expected):
    """Verify the physical columns and the action term's actual destination indices."""
    joints = report["joints"]
    actions = report["action_order"]
    if len(joints) != len(expected) or set(joints) != set(expected):
        raise RuntimeError(f"Unexpected physical joint names: {joints}")
    if tuple(actions) != tuple(expected):
        raise RuntimeError(f"Unexpected action order: {actions}")
    indices = list(range(len(joints)))[joint_ids] if isinstance(joint_ids, slice) else list(joint_ids)
    if indices != [joints.index(name) for name in actions]:
        raise RuntimeError(f"Action joint IDs {indices} do not map {actions} to physical order {joints}")


def trace_row(base, term, pressure_sample, foot_params, torch):
    data = base.scene["robot"].data
    raw, kg = pressure_sample(base, **foot_params)
    # Capture one representative instance. Keep tensors on device until the run ends.
    values = [
        data.root_pos_w.torch[0],
        data.root_link_lin_vel_w.torch[0],
        data.joint_pos.torch[0],
        data.joint_vel.torch[0],
        # ArticulationData scatters actuator estimates into robot.joint_names order.
        data.applied_torque.torch[0],
        term.processed_actions[0],
        raw[0],
        kg[0],
    ]
    for field, row, width in zip(
        ("root", "velocity", "q", "qd", "applied_torque", "target", "raw_kg", "kg"),
        values,
        (3, 3, 10, 10, 10, 10, 8, 8),
        strict=True,
    ):
        if row.shape != (width,):
            raise RuntimeError(f"Unexpected {field} trace shape: {tuple(row.shape)}, expected ({width},)")
    return torch.cat(values)


def save_trace(folder, report, records, torch):
    fields = [f"{p}_{a}" for p in ("root_m", "velocity_mps") for a in "xyz"]
    fields += [f"{p}_{j}" for p in ("q_rad", "qd_rad_s", "estimated_torque_nm") for j in report["joints"]]
    fields += [f"target_rad_{j}" for j in report["action_order"]]
    fields += [
        f"{p}_{foot}_{corner}"
        for p in ("raw_kg", "kg")
        for foot in ("L", "R")
        for corner in ("TL", "TR", "BL", "BR")
    ]
    samples = torch.stack(records).cpu()
    with (folder / "env0.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["seconds", *fields])
        for i, row in enumerate(samples.tolist(), 1):
            if len(row) != len(fields):
                raise RuntimeError("Unexpected trace dimensions")
            writer.writerow([i * report["step_dt"], *row])
    steady = samples[len(samples) // 2 :]
    speed = steady[:, 3:6].norm(dim=1)
    report["env0_second_half"] = dict(
        speed_rms_mps=speed.square().mean().sqrt().item(),
        speed_max_mps=speed.max().item(),
        drift_m=(steady[-1, :3] - steady[0, :3]).norm().item(),
        raw_mean_kg=steady[:, -16:-8].sum(-1).mean().item(),
        measured_mean_kg=steady[:, -8:].sum(-1).mean().item(),
        saturation_fraction=(steady[:, -8:] >= 2.0).float().mean().item(),
    )


def configure_tgs(cfg, mode):
    if mode == "default":
        return
    if cfg.sim.physics is None:
        from isaaclab_physx.physics.physx_manager_cfg import PhysxCfg

        cfg.sim.physics = PhysxCfg()
    if cfg.sim.physics.solver_type != 1:
        raise RuntimeError("The TGS comparison requires PhysX solver_type=1")
    cfg.sim.physics.enable_external_forces_every_iteration = mode == "on"


def pose_degrees(pose):
    # +X forward, +Y left. Roll axes are mirrored. Compensate at the ankles
    # so the plates remain horizontal in the nominal kinematic pose.
    pitch = {"forward": 2.0, "backward": -2.0}.get(pose, 0.0)
    roll = {"left": 2.0, "right": -2.0}.get(pose, 0.0)
    if pose == "crouch":
        return [0.0, -12.0, 24.0, -12.0, 0.0] * 2
    return [roll, pitch, 0.0, -pitch, -roll, -roll, pitch, 0.0, -pitch, roll]


def physics_row(data, torch):
    # All arrays here are in physical joint order. cat snapshots the mutable
    # PhysX buffers without a device-to-host transfer during stepping.
    return torch.cat(
        [
            getattr(data, name).torch[0]
            for name in (
                "root_link_pos_w",
                "joint_pos",
                "root_link_lin_vel_w",
                "joint_vel",
                "joint_pos_target",
                "applied_torque",
            )
        ]
    )


@contextmanager
def record_substeps(base, samples, torch):
    # The recorder_manager hook runs BEFORE scene.update in beta2.patch1.
    # Wrap only this diagnostic scene, after its articulation caches advance.
    scene = base.scene
    original = scene.update
    data = scene["robot"].data
    samples.append(physics_row(data, torch))

    def update(dt):
        original(dt=dt)
        if not math.isclose(dt, base.physics_dt):
            raise RuntimeError("Expected one scene update per physics step")
        samples.append(physics_row(data, torch))

    with patch.object(scene, "update", update):
        yield


def save_physics(folder, report, samples, torch):
    joints = report["joints"]
    dt = report["dt"]
    x = torch.stack(samples).cpu().double()
    if x.shape != (1 + report["steps"] * report["decimation"], 46) or not torch.isfinite(x).all():
        raise RuntimeError(f"Invalid physics samples: {x.shape}")
    pos, velocity, target, torque = x.split([13, 13, 10, 10], dim=1)
    fd = pos.diff(dim=0) / dt
    # Drive estimates correspond to pre-integration state, with the new target.
    kp = x.new_tensor(report["joint_stiffness"])
    kd = x.new_tensor(report["joint_damping"])
    limit = x.new_tensor(report["joint_effort_limits"])
    spring = kp * (target[1:] - pos[:-1, 3:])
    pd = (spring - kd * velocity[:-1, 3:]).clamp(-limit, limit)
    pd_fd = (spring - kd * fd[:, 3:]).clamp(-limit, limit)
    error = velocity[1:] - fd
    fields = []
    for label, names in (
        ("root_m", "xyz"),
        ("q_rad", joints),
        ("velocity_mps", "xyz"),
        ("qd_rad_s", joints),
        ("target_rad", joints),
        ("estimated_torque_nm", joints),
        ("fd_mps", "xyz"),
        ("fd_rad_s", joints),
        ("pd_pre_nm", joints),
        ("pd_fd_nm", joints),
    ):
        fields.extend(f"{label}_{name}" for name in names)
    rows = torch.cat((x[1:], fd, pd, pd_fd), dim=1)
    with (folder / "physics_env0.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["seconds", *fields])
        for i, row in enumerate(rows.tolist(), 1):
            writer.writerow([i * dt, *row])
    steady = slice(len(fd) // 2, None)

    def rms(value):
        return value[steady].square().mean(0).sqrt()

    def by_joint(values):
        return dict(zip(joints, values.tolist(), strict=True))

    report["physics_env0_second_half"] = dict(
        samples=len(fd[steady]),
        root_velocity_error_rms_mps=rms(error[:, :3]).norm().item(),
        root_fd_speed_rms_mps=rms(fd[:, :3]).norm().item(),
        joint_velocity_error_rms_rad_s=by_joint(rms(error[:, 3:])),
        joint_position_error_rms_rad=by_joint(rms(target[1:] - pos[1:, 3:])),
        torque_peak_nm=by_joint(torque[1:][steady].abs().amax(0)),
        torque_minus_pd_pre_rms_nm=by_joint(rms(torque[1:] - pd)),
        torque_minus_pd_fd_rms_nm=by_joint(rms(torque[1:] - pd_fd)),
    )


def summarize_support(report, records, com_rows, torch):
    raw = torch.stack(records).cpu()[:, -16:-8].reshape(-1, 2, 4)
    com = torch.stack(com_rows).cpu()
    if not torch.isfinite(raw).all() or not torch.isfinite(com).all():
        raise RuntimeError("Invalid pressure or center of mass")
    total = raw.sum((1, 2))
    front = raw[:, :, :2].sum((1, 2)) / total.clamp_min(1e-6)
    left = raw[:, 0].sum(1) / total.clamp_min(1e-6)
    tail = slice(len(raw) // 2, None)
    support = report["support_env0"] = dict(
        front_fraction=front[tail].mean().item(),
        left_fraction=left[tail].mean().item(),
        raw_corner_mean_kg=raw[tail].mean(0).tolist(),
        mean_mass_error_kg=total[tail].mean().item() - sum(report["body_mass"]),
    )
    pose = report["pose"]
    if pose in ("upright", "crouch"):
        return
    # Hold upright for the first second; compare its last 0.5 s to the final second.
    hz = round(1 / report["step_dt"])
    before, after = slice(hz // 2, hz), slice(-hz, None)
    axis = 0 if pose in ("forward", "backward") else 1
    sign = 1 if pose in ("forward", "left") else -1
    fraction = front if axis == 0 else left
    shift = sign * (com[after, axis].mean() - com[before, axis].mean()).item()
    change = sign * (fraction[after].mean() - fraction[before].mean()).item()
    support.update(
        directed_com_shift_m=shift,
        directed_load_fraction_change=change,
        direction_ok=shift > 0.001 and change > 0.005 and bool((total[after] > 0.02).all()),
    )


def run(args, benchmark):
    import gymnasium as gym
    import torch
    import yuuki_isaac_lab.tasks  # noqa: F401
    from yuuki_isaac_lab.assets.robots.yuuki_legs.ver002_geometry import (
        EXPECTED_MASS_KG,
        FOOT_NAMES,
        JOINT_NAMES,
        MODEL,
        SOURCE_URDF,
    )
    from yuuki_isaac_lab.tasks.manager_based.biped_walk.biped_walk_ver002_env_cfg import BipedWalkVer002EnvCfg
    from yuuki_isaac_lab.tasks.manager_based.biped_walk.mdp.feet import pressure_sample

    cfg = BipedWalkVer002EnvCfg()
    configure_tgs(cfg, args.tgs)
    cfg.seed = args.seed
    cfg.scene.num_envs = args.num_envs
    if args.device:
        cfg.sim.device = args.device
    folder = args.output / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    print(f"Ver_002 report: {folder}", flush=True)
    env = gym.make("YuukiLab-BipedWalk-Ver002-v0", cfg=cfg)
    try:
        base = env.unwrapped
        term = base.action_manager.get_term("joint_pos")
        device = torch.device(base.device)
        cuda = device.type == "cuda"
        scene = base.sim.stage.GetPrimAtPath(cfg.sim.physics_prim_path)
        flag = scene.GetAttribute("physxScene:enableExternalForcesEveryIteration").Get()
        if args.tgs != "default" and flag != (args.tgs == "on"):
            raise RuntimeError(f"TGS setting not applied: requested={args.tgs} USD={flag}")
        report = dict(
            tgs_requested=args.tgs,
            enable_external_forces_every_iteration=flag,
            model=MODEL,
            urdf=str(SOURCE_URDF),
            seed=args.seed,
            device=str(device),
            gpu=torch.cuda.get_device_name(device) if cuda else None,
            torch=torch.__version__,
            num_envs=args.num_envs,
            steps=args.steps,
            pose=args.pose,
            benchmark=benchmark,
            dt=cfg.sim.dt,
            decimation=cfg.decimation,
            step_dt=base.step_dt,
        )
        env.reset()
        report.update(inventory(base, cfg))
        output = folder / "report.json"
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        validate_joint_order(report, term._joint_ids, JOINT_NAMES)
        if (
            set(report["sensor_bodies"]) != set(FOOT_NAMES)
            or len(report["sensor_bodies"]) != 2
            or len(report["bodies"]) != 11
            or not math.isclose(sum(report["body_mass"]), EXPECTED_MASS_KG, abs_tol=0.001)
        ):
            raise RuntimeError(f"Verify physical inventory in {output}")
        actions = torch.zeros(env.action_space.shape, device=device)
        target = actions.new_tensor(pose_degrees(args.pose)).deg2rad() / cfg.actions.joint_pos.scale
        shift = args.pose not in ("upright", "crouch")
        physics, com_rows = [], []
        masses = actions.new_tensor(report["body_mass"])
        # Exercise clipping without applying out-of-range commands to the simulator.
        for sign, bound in ((-1, 0), (1, 1)):
            term.process_actions(torch.full_like(actions, sign * 100.0))
            expected = torch.tensor([report["command_rad"][j][bound] for j in JOINT_NAMES], device=device)
            torch.testing.assert_close(term.processed_actions, expected.expand_as(actions))
        term.process_actions(actions)
        if benchmark:
            for _ in range(10):
                env.step(actions)
            env.reset()
        if cuda:
            torch.cuda.synchronize(device)
            torch.cuda.reset_peak_memory_stats(device)
        contact = torch.zeros(args.num_envs, device=device, dtype=torch.bool)
        records = []
        resets = torch.zeros((), device=device, dtype=torch.long)
        valid = torch.ones((), device=device, dtype=torch.bool)
        start = time.perf_counter()
        with record_substeps(base, physics, torch) if not benchmark else nullcontext():
            for i in range(args.steps):
                if args.pose != "upright":
                    ramp = min(1.0, max(0.0, (i + 1) * base.step_dt - float(shift)))
                    actions = target.expand_as(actions) * ramp
                obs, reward, terminated, truncated, _ = env.step(actions)
                contact |= obs["policy"][:, 16:24].sum(-1) > 0.02
                resets += (terminated | truncated).sum()
                valid &= (
                    torch.isfinite(reward).all()
                    & torch.isfinite(obs["policy"]).all()
                    & torch.isfinite(obs["critic"]).all()
                )
                if not benchmark:
                    centers = base.scene["robot"].data.body_com_pos_w.torch[0]
                    com_rows.append((centers * masses[:, None]).sum(0) / masses.sum())
                    records.append(
                        trace_row(
                            base,
                            term,
                            pressure_sample,
                            base.observation_manager.cfg.policy.foot_kg.params,
                            torch,
                        )
                    )
        if cuda:
            torch.cuda.synchronize(device)
            report["torch_peak_bytes"] = torch.cuda.max_memory_allocated(device)
        elapsed = time.perf_counter() - start
        report.update(
            seconds=elapsed,
            env_steps_per_second=args.num_envs * args.steps / elapsed,
            resets=resets.item(),
            finite=valid.item(),
            environments_with_contact=int(contact.sum()),
        )
        if records:
            save_trace(folder, report, records, torch)
            save_physics(folder, report, physics, torch)
            summarize_support(report, records, com_rows, torch)
        output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        print(
            f"Ver_002 {args.pose}: {report['env_steps_per_second']:.1f} env steps/s, resets={resets.item()}"
        )
        if shift and not report["support_env0"]["direction_ok"]:
            raise RuntimeError(f"Insufficient or reversed weight transfer; inspect {output}")
        if not valid.item() or resets.item() or (args.steps >= 10 and not contact.all()):
            raise RuntimeError(f"Nonfinite data, missing contact or reset; inspect {output}")
    finally:
        env.close()


def main(benchmark=False):
    from isaaclab.app import AppLauncher

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--num_envs", type=int, default=16 if benchmark else 2)
    parser.add_argument("--steps", type=int, default=150)
    poses = (
        ("upright", "crouch") if benchmark else ("upright", "crouch", "forward", "backward", "left", "right")
    )
    parser.add_argument("--pose", choices=poses, default="upright")
    parser.add_argument("--tgs", choices=("default", "off", "on"), default="default")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).resolve().parents[1] / "outputs/ver002_physics"
    )
    AppLauncher.add_app_launcher_args(parser)
    args = parser.parse_args()
    if args.num_envs < 1 or not 1 <= args.steps < 300:
        parser.error("num_envs must be positive; use 1..299 steps to avoid the 10 s timeout")
    if args.pose not in ("upright", "crouch") and args.steps < 120:
        parser.error("weight transfer requires at least 120 steps")
    from ver002_check import run_check

    label = "benchmark" if benchmark else f"diagnose {args.pose}"
    run_check(label, lambda: AppLauncher(args), lambda: run(args, benchmark))


if __name__ == "__main__":
    main()
