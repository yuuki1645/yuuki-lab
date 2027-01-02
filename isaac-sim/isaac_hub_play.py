#!/usr/bin/env python3
"""Isaac Sim manual playback for Ver_002."""
from __future__ import annotations

import json
import math
import os
import socket
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

# Kit のモジュールは SimulationApp 起動後に読み込む。
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "robot_description"))

from ver002_sync import sync_now_ns
from hub_link import MODEL, ISAAC_TCP_HOST, ISAAC_TCP_PORT, JOINT_COUNT, joint_names
from centered_model import PACKAGE, ROOT, prepare
from workbench import Geometry, UPRIGHT, CROUCH, capture, load_pose, reset_robot, save_pose, targets

PHYSICS_HZ = 60

# 位置制御。実機の PD そのものではなく、バー操作が追従するための仮のゲイン。
JOINT_STIFFNESS = 80.0
JOINT_DAMPING = 2.0

@dataclass(frozen=True)
class _PlayModel:
    """この窓が動かす URDF と、変換時に変える当たり判定。"""

    label: str
    urdf: Path
    usd_cache: Path
    usd_names: tuple[str, ...]
    spawn_z_m: float
    collision_from_visuals: bool
    allow_self_collision: bool
    package_name: str
    package_path: Path | None


def _configure():
    urdf, cache, height = prepare()
    return _PlayModel(MODEL, urdf, cache, ("BipedAssembly2.usda", "BipedAssembly2.usd"),
                      height, False, False, PACKAGE, ROOT)


def _self_check(compare=False):
    model = _configure()
    print(model)
    _dof_index(joint_names())
    geometry = Geometry()
    if compare:
        from compare_sample import PhysicsClock
        print("Comparison:", comparison_config(model, geometry), PhysicsClock.__name__)
    print(f"URDF mass={geometry.mass:.4f} kg, free base height (m): "
          f"upright={geometry.height(UPRIGHT):.4f} crouch={geometry.height(CROUCH):.4f}")


def main(compare=False) -> None:
    model = _configure()
    from isaacsim import SimulationApp

    # 先に isaac-sim.bat で GUI を開いたままにしない。このプロセスが窓を持つ。
    simulation_app = SimulationApp({"headless": False, "renderer": "RaytracedLighting"})
    try:
        _run(simulation_app, model, compare)
    finally:
        simulation_app.close()


def _run(simulation_app, model: _PlayModel, compare=False) -> None:
    import omni.kit.app
    import omni.timeline

    ext = omni.kit.app.get_app().get_extension_manager()
    ext.set_extension_enabled_immediate("omni.scene.optimizer.core", True)
    ext.set_extension_enabled_immediate("isaacsim.robot.schema", True)
    ext.set_extension_enabled_immediate("isaacsim.asset.importer.urdf", True)

    from yuuki_panel import Panel

    ext.set_extension_enabled_immediate("isaacsim.util.debug_draw", True)
    panel = Panel()
    geometry = Geometry()
    link = _TcpClient()
    fixed = not compare
    initial = UPRIGHT
    try:
        while simulation_app.is_running():
            initial, fixed = _session(simulation_app, model, panel, geometry, link, fixed, initial, compare)
            if not simulation_app.is_running():
                break
            omni.timeline.get_timeline_interface().stop()
            simulation_app.update()
    finally:
        link._close()
        panel.window.destroy()


def _start_physics(stage, timeline, rigid_api, report_api):
    """Author on the composed stage before Play, including cache hits and rebuilds."""
    feet = ()
    try:
        bodies = {str(p.GetName()): p for p in stage.Traverse()
                  if str(p.GetPath()).startswith("/World/mount/robot/") and p.HasAPI(rigid_api)}
        pair = (bodies["L_Foot"], bodies["R_Foot"])
        for prim in pair:
            report = report_api.Apply(prim)
            if not report:
                raise RuntimeError(f"Cannot apply contact reporting to {prim.GetPath()}")
            # The generated accessor name differs across PhysX schema versions.
            create = getattr(report, "CreateThresholdAttr", None)
            attr = create() if create else report.CreatePhysxContactReportThresholdAttr()
            if not attr.Set(0.0):
                raise RuntimeError(f"Cannot set contact threshold on {prim.GetPath()}")
        feet = tuple(str(p.GetPath()) for p in pair)
        print("[isaac_hub_play] Foot contact reports enabled:", *feet)
    except Exception as exc:
        # Never construct a tensor contact view for a body without its reporter.
        print("[isaac_hub_play] Foot contact setup failed:", exc)
    timeline.play()
    return feet


