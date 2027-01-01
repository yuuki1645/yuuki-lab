#!/usr/bin/env python3
"""robotics-hub と Isaac 再生スクリプトのあいだに立つ橋。

Hub とは実機と同じ Socket.IO イベント（m5/frame, m5/cmd, m5/control）。
ポートは 8795。--compare-peer 指定時のみ実機ブリッジから専用経路で同期する。

Isaac とは 127.0.0.1:8796 の TCP で JSON を 1 行ずつやり取りする。
度とラジアンの変換はここだけで行う。Isaac 側に flask は入れない。

歩行再生（YuukiLab-BipedWalk-Play）は、関節の実測に加えて方策の目標角
（cmd_rad）と左スティック（stick）を送る。このとき画面の「指令」は
方策の目標角になる。橋が返す目標は歩行側では関節に書かない。
歩行再生はさらに policy（重力、角速度、位相、直前の生出力）を付ける。
全10軸とも直立は 0°。手動指令は Ver_002 の接続中のみ受ける。
"""
import json
import logging
import math
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

# プロジェクトルートから `python isaac-sim/isaac_hub_bridge.py` しても読めるようにする。
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "robot_description"))

from flask import Flask
from flask_socketio import SocketIO, emit

from ver002_sync import sync_now_ns
from ver002_compare import EVENT as COMPARE_EVENT, valid_sim
from hub_link import (
    HUB_PORT,
    ISAAC_TCP_HOST,
    ISAAC_TCP_PORT,
    JOINT_COUNT,
    MODEL,
    valid_target,
    joint_deg_to_rad,
    joint_names,
    joint_rad_to_deg,
)

LOG = logging.getLogger("isaac_hub_bridge")


def _as_foot(value: Any) -> dict | None:
    """Isaac が付けた足裏1枚。四隅が無いものは欠測にする。"""
    if not isinstance(value, dict):
        return None
    if not isinstance(value.get("corners"), dict):
        return None
    return value


def _as_cmd_rad(value: Any) -> list[float | None] | None:
    """方策の目標角 [rad]。関節数が違う行は、スライダーの指令のままにする。"""
    if not isinstance(value, list) or len(value) != JOINT_COUNT:
        return None
    parsed: list[float | None] = []
    for item in value:
        if item is None:
            parsed.append(None)
            continue
        try:
            parsed.append(float(item))
        except (TypeError, ValueError):
            return None
    return parsed


def _as_drive(value: Any, stick: dict | None) -> str | None:
    """画面が手動操作と歩行再生を分けて読む印。未知の値は捨てる。"""
    if value == "heel":
        return "heel"
    if value == "walk" or stick is not None:
        return "walk"
    return None


def _hello(drive: str | None, has_stick: bool) -> str:
    """状態行の一文。実機の補正角と、シミュの関節角を取り違えない。"""
    if drive == "heel":
        return "手動の踵操作。指令は目標角、補正（シミュ）は今の関節角。電圧・電流は未計測。"
    if drive == "walk" or has_stick:
        return "歩行再生。指令は方策の目標角、補正（シミュ）は今の関節角。電圧・電流は未計測。"
    return "Isaac Sim · SM105BL × 10 · 直立 0° · 電圧と電流は未計測"


def _as_vec(value: Any, n: int, allow_none: bool = False) -> list[float | None] | None:
    """長さが決まった数値の列。壊れた要素が1つでもあれば、列ごと捨てる。"""
    if not isinstance(value, list) or len(value) != n:
        return None
    parsed: list[float | None] = []
    for item in value:
        if item is None and allow_none:
            parsed.append(None)
            continue
        try:
            parsed.append(float(item))
        except (TypeError, ValueError):
            return None
    return parsed


def _as_policy(value: Any) -> dict | None:
    """方策が見ている量。関節の度にはしない。度は cmd と corr が持つ。

    last_action は生の出力で、画面の関節順。目標角そのものではない。
    """
    if not isinstance(value, dict):
        return None
    gravity = _as_vec(value.get("gravity"), 3)
    ang_vel = _as_vec(value.get("ang_vel"), 3)
    last_action = _as_vec(value.get("last_action"), JOINT_COUNT, allow_none=True)
    if gravity is None or ang_vel is None or last_action is None:
        return None
    try:
        policy = {
            "gravity": gravity,
            "ang_vel": ang_vel,
            "phase_sin": float(value["phase_sin"]),
            "phase_cos": float(value["phase_cos"]),
            "period_s": float(value.get("period_s") or 2.0),
            "vx": float(value["vx"]),
            "yaw": float(value["yaw"]),
            "action_scale": float(value.get("action_scale") or 0.25),
            "last_action": last_action,
        }
    except (KeyError, TypeError, ValueError):
        return None
    return policy


