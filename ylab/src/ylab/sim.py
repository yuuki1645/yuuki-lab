"""Local Ver_002 process lifecycle. Only recorded process trees may be stopped."""

import json
import os
import shutil
import socket
import subprocess as sp
import sys
import time
from contextlib import suppress
from http.client import HTTPConnection, HTTPException
from pathlib import Path

import psutil

_children: dict[str, psutil.Popen] = {}
ROOT = Path(__file__).resolve().parents[3]
STATE = (
    Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local/state")
    / "yuuki-lab"
    / "sim"
)
URL = "http://localhost:5173/m5-telemetry?source=isaac"
ROLES = {
    "hub": "Robotics Hub / 操作画面 :5173",
    "bridge": "Bridge / 中継 :8795 ↔ :8796",
    "isaac": "Isaac Sim / 物理演算",
}
READY = "応答あり"
LINKED = "10軸接続"
OFF = "停止"
BUSY = "競合・応答未確認"
WAIT = "起動中・接続待ち"


def command(name):
    if name == "hub":
        return ROOT / "robotics-hub", [
            shutil.which("npm.cmd" if os.name == "nt" else "npm") or "npm",
            "run",
            "dev",
            "--",
            "--port",
            "5173",
            "--strictPort",
        ]
    if name == "bridge":
        return ROOT, [sys.executable, "-u", str(ROOT / "isaac-sim/isaac_hub_bridge.py")]
    return ROOT, [
        os.getenv("YLAB_ISAAC_PYTHON", r"C:\isaacsim\python.bat"),
        str(ROOT / "isaac-sim/isaac_hub_play.py"),
    ]


def log(name):
    return STATE / f"{name}.log"


def owned(name):
    try:
        record = json.loads((STATE / f"{name}.json").read_text(encoding="utf8"))
        if record["root"] != str(ROOT):
            return None
        proc = psutil.Process(record["pid"])
        if (
            proc.create_time() == record["born"]
            and proc.is_running()
            and proc.status() != psutil.STATUS_ZOMBIE
        ):
            return proc
    except (FileNotFoundError, psutil.NoSuchProcess):
        return None


def http(host, port, path):
    client = HTTPConnection(host, port, timeout=0.6)
    try:
        client.request("GET", path)
        response = client.getresponse()
        return response.read(16384) if response.status == 200 else b""
    except (OSError, HTTPException):
        return b""
    finally:
        client.close()


def occupied(port):
    # Never connect to 8796: the bridge accepts only one simulation client.
    with socket.socket() as sock:
        try:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def doctor():
    hub = ROOT / "robotics-hub"
    checks = {
        "npm": bool(shutil.which(command("hub")[1][0])),
        "Hub vite": (hub / "node_modules/vite").is_dir(),
        "Bridge": Path(command("bridge")[1][-1]).is_file(),
        "Isaac Sim Python": Path(command("isaac")[1][0]).is_file(),
        "Isaac Sim script": Path(command("isaac")[1][1]).is_file(),
        "Ver_002 URDF": (
            ROOT
            / "fusion-urdf-export/Ver_002/PR1_centered/BipedAssembly2_description/urdf/BipedAssembly2.urdf"
        ).is_file(),
    }
    for label, ok in checks.items():
        print("OK" if ok else "NG", label)
    return int(not all(checks.values()))


def manual_play():
    for p in psutil.process_iter(["cmdline", "name"]):
        args = p.info["cmdline"] or []
        if "--self-check" in args or not (p.info["name"] or "").lower().startswith(
            "python"
        ):
            continue
        if any(Path(arg).name == "isaac_hub_play.py" for arg in args[1:]):
            return True
    return False


def states():
    hub = http("localhost", 5173, "/")
    try:
        data = json.loads(http("127.0.0.1", 8795, "/ylab/status"))
    except ValueError:
        data = {}
    bridge = (
        isinstance(data, dict)
        and data.get("mode") == "isaac"
        and data.get("bridge_port") == 8795
    )
    result = {}
    for name, ready, ports in (
        ("hub", b"<title>Robotics Hub</title>" in hub, (5173,)),
        ("bridge", bridge, (8795, 8796)),
    ):
        p = owned(name)
        status = (
            READY
            if ready
            else WAIT
            if p
            else BUSY
            if (name == "hub" and hub) or any(map(occupied, ports))
            else OFF
        )
        result[name] = (status, "ylab" if p else "外部" if ready else "—")
    proc = owned("isaac")
    connected = bridge and data.get("connected")
    status = OFF
    if connected:
        status = (
            LINKED if data.get("manual_model") == "PR1_centered" else "接続・機体未確認"
        )
    elif proc or manual_play():
        status = WAIT
    result["isaac"] = (status, "ylab" if proc else "外部" if status != OFF else "—")
    return result


def launch(name, refresh):
    cwd, args = command(name)
    with log(name).open("ab") as out:
        options = {
            "cwd": cwd,
            "stdin": sp.DEVNULL,
            "stdout": out,
            "stderr": sp.STDOUT,
            "creationflags": getattr(sp, "CREATE_NO_WINDOW", 0),
            "start_new_session": os.name != "nt",
        }
        if name == "isaac":
            refresh("Isaac Sim 事前チェック")
            sp.run([*args, "--self-check"], check=True, timeout=120, **options)
        child = psutil.Popen(args, **options)
        target = STATE / f"{name}.json"
        tmp = target.with_suffix(".tmp")
        try:
            tmp.write_text(
                json.dumps(
                    {"root": str(ROOT), "pid": child.pid, "born": child.create_time()}
                ),
                encoding="utf8",
            )
            tmp.replace(target)
            _children[name] = child
        except BaseException:
            with suppress(psutil.NoSuchProcess):
                child.terminate()
            raise


def start(name, refresh, standalone=False):
    state, owner = states()[name]
    if state == BUSY:
        raise RuntimeError(
            f"{name} ポート使用中。既存サービスの種類とバージョンを確認してください"
        )
    if state == OFF:
        launch(name, refresh)
    elif owner != "ylab" and state == WAIT and standalone:
        return
    deadline = time.monotonic() + (300 if name == "isaac" else 30)
    while True:
        current = states()
        refresh(f"{name} 起動確認")
        state = current[name][0]
        if state in (READY, LINKED):
            return
        if state == OFF or (owner != "外部" and not owned(name)):
            raise RuntimeError(f"{name} が終了しました")
        if name == "isaac" and standalone and current["bridge"][0] != READY:
            return
        if time.monotonic() > deadline:
            raise RuntimeError(
                f"{name} 応答待ちタイムアウト。プロセスは自動停止しません"
            )
        time.sleep(0.6)


def stop(name):
    proc = owned(name)
    if proc is None:
        return
    try:
        tree = [proc, *proc.children(recursive=True)]
    except psutil.NoSuchProcess:
        return
    for p in reversed(tree):
        with suppress(psutil.NoSuchProcess):
            p.terminate()
    _, alive = psutil.wait_procs(tree, timeout=6)
    if alive:
        raise RuntimeError(f"{name} 終了未確認 {alive}")
    child = _children.pop(name, None)
    if child is not None:
        child.poll()
    (STATE / f"{name}.json").unlink(missing_ok=True)