def _session(simulation_app, model, panel, geometry, link, fixed, initial, compare=False):
    """A fresh physics scene is needed only for a new base type or Kit Stop."""
    import omni.timeline
    import omni.usd
    from pxr import Gf, UsdGeom, UsdLux, UsdPhysics, PhysxSchema
    from isaacsim.asset.importer.urdf.impl import URDFImporter, URDFImporterConfig
    from isaacsim.core.experimental.prims import Articulation
    from yuuki_panel import Overlays

    timeline = omni.timeline.get_timeline_interface()
    kind = "fixed" if fixed else "free"
    panel.mode.text = f"Loading {kind} ..."
    model = replace(model, usd_cache=model.usd_cache / kind,
                    spawn_z_m=model.spawn_z_m if fixed else geometry.height(initial))
    usd_path = _import_urdf(URDFImporter, URDFImporterConfig, model, fixed)
    _build_stage(usd_path, UsdGeom, UsdLux, UsdPhysics, Gf, model)
    for _ in range(10):
        simulation_app.update()
    feet = _start_physics(omni.usd.get_context().get_stage(), timeline,
                          UsdPhysics.RigidBodyAPI, PhysxSchema.PhysxContactReportAPI)
    for _ in range(5):
        simulation_app.update()
    robot = Articulation(_find_articulation_root())
    for _ in range(60):
        simulation_app.update()
        try:
            names = list(map(str, robot.dof_names))
        except Exception:
            continue
        if names:
            break
    else:
        raise RuntimeError("No articulation DOFs")
    mapping = _dof_index(names)
    overlay = Overlays(feet, 1 / PHYSICS_HZ)
    if compare:
        import omni.physx
        from compare_sample import PhysicsClock, sample, read_speeds
        from sim_relay import Follower
        follower = Follower()
        clock = PhysicsClock()
        # Keep the subscription alive for exactly this stage.
        _step_subscription = omni.physx.get_physx_interface().subscribe_physics_step_events(clock.step)
        config = comparison_config(model, geometry)
    last_draw = 0.
    pending = True
    measured = None
    hold = [0.] * JOINT_COUNT
    revision = sync_now_ns() // 1000
    was_connected = False
    was_paused = False
    while simulation_app.is_running():
        if timeline.is_stopped():
            # Do not silently start physics again after Stop.
            panel.mode.text = "Stopped  /  Play to reinitialize"
            while simulation_app.is_running() and timeline.is_stopped():
                simulation_app.update()
                if "pause" in panel.actions:
                    panel.actions.remove("pause")
                    break
            break
        link.poll()
        if was_connected and not link.connected:
            # Return to a known target on disconnect, without teleporting the robot.
            if not compare:
                for ch, dof in mapping.items():
                    hold[dof] = math.radians(initial[ch])
            revision += 1
            if compare:
                follower.suspend()
        was_connected = link.connected
        paused = not timeline.is_playing()
        while panel.actions:
            action = panel.actions.popleft()
            if action == "switch" and compare:
                panel.status.text = "Comparison requires Free base"
                continue
            if action == "switch":
                overlay.clear()
                return initial, not fixed
            if action == "overlay":
                overlay.visible = not overlay.visible
                overlay.clear()
            elif action == "pause":
                paused = not paused
                if paused:
                    timeline.pause()
                else:
                    timeline.play()
            elif action == "reset":
                pending = True
                if paused:
                    panel.status.text = "Reset queued / press Play to apply"
            elif action in ("upright", "crouch", "capture", "load"):
                try:
                    if action == "capture":
                        if measured is None:
                            raise ValueError("No measurements")
                        selected = capture(measured)
                        save_pose(selected)
                    elif action == "load":
                        selected = load_pose()
                    else:
                        selected = UPRIGHT if action == "upright" else CROUCH
                    initial = selected
                    panel.pose.text = "Initial pose: " + ("Saved" if action in ("capture", "load")
                                                         else action.title())
                    panel.status.text = "Press Reset to apply"
                except (OSError, ValueError) as exc:
                    panel.status.text = f"Pose unavailable: {exc}"
        prefix = "COMPARE / " if compare else ""
        panel.mode.text = f"{prefix}{MODEL} / {kind.upper()} / {'Paused' if paused else 'Running'}"
        if paused or not timeline.is_playing():
            was_paused = True
            # Never replay synchronized commands after a pause.
            if compare:
                link.take_messages()
            else:
                link.keep_latest()
            simulation_app.update()
            continue
        if compare and was_paused:
            clock.resume()
            follower.suspend()
            revision += 1
            link.take_messages()
            was_paused = False
        if pending:
            if compare:
                clock.reset()
                follower = Follower()
            revision += 1
            hold = reset_robot(robot, mapping, initial, fixed, geometry.height(initial))
            panel.status.text = "Reset applied"
            pending = False
        for msg in link.take_messages():
            if compare and isinstance(msg, dict) and msg.get("op") == "sim_sync":
                hold = follower.apply(msg, revision, sync_now_ns(), hold, mapping, geometry, robot)
                if follower.ack["status"] == "rejected":
                    panel.status.text = "Sim sync / rejected: " + follower.ack["issue"]
                    continue
                if follower.mode in ("align", "reset", "crouch"):
                    revision += 1
                    clock.reset()
                panel.status.text = "Sim sync / " + follower.mode
                continue
            new = targets(msg, mapping, revision)
            if new is not None:
                hold = new
                if compare:
                    follower = Follower()
        if compare:
            hold = follower.target(hold, sync_now_ns())
            if follower.pin:
                panel.status.text = "Sim sync / pose held (no physics comparison)"
            elif follower.mode == "waiting" and panel.status.text.startswith("Sim sync"):
                panel.status.text = "Sim sync / waiting"
        _apply_targets(robot, hold)
        if compare:
            clock.pace()
        simulation_app.update()
        if not simulation_app.is_running() or timeline.is_stopped():
            continue
        # Kit stays responsive. Restore the cached placement after every step,
        # including frames without network traffic, before reading any telemetry.
        pinned = compare and follower.pin is not None
        if pinned:
            hold = reset_robot(robot, mapping, *follower.pin)
        now = time.monotonic()
        send = link.connected and link.due()
        if not send and now - last_draw < .05:
            continue
        angles = _read_positions(robot, JOINT_COUNT)
        measured = [angles[mapping[i]] for i in range(JOINT_COUNT)]
        effort = [None]*JOINT_COUNT if pinned else _read_torque_nm(robot, mapping)
        if now - last_draw >= .05 or (compare and send):
            last_draw = now
            pos, quat = robot.get_world_poses()
            xyz, wxyz = pos.numpy()[0], quat.numpy()[0]
            velocities = robot.get_velocities()
            velocity = velocities[0].numpy()[0]
            frames, pivots = geometry.frames(measured, xyz, wxyz)
            com = geometry.com(frames)
            loads = overlay.render(com, pivots, effort, geometry.limits, held=pinned)
            panel.update(xyz, velocity, com, loads, effort, geometry.limits)
        if send:
            goals = capture([hold[mapping[i]] for i in range(JOINT_COUNT)])
            packet = dict(op="joints", model=MODEL, rad=measured, sim_time=time.time(),
                          revision=revision, manual_deg=goals,
                          torque_source="projected", torque_nm=effort)
            if compare:
                packet["comparison"] = sample(
                    clock, revision, measured, goals,
                    [None]*JOINT_COUNT if pinned else read_speeds(robot, mapping),
                    effort,
                    None if pinned else overlay.contacts, xyz, wxyz, velocity,
                    velocities[1].numpy()[0], com, config, geometry.sole_frames(frames))
                packet["comparison"].update(pose_held=pinned, sync_ack=follower.ack)
                packet["comparison"]["sync_mode"] = follower.mode
                packet["comparison"]["applied_ns"] = follower.last
            link.send(packet)
    return initial, fixed


