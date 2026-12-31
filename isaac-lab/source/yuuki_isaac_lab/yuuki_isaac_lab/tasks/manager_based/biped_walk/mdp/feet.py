"""床との接触を、左右の足の四隅 kg にする。

実機の DF9-40 と同じく、各隅は 2 kg で頭打ち、0.02 kg 未満は 0。
方策はこの kg だけを見て、シミュの接触点そのものは見ない。
定数は `robot_description/sole_pressure.py` と揃える。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import torch

import isaaclab.utils.math as math_utils
from isaaclab.managers import SceneEntityCfg

if TYPE_CHECKING:
    from isaaclab.assets import Articulation
    from isaaclab.envs import ManagerBasedRLEnv

from .sole_corners import DF9_MAX_KG as DF9_MAX_KG
from .sole_corners import GRAVITY_MPS2, corner_newtons, to_kg

# 足板 0.300 m × 0.170 m の半寸。Fusion の衝突メッシュも、この寸法だった。
# 前が x、左が y。リンク原点ではなく、板の中心を 0 にする。
PLATE_HALF_X_M = 0.150
PLATE_HALF_Y_M = 0.085
# L_FOOT と R_FOOT は同じ向き。+X が左、+Y が下、+Z が後ろ。
# 板の中心は原点から下へ 38 mm、後ろへ 136 mm。ゼロ姿勢の衝突メッシュから測った。
_PLATE_CENTER_LINK_M = (0.0, 0.038, -0.13575)


def foot_corner_kg(
    env: ManagerBasedRLEnv,
    sensor_cfg: SceneEntityCfg,
    sole_cfg: SceneEntityCfg,
    foot_frames=None,
) -> torch.Tensor:
    """左右4隅の kg。形は (環境数, 8)。

    列は左のつま先左・つま先右・かかと左・かかと右、そのあと右足の同じ順。
    接触が無い環境は 0。圧力中心は足裏リンクの座標で表す。
    """
    return pressure_sample(env, sensor_cfg, sole_cfg, foot_frames)[1]


def reset_ver002_scene(env, env_ids, reset_joint_targets=False):
    """A partial auto-reset can fall between reward and observation in one step."""
    from isaaclab.envs.mdp import reset_scene_to_default

    env._ver002_pressure = None
    reset_scene_to_default(env, env_ids, reset_joint_targets=reset_joint_targets)


def _unpack_floor_contacts(matrix, magnitudes, positions, counts, starts, capacity):
    """Expand PhysX's packed floor pairs before reordering the sensor bodies.

    There is one horizontal plane. All normal forces in a pair are parallel:
    use their individual magnitudes for CoP and the filtered resultant for
    direction and total (also zeroed by ContactSensor on reset).
    """
    n, bodies, filters, xyz = matrix.shape
    if (bodies, filters, xyz) != (2, 1, 3) or capacity < 1:
        raise RuntimeError("Ver_002 requires two foot sensors and one floor filter")
    points = positions.reshape(-1, 3)
    loads = magnitudes.reshape(-1)
    if len(loads) != len(points) or not len(loads):
        raise RuntimeError("Invalid PhysX contact buffer size")
    count = counts.reshape(n, bodies, 1).long()
    start = starts.reshape(n, bodies, 1).long()
    slots = torch.arange(capacity, device=matrix.device)
    indices = start + slots
    active = matrix.ne(0).any(dim=-1)
    valid = (slots < count) & active
    safe = indices.clamp(0, len(loads) - 1)
    weights = torch.where(valid, loads[safe].abs(), 0.0)
    xyz_w = torch.where(valid[..., None], points[safe], 0.0)
    total = weights.sum(-1, keepdim=True)
    bad = (count > capacity) | (start < 0) | (start + count > len(loads)) | (total <= 0)
    bad |= ~torch.isfinite(total) | ~torch.isfinite(xyz_w).all(dim=(-1, -2)).unsqueeze(-1)
    # Do not silently assign an incomplete contact patch to the plate center.
    if (active & bad).any():
        raise RuntimeError("Invalid or incomplete Ver_002 floor contact patch")
    share = weights / total.clamp_min(1e-12)
    return matrix * share[..., None], xyz_w


def _foot_contacts(sensor, matrix, dt):
    import warp as wp

    loads, points, _, _, counts, starts = sensor.contact_view.get_contact_data(dt=dt)
    return _unpack_floor_contacts(
        matrix, wp.to_torch(loads), wp.to_torch(points), wp.to_torch(counts),
        wp.to_torch(starts), sensor.cfg.max_contact_data_count_per_prim,
    )


def pressure_sample(env, sensor_cfg, sole_cfg, foot_frames):
    """Return raw and sensor-limited kg. Only v14 uses the reset-aware cache."""
    sensor = env.scene.sensors[sensor_cfg.name]
    if foot_frames is not None:
        key = (env.common_step_counter, sensor_cfg.name, sole_cfg.name,
               sensor_cfg.body_names, sole_cfg.body_names, foot_frames)
        cached = getattr(env, "_ver002_pressure", None)
        if cached is not None and cached[0] == key:
            return cached[1]
    robot: Articulation = env.scene[sole_cfg.name]
    if sensor.data.force_matrix_w is None or (foot_frames is None and sensor.data.contact_pos_w is None):
        raise RuntimeError("足の接触センサに、床で絞った力と接触位置がありません")

    foot_ids = sensor_cfg.body_ids
    sole_ids = sole_cfg.body_ids
    # (環境, 足, フィルタ, 3)。フィルタは床の剛体。
    matrix = sensor.data.force_matrix_w.torch
    if foot_frames is not None:
        forces, points = _foot_contacts(sensor, matrix, env.physics_dt)
        force_w, point_w = forces[:, foot_ids], points[:, foot_ids]
    else:
        force_w = matrix[:, foot_ids]
        point_w = sensor.data.contact_pos_w.torch[:, foot_ids]
    sole_pos = robot.data.body_link_pos_w.torch[:, sole_ids, :]
    sole_quat = robot.data.body_link_quat_w.torch[:, sole_ids, :]

    if foot_frames is not None:
        if not hasattr(env, "_ver002_frames"):
            env._ver002_frames = sole_pos.new_tensor(foot_frames)
        foot_frames_tensor = env._ver002_frames
    else:
        foot_frames_tensor = None
    total, x_cop, y_cop = _sole_load(force_w, point_w, sole_pos, sole_quat, foot_frames_tensor)
    forces = corner_newtons(total, x_cop, y_cop, PLATE_HALF_X_M, PLATE_HALF_Y_M).reshape(-1, 8)
    sample = (forces / GRAVITY_MPS2, to_kg(forces))
    if foot_frames is not None:
        env._ver002_pressure = key, sample
    return sample


def stance_load_kg(
    env: ManagerBasedRLEnv,
    sensor_cfg: SceneEntityCfg,
    sole_cfg: SceneEntityCfg,
    foot_frames=None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """報酬用。左右の合計 kg と、足裏座標の圧力中心 x [m] を返す。"""
    corners = foot_corner_kg(env, sensor_cfg, sole_cfg, foot_frames)
    left = corners[:, 0:4]
    right = corners[:, 4:8]
    left_sum = left.sum(dim=-1)
    right_sum = right.sum(dim=-1)
    # 隅の位置で、kg から圧力中心を戻す。無荷重の足は 0。
    left_x = PLATE_HALF_X_M * (left[:, :2].sum(-1) - left[:, 2:].sum(-1)) / left_sum.clamp(min=1.0e-6)
    right_x = PLATE_HALF_X_M * (right[:, :2].sum(-1) - right[:, 2:].sum(-1)) / right_sum.clamp(min=1.0e-6)
    return left_sum, right_sum, left_x, right_x


def _sole_load(
    force_w: torch.Tensor,
    point_w: torch.Tensor,
    sole_pos: torch.Tensor,
    sole_quat: torch.Tensor,
    foot_frames=None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """ワールドの接触を足裏座標へ移し、上向き成分の合計と圧力中心を返す。

    force_w / point_w の形は (環境, 足, 接触点または旧フィルタ, 3)。
    戻り値はそれぞれ (環境, 足)。
    """
    count_env, count_foot, count_filter, _ = force_w.shape
    flat = count_env * count_foot
    quat = sole_quat.reshape(flat, 4).unsqueeze(1).expand(flat, count_filter, 4).reshape(-1, 4)
    origin = sole_pos.reshape(flat, 3).unsqueeze(1).expand(flat, count_filter, 3).reshape(-1, 3)
    force_local = math_utils.quat_apply_inverse(quat, force_w.reshape(-1, 3))
    point_local = math_utils.quat_apply_inverse(quat, point_w.reshape(-1, 3) - origin)
    if foot_frames is not None:
        # Ver_002 は足リンクの向きが左右で違う。ゼロ姿勢で計測した各足の
        # 中心・前・左・上をリンク座標系で使い、任意姿勢でも同じ四隅を返す。
        frames = torch.as_tensor(foot_frames, device=force_local.device, dtype=force_local.dtype)
        force_local = force_local.reshape(count_env, count_foot, count_filter, 3)
        point_local = point_local.reshape(count_env, count_foot, count_filter, 3)
        center, front_axis, left_axis, up_axis = (
            frames[None, :, i, None, :] for i in range(4)
        )
        valid = torch.isfinite(force_local).all(dim=-1) & torch.isfinite(point_local).all(dim=-1)
        normal = (force_local * up_axis).sum(dim=-1).clamp(min=0.0)
        relative = point_local - center
        forward = (relative * front_axis).sum(dim=-1)
        left = (relative * left_axis).sum(dim=-1)
        # 無接触時の NaN 座標が 0 N * NaN で観測に混ざらないようにする。
        normal = torch.where(valid, normal, torch.zeros_like(normal))
        forward = torch.where(valid, forward, torch.zeros_like(forward))
        left = torch.where(valid, left, torch.zeros_like(left))
    else:
        # リンクの +Y は下なので、床が板を押す上向きは -Y。
        # 板の座標は、前が x（リンクの -Z）、左が y（リンクの +X）。
        center_x = _PLATE_CENTER_LINK_M[0]
        center_z = _PLATE_CENTER_LINK_M[2]
        normal = (-force_local[:, 1]).clamp(min=0.0).reshape(count_env, count_foot, count_filter)
        forward = (center_z - point_local[:, 2]).reshape(count_env, count_foot, count_filter)
        left = (point_local[:, 0] - center_x).reshape(count_env, count_foot, count_filter)
    xy = torch.stack((forward, left), dim=-1)
    total = normal.sum(dim=-1)
    weight = normal.unsqueeze(-1)
    cop = (xy * weight).sum(dim=2) / total.clamp(min=1.0e-6).unsqueeze(-1)
    return total, cop[..., 0], cop[..., 1]