def _as_stick(value: Any) -> dict | None:
    """左スティック。x は右が正、y は奥が正。vx は方策へ渡した前進 [m/s]。"""
    if not isinstance(value, dict):
        return None
    try:
        stick = {
            "x": float(value["x"]),
            "y": float(value["y"]),
            "vx": float(value["vx"]),
            "max_vx": float(value.get("max_vx") or 0.2),
            "dead_zone": float(value.get("dead_zone") or 0.15),
        }
    except (KeyError, TypeError, ValueError):
        return None
    return stick

# Hub が既に購読しているイベント名。画面側は実機と同じコードで描く。
EVT_HELLO = "m5/hello"
EVT_FRAME = "m5/frame"
EVT_CONTROL = "m5/control"
EVT_STATUS = "m5/status"
EVT_CMD = "m5/cmd"


class Bridge:
    """指令（度）と計測（ラジアン）を保持し、両側へ配る。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.relay = None
        self.manual = False
        self.cmd_deg = [0.0] * JOINT_COUNT
        self.revision = None
        # Isaac から届いた関節角（rad）。未接続のあいだは None。
        self.meas_rad: list[float | None] = [None] * JOINT_COUNT
        # 右足は実機と同じ frame.foot。左足は実機に基板が無いので、Isaac のときだけ入る。
        self.foot: dict | None = None
        self.torque_source = None
        self.torque_nm = None
        self.foot_left: dict | None = None
        # 歩行再生だけが載せる。バー操作の isaac_hub_play は None のまま。
        # policy_cmd_rad があると、画面の「指令」はスライダーではなく方策の目標角になる。
        self.policy_cmd_rad: list[float | None] | None = None
        self.stick: dict | None = None
        # 歩行再生だけ。重力・角速度・位相・直前の生出力。バー操作では None。
        self.policy: dict | None = None
        # "heel" は手動の踵操作、"walk" は歩行再生。バー操作の再生は None。
        self.drive: str | None = None
        self.sim_time = 0.0
        self.isaac_connected = False
        self.seq = 0
        self._isaac_send: Any = None
        self._socketio: SocketIO | None = None

    def set_emitters(self, socketio: SocketIO, isaac_send) -> None:
        self._socketio = socketio
        self._isaac_send = isaac_send

    def on_isaac_line(self, line: str) -> None:
        """Isaac からの 1 行。関節角を覚えて Hub へフレームを出す。"""
        received_ns = sync_now_ns()
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            LOG.warning("Isaac からの JSON が壊れています: %s", line[:120])
            return
        if not isinstance(msg, dict) or msg.get("op") != "joints":
            return
        rads = msg.get("rad")
        if not isinstance(rads, list) or len(rads) != JOINT_COUNT:
            return
        if not all(type(r) in (float, int) and abs(r) < 100 for r in rads):
            return
        with self._lock:
            self.meas_rad = [float(v) for v in rads]
            self.sim_time = float(msg.get("sim_time") or 0.0)
            source = msg.get("torque_source")
            self.torque_source = source if source in ("projected", "estimated") else None
            values = msg.get("torque_nm")
            self.torque_nm = [
                float(v) if type(v) in (float, int) and abs(v) < math.inf else None
                for v in values
            ] if isinstance(values, list) and len(values) == JOINT_COUNT else None
            self.foot = _as_foot(msg.get("foot"))
            self.foot_left = _as_foot(msg.get("foot_left"))
            # 歩行再生は方策の目標角とスティックを付ける。無い行はバー操作の再生。
            # 手動の踵操作は drive=heel。スティックは歩行用なので付けない。
            self.policy_cmd_rad = _as_cmd_rad(msg.get("cmd_rad"))
            self.stick = _as_stick(msg.get("stick"))
            # キーが無い行（バー操作、手動の踵）では、前の歩行の観測を残さない。
            self.policy = _as_policy(msg.get("policy")) if "policy" in msg else None
            self.drive = _as_drive(msg.get("drive"), self.stick)
            self.manual = (msg.get("model") == MODEL and self.drive is None
                           and self.policy_cmd_rad is None and self.stick is None
                           and self.policy is None)
            # A reset changes all targets at once. Import once per revision so
            # delayed feedback cannot overwrite a subsequent slider command.
            revision = msg.get("revision")
            degrees = msg.get("manual_deg")
            if (self.manual and type(revision) is int and (self.relay or revision != self.revision)
                    and isinstance(degrees, list) and len(degrees) == JOINT_COUNT
                    and all(valid_target(i, x) for i, x in enumerate(degrees))):
                self.cmd_deg = list(degrees)
                self.revision = revision
            self.isaac_connected = True
            self.seq += 1
            comparison = msg.get("comparison") if self.manual else None
            frame = self._frame_locked()
            control = self._control_locked()
            status = self._status_locked()
        self._emit(EVT_FRAME, frame)
        self._emit(EVT_CONTROL, control)
        self._emit(EVT_STATUS, status)

        packet = None
        if comparison is not None and valid_sim(comparison, revision):
            packet = dict(comparison, bridge_received_ns=received_ns)
            self._emit(COMPARE_EVENT, packet)
        if self.relay:
            self.relay.update(packet)

    def on_hub_cmd(self, payload: dict) -> None:
        with self._lock:
            if self.relay or not self.manual or payload.get("model") != MODEL:
                return
            if payload.get("op") == "joint":
                ch, deg = payload.get("ch"), payload.get("deg")
                if not valid_target(ch, deg):
                    return
                self.cmd_deg[ch] = float(deg)
            elif payload.get("op") == "home":
                self.cmd_deg = [0.0] * JOINT_COUNT
            else:
                return
            control = self._control_locked()
            targets = self._targets_locked()
        self._emit(EVT_CONTROL, control)
        if self._isaac_send is not None:
            self._isaac_send(targets)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "status": self._status_locked(),
                "control": self._control_locked(),
                "frame": self._frame_locked(),
            }

    def mark_isaac(self, connected: bool) -> None:
        if self.relay:
            self.relay.update(None)
        with self._lock:
            self.revision = None
            self.isaac_connected = connected
            self.manual = False
            self.cmd_deg = [0.0] * JOINT_COUNT
            if not connected:
                self.meas_rad = [None] * JOINT_COUNT
                self.foot = None
                self.foot_left = None
                self.torque_source = self.torque_nm = None
                self.policy_cmd_rad = None
                self.stick = None
                self.policy = None
                self.drive = None
            status = self._status_locked()
        self._emit(EVT_STATUS, status)

    def _targets_locked(self) -> dict:
        rad = [joint_deg_to_rad(ch, deg) for ch, deg in enumerate(self.cmd_deg)]
        return {"op": "targets", "model": MODEL, "names": joint_names(), "rad": rad, "revision": self.revision}

    def _control_locked(self) -> dict:
        return {"cmd": list(self.cmd_deg), "out": [True] * JOINT_COUNT}

    def _frame_locked(self) -> dict:
        corr = [None if r is None else joint_rad_to_deg(i, r)
                for i, r in enumerate(self.meas_rad)]
        raw = unwrap = [None] * JOINT_COUNT
        mag = agc = [255] * JOINT_COUNT
        if self.policy_cmd_rad is not None:
            cmd = [
                None if rad is None else joint_rad_to_deg(ch, rad)
                for ch, rad in enumerate(self.policy_cmd_rad)
            ]
        else:
            cmd = list(self.cmd_deg)
        mask = (1 << JOINT_COUNT) - 1
        # 電圧・電流はシミュに無い。null のまま画面側が非アクティブ表示にする。
        empty: list[float | None] = [None] * JOINT_COUNT
        frame = {
            "t": time.time(),
            "seq": self.seq,
            "period_us": 50_000,
            "loop_us": 0,
            "sense_us": 0,
            "jitter_us": 0,
            "overrun": False,
            "cmd": cmd,
            "raw": raw,
            "unwrap": unwrap,
            "corr": corr,
            "as_ok": [v is not None for v in corr],
            "mag": mag,
            "agc": agc,
            "volt": list(empty),
            "amp": list(empty),
            "watt": list(empty),
            "ina_ok": [False] * JOINT_COUNT,
            "i2c_err": 0,
            "servo_ok": self.isaac_connected,
            "mode": "isaac",
            "out_mask": mask,
            "foot": self.foot,
            "foot_left": self.foot_left,
            "sim_time": self.sim_time,
        }
        # 歩行再生だけ。実機とバー操作の再生ではキー自体を出さない。
        if self.torque_source is not None:
            frame["torque_source"] = self.torque_source
            frame["torque_nm"] = self.torque_nm
        if self.stick is not None:
            frame["stick"] = self.stick
        # 重力などはラジアン変換しない。関節の度は cmd と corr に既に入っている。
        if self.policy is not None:
            frame["policy"] = self.policy
        # 手動操作と歩行再生を、画面が取り違えないための印。
        if self.drive is not None:
            frame["drive"] = self.drive
        return frame

    def _status_locked(self) -> dict:
        return {
            "ipad_clients": 0,
            "pc_locked": False,
            "connected": self.isaac_connected,
            "manual_model": MODEL if self.manual else None,
            "port": "isaac",
            "name": "Isaac Sim",
            "hello": _hello(self.drive, self.stick is not None),
            "mode": "isaac",
            "bridge_port": HUB_PORT,
        }

    def _emit(self, event: str, payload: dict) -> None:
        if self._socketio is None:
            return
        try:
            self._socketio.emit(event, payload, namespace="/")
        except Exception:
            LOG.exception("emit %s", event)


class IsaacTcp(threading.Thread):
    """127.0.0.1 で Isaac 再生スクリプトを 1 本待つ。"""

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(daemon=True, name="isaac-tcp")
        self.bridge = bridge
        self._stop = threading.Event()
        self.listening = threading.Event()
        self._client: socket.socket | None = None
        self._buf = b""
        self._send_lock = threading.RLock()

    def send(self, payload: dict) -> bool:
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._send_lock:
            client = self._client
            if client is None:
                return False
            try:
                client.sendall(data)
                return True
            except OSError:
                LOG.warning("Isaac への送信に失敗しました")
                self._drop_client()
                return False

    def run(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((ISAAC_TCP_HOST, ISAAC_TCP_PORT))
        server.listen(1)
        self.listening.set()
        server.settimeout(0.4)
        LOG.info("Isaac TCP %s:%s", ISAAC_TCP_HOST, ISAAC_TCP_PORT)
        while not self._stop.is_set():
            if self._client is None:
                try:
                    client, _addr = server.accept()
                except socket.timeout:
                    continue
                client.settimeout(0.2)
                with self._send_lock:
                    self._client = client
                self._buf = b""
                LOG.info("Isaac 再生スクリプトが接続しました")
                self.bridge.mark_isaac(True)
            else:
                self._read_some()
        server.close()
        self._drop_client()

    def _read_some(self) -> None:
        client = self._client
        if client is None:
            return
        try:
            chunk = client.recv(65536)
        except socket.timeout:
            return
        except OSError:
            self._drop_client()
            return
        if not chunk:
            self._drop_client()
            return
        self._buf += chunk
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                self.bridge.on_isaac_line(text)

    def _drop_client(self) -> None:
        with self._send_lock:
            client = self._client
            self._client = None
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
        self.bridge.mark_isaac(False)
        LOG.info("Isaac 再生スクリプトが切れました")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import argparse
    from ver002_sync import lan_ip
    parser = argparse.ArgumentParser()
    parser.add_argument("--compare-peer", type=lan_ip, help="Allow one Sim follower from this sub-PC IPv4")
    args = parser.parse_args()
    bridge = Bridge()
    tcp = IsaacTcp(bridge)

    app = Flask("isaac_hub_bridge")
    socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading", async_handlers=False)
    bridge.set_emitters(socketio, tcp.send)
    if args.compare_peer:
        from sim_relay import Relay, register
        bridge.relay = Relay(args.compare_peer, tcp.send)
        register(socketio, bridge.relay)
        LOG.info("Sim sync from %s only; manual Hub commands disabled", args.compare_peer)
    tcp.start()
    # 比較は実機の橋と同じ API。再生中はこちらが起きている。
    import sys
    from pathlib import Path

    _trace_py = Path(__file__).resolve().parents[1] / "link" / "py"
    if str(_trace_py) not in sys.path:
        sys.path.insert(0, str(_trace_py))
    from policy_trace import register_routes

    register_routes(app)

    @app.get("/ylab/status")
    def ylab_status():
        if not tcp.listening.is_set() or not tcp.is_alive():
            return {"mode": "unavailable"}, 503
        status = bridge.snapshot()["status"]
        return {key: status[key] for key in ("mode", "bridge_port", "connected", "manual_model")}

    @socketio.on("connect")
    def _on_connect():
        # emit は接続してきたクライアントだけに返す。全体へ放送すると他の画面の状態が混ざる。
        snap = bridge.snapshot()
        emit(EVT_HELLO, snap)
        emit(EVT_STATUS, snap["status"])
        emit(EVT_CONTROL, snap["control"])
        emit(EVT_FRAME, snap["frame"])

    @socketio.on(EVT_CMD)
    def _on_cmd(payload: Any):
        if isinstance(payload, dict):
            bridge.on_hub_cmd(payload)

    LOG.info("Hub Socket.IO http://0.0.0.0:%s  （実機テレメトリの画面が接続します）", HUB_PORT)
    socketio.run(app, host="0.0.0.0", port=HUB_PORT, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