def comparison_config(model, geometry):
    from xml.etree import ElementTree
    by_name = {j.get("name"): j.find("limit") for j in ElementTree.parse(model.urdf).findall("joint")}
    return dict(base="free", physics_hz=PHYSICS_HZ, gravity_m_s2=9.81,
                mass_kg=geometry.mass, self_collision=model.allow_self_collision,
                stiffness=JOINT_STIFFNESS, damping=JOINT_DAMPING,
                urdf_effort_nm=geometry.limits.tolist(),
                urdf_velocity_rad_s=[float(by_name[n].get("velocity")) for n in joint_names()])


def _import_urdf(importer_cls, config_cls, model: _PlayModel, fixed: bool) -> str:
    if not model.urdf.is_file():
        raise SystemExit(f"URDF がありません: {model.urdf}")
    model.usd_cache.mkdir(parents=True, exist_ok=True)
    # 変換結果はキャッシュ直下とは限らない（BipedAssembly/BipedAssembly.usda など）。
    cached = [
        path
        for name in model.usd_names
        for path in model.usd_cache.rglob(name)
    ]
    urdf_mtime = model.urdf.stat().st_mtime
    fresh = [path for path in cached if path.stat().st_mtime >= urdf_mtime]
    if fresh:
        chosen = max(fresh, key=lambda path: path.stat().st_mtime)
        print(f"[isaac_hub_play] USD キャッシュを使います: {chosen}")
        return str(chosen)

    config = config_cls()
    config.urdf_path = str(model.urdf)
    config.usd_path = str(model.usd_cache)
    config.fix_base = fixed
    config.merge_fixed_joints = False
    config.joint_target_type = "position"
    config.joint_drive_type = "force"
    config.override_joint_stiffness = JOINT_STIFFNESS
    config.override_joint_damping = JOINT_DAMPING
    # Fusion は URDF の衝突メッシュを使う。見た目の DAE から作ると、
    # 重なった股のホーンまで床や隣のリンクに当たる。
    config.collision_from_visuals = model.collision_from_visuals
    config.allow_self_collision = model.allow_self_collision
    if model.package_path is not None:
        # package://BipedAssembly2_description/meshes/... を、
        # package.xml があるディレクトリへ解決する。
        config.ros_package_paths = [
            {"name": model.package_name, "path": str(model.package_path)}
        ]
    print(f"[isaac_hub_play] URDF を変換します: {model.urdf}")
    output = importer_cls(config).import_urdf()
    if not output:
        raise SystemExit("URDF の変換に失敗しました")
    print(f"[isaac_hub_play] USD {output}")
    return str(output)


