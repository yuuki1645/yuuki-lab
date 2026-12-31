"""全10軸 SM105BL の Ver_002 専用歩行タスク。旧機体の設定とは分離する。"""

from __future__ import annotations

import copy

from isaaclab.actuators import ImplicitActuatorCfg
from isaaclab.managers import SceneEntityCfg
from isaaclab.utils.configclass import configclass

from yuuki_isaac_lab.assets.robots.yuuki_legs.ver002_geometry import (
    DESCRIPTION,
    EFFORT_NM,
    FOOT_NAMES,
    JOINT_NAMES,
    MODEL,
    PACKAGE_NAME,
    SOURCE_URDF,
    VELOCITY_RAD_S,
    command_limits,
    prepare_asset,
)
from yuuki_isaac_lab.assets.robots.yuuki_legs.yuuki_legs_cfg import (
    FUSION_LEGS_CFG,
    JOINT_DAMPING,
    JOINT_STIFFNESS,
    SPAWN_CLEARANCE_M,
    spawn_ver002,
)

from .biped_walk_env_cfg import BipedWalkEnvCfg
from .mdp.feet import reset_ver002_scene
from .ver002_physics import ver002_sim_cfg


@configclass
class BipedWalkVer002EnvCfg(BipedWalkEnvCfg):
    """YuukiLab-BipedWalk-Ver002-v0。報酬・周期は旧タスクのまま比較する。"""

    def __post_init__(self):
        super().__post_init__()
        # 継承した configclass の既定値を mutate しない。
        self.sim = ver002_sim_cfg(self.sim)
        self.scene = copy.deepcopy(self.scene)
        self.actions = copy.deepcopy(self.actions)
        self.observations = copy.deepcopy(self.observations)
        self.rewards = copy.deepcopy(self.rewards)

        asset = prepare_asset()
        geometry = asset.geometry
        print(f"[Ver_002] {MODEL} mass={geometry.mass_kg:.6f} kg source={SOURCE_URDF}", flush=True)
        robot = copy.deepcopy(FUSION_LEGS_CFG)
        robot.spawn.func = spawn_ver002
        robot.spawn.activate_contact_sensors = False  # spawn_ver002 handles nested bodies
        self.scene.contact_forces.prim_path = "{ENV_REGEX_NS}/Robot/(L_Foot|R_Foot)"
        self.scene.contact_forces.max_contact_data_count_per_prim = 16
        self.events = copy.deepcopy(self.events)
        self.events.reset_scene_to_default.func = reset_ver002_scene
        robot.spawn.asset_path = str(asset.urdf)
        robot.spawn.usd_dir = str(asset.usd_dir)
        robot.spawn.ros_package_paths = [{"name": PACKAGE_NAME, "path": str(DESCRIPTION)}]
        robot.init_state.pos = (0.0, 0.0, geometry.sole_below_origin_m + SPAWN_CLEARANCE_M)
        # 以前の RDS 6 軸 / SM105 4 軸を混在させない。ゲインは従来の仮値。
        robot.actuators = {
            "sm105bl": ImplicitActuatorCfg(
                joint_names_expr=list(JOINT_NAMES),
                stiffness=JOINT_STIFFNESS,
                damping=JOINT_DAMPING,
                effort_limit_sim=EFFORT_NM,
                velocity_limit_sim=VELOCITY_RAD_S,
            ),
        }
        self.scene.robot = robot
        # 新機体の簡易衝突箱は隣接部に重なりがある。旧 Fusion と同様に自己衝突は無効。
        # 関節名で順序を固定し、方策・行動・批評家で共通（右5、左5）。
        self.actions.joint_pos.joint_names = list(JOINT_NAMES)
        self.actions.joint_pos.preserve_order = True
        self.actions.joint_pos.clip = command_limits(geometry)
        self.observations.policy.joint_pos.params["asset_cfg"] = SceneEntityCfg(
            "robot", joint_names=list(JOINT_NAMES), preserve_order=True
        )
        self.observations.critic.joint_vel.params["asset_cfg"] = SceneEntityCfg(
            "robot", joint_names=list(JOINT_NAMES), preserve_order=True
        )
        # L_FOOT/R_FOOT は旧機体用。新機体は L_Foot/R_Foot。
        for term in (
            self.observations.policy.foot_kg,
            self.rewards.stance,
            self.rewards.heel_to_toe,
        ):
            for key in ("sensor_cfg", "sole_cfg"):
                term.params[key].body_names = list(FOOT_NAMES)
            term.params["foot_frames"] = geometry.foot_frames
        apart = self.rewards.feet_apart.params
        apart["asset_cfg"].body_names = list(FOOT_NAMES)
        apart["centers_link"] = tuple(frame[0] for frame in geometry.foot_frames)
        # 元の目標は内側 40 mm。形状は実測で確認済み。
        apart["plate_width_m"] = geometry.plate_width_m
        apart["target_y_m"] = geometry.plate_width_m + 0.04

        if asset.missing_visuals:
            print("[Ver_002] DAE missing; showing collision meshes for: "
                  + ", ".join(asset.missing_visuals), flush=True)


@configclass
class BipedWalkVer002EnvCfg_PLAY(BipedWalkVer002EnvCfg):
    """1体の再生。旧機体向け Hub テレメトリは送らない。"""

    def __post_init__(self):
        super().__post_init__()
        self.commands = copy.deepcopy(self.commands)
        self.scene.num_envs = 1
        self.commands.base_velocity.class_type = (
            "yuuki_isaac_lab.tasks.manager_based.biped_walk.mdp.stick_command:Ver002StickWalkCommand"
        )