def _build_stage(usd_path: str, UsdGeom, UsdLux, UsdPhysics, Gf, model: _PlayModel) -> None:
    """Place the URDF root at the selected clearance."""
    import omni.usd

    omni.usd.get_context().new_stage()
    stage = omni.usd.get_context().get_stage()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    scene = UsdPhysics.Scene.Define(stage, "/World/physicsScene")
    from pxr import PhysxSchema
    PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim()).CreateTimeStepsPerSecondAttr(PHYSICS_HZ)
    scene.CreateGravityDirectionAttr().Set(Gf.Vec3f(0.0, 0.0, -1.0))
    scene.CreateGravityMagnitudeAttr().Set(9.81)

    ground = UsdGeom.Cube.Define(stage, "/World/ground")
    ground.CreateSizeAttr(1.0)
    xf = UsdGeom.Xformable(ground.GetPrim())
    xf.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, -0.05))
    xf.AddScaleOp().Set(Gf.Vec3d(6.0, 6.0, 0.1))
    UsdPhysics.CollisionAPI.Apply(ground.GetPrim())

    sun = UsdLux.DistantLight.Define(stage, "/World/sun")
    sun.CreateIntensityAttr(4000.0)
    sun.CreateAngleAttr(1.0)

    mount = UsdGeom.Xform.Define(stage, "/World/mount")
    robot = stage.DefinePrim("/World/mount/robot", "Xform")
    robot.GetReferences().AddReference(usd_path)
    mount.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, model.spawn_z_m))


def _find_articulation_root() -> str:
    """参照した USD の中で、物理のルートになっている prim を探す。"""
    import omni.usd
    from pxr import UsdPhysics

    stage = omni.usd.get_context().get_stage()
    found: list[str] = []
    for prim in stage.Traverse():
        if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
            found.append(str(prim.GetPath()))
    if not found:
        raise SystemExit("ArticulationRoot が見つかりません。URDF 変換を確認してください。")
    # 固定ベースだと world 側とロボット側の両方が付くことがある。パスが長い方をロボット本体とみなす。
    found.sort(key=len, reverse=True)
    return found[0]


def _dof_index(names: list[str]) -> dict[int, int]:
    """チャンネル番号 → DOF 番号。URDF の関節名で対応づける。"""
    by_name = {name: i for i, name in enumerate(names)}
    mapping: dict[int, int] = {}
    for ch, name in enumerate(joint_names()):
        if name not in by_name:
            print(f"[isaac_hub_play] 関節が USD にありません: {name}")
            continue
        mapping[ch] = by_name[name]
    if len(mapping) != JOINT_COUNT or len(names) != JOINT_COUNT:
        raise ValueError(f"Unexpected DOFs: {names}")
    return mapping


def _read_torque_nm(robot, dof_index) -> list[float | None]:
    """Active effort along each revolute axis, in the same order as rad."""
    try:
        data = robot.get_dof_projected_joint_forces().numpy()
        row = data[0] if data.ndim == 2 else data
        values = [float(row[dof_index[ch]]) for ch in range(JOINT_COUNT)]
        return [v if math.isfinite(v) else None for v in values]
    except (AttributeError, IndexError, RuntimeError, TypeError, ValueError, NotImplementedError):
        return [None] * JOINT_COUNT


def _read_positions(robot, n_dof: int) -> list[float]:
    data = robot.get_dof_positions()
    array = data.numpy()
    row = array[0] if getattr(array, "ndim", 1) == 2 else array
    return [float(row[i]) for i in range(n_dof)]


def _apply_targets(robot, hold_rad: list[float]) -> None:
    import numpy as np

    robot.set_dof_position_targets(np.asarray(hold_rad, dtype=np.float32)[None, :])


class _TcpClient:
    """橋への TCP。切れていてもシミュレーションは止めない。"""

    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._buf = b""
        self._inbox: list[dict] = []
        self._next_try = 0.0
        self._next_send = 0.0
        self.connected = False

    def poll(self) -> None:
        now = time.time()
        if self._sock is None:
            if now < self._next_try:
                return
            self._next_try = now + 1.0
            self._connect()
            return
        try:
            chunk = self._sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            self._close()
            return
        if not chunk:
            self._close()
            return
        self._buf += chunk
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                self._inbox.append(json.loads(text))
            except json.JSONDecodeError:
                print(f"[isaac_hub_play] 壊れた行を捨てました: {text[:80]}")

    def keep_latest(self):
        self._inbox = self._inbox[-1:]

    def take_messages(self) -> list[dict]:
        found = self._inbox
        self._inbox = []
        return found

    def due(self) -> bool:
        """Hub へは 20 Hz まで。物理サブステップごとに送らない。"""
        now = time.time()
        if now < self._next_send:
            return False
        self._next_send = now + 0.05
        return True

    def send(self, payload: dict) -> None:
        if self._sock is None:
            return
        data = (json.dumps(payload) + "\n").encode("utf-8")
        try:
            self._sock.sendall(data)
        except OSError:
            self._close()

    def _connect(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.4)
        try:
            sock.connect((ISAAC_TCP_HOST, ISAAC_TCP_PORT))
        except OSError:
            sock.close()
            return
        sock.setblocking(False)
        self._sock = sock
        self.connected = True
        print(f"[isaac_hub_play] 橋へ接続しました {ISAAC_TCP_HOST}:{ISAAC_TCP_PORT}")

    def _close(self) -> None:
        self.connected = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None
        self._inbox.clear()
        self._buf = b""


if __name__ == "__main__":
    if "--box" in sys.argv:
        raise SystemExit(f"Only {MODEL} is supported")
    if "--self-check" in sys.argv:
        _self_check("--compare" in sys.argv)
        raise SystemExit(0)
    # ISAAC_PATH は isaac-lab と同じ環境変数。未設定でも python.bat 経由なら不要。
    if not os.environ.get("ISAAC_PATH"):
        os.environ["ISAAC_PATH"] = r"C:\isaacsim"
    compare = "--compare" in sys.argv
    if compare:
        sys.argv.remove("--compare")
    main(compare=compare)
