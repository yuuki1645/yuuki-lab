"""Windows tray launcher for the enrolled CoreS3. Does not open COM or send controls."""
from __future__ import annotations

import argparse
from http.client import HTTPConnection, HTTPException
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

from ver002_device import enroll, find_port

HOST = Path(__file__).resolve().parent
HUB = HOST.parents[1] / "robotics-hub"
VITE = HUB / "node_modules/vite/bin/vite.js"
HOME = Path.home() / ".yuuki-lab" / "usb-watch"
CONFIG = HOME / "device.json"
QUIT = HOME / "quit"
LOG = HOME / "watch.log"
PAGE = "/m5-telemetry?source=ver002"
URL = "http://127.0.0.1:5173" + PAGE


def get(port, path):
    client = HTTPConnection("127.0.0.1", port, timeout=0.8)
    try:
        client.request("GET", path)
        response = client.getresponse()
        return response.read(512 * 1024) if response.status == 200 else b""
    except (OSError, HTTPException):
        return b""
    finally:
        client.close()


def busy(port):
    try:
        with socket.create_connection(("127.0.0.1", port), 0.4):
            return True
    except OSError:
        return False


def hub_ready():
    page = get(5173, PAGE)
    return b"<title>Robotics Hub</title>" in page and b"/src/main.tsx" in page


def verified(port):
    try:
        status = json.loads(get(8794, "/api/ver002/status"))
    except ValueError:
        return False
    return (isinstance(status, dict) and status.get("protocol") == 20
            and status.get("port") == port and status.get("linked")
            and status.get("streaming") and status.get("bus_state") == "ready")


def browser():
    for key in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        if os.getenv(key):
            chrome = Path(os.environ[key]) / "Google/Chrome/Application/chrome.exe"
            if chrome.is_file():
                try:
                    subprocess.Popen([str(chrome), URL])
                    return
                except OSError:
                    logging.exception("Chrome launch")
    if not webbrowser.open(URL):
        raise OSError("ブラウザを開けません")


def launch(args, cwd):
    logging.info("Starting %s", Path(args[0]).name)
    process = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    process.com_released = False

    def drain():
        with process.stdout as out:
            for line in out:
                if line.strip() == b"VER002_COM_RELEASED":
                    process.com_released = True
                if b"GET /api/ver002/status" not in line and b"/socket.io/?" not in line:
                    logging.info("%s", line.decode("utf-8", "replace").rstrip())

    threading.Thread(target=drain, daemon=True).start()
    return process


def running(process):
    return process is not None and process.poll() is None


class Watch:
    def __init__(self, device):
        self.device = device
        self.bridge = self.vite = None
        self.paused = False
        self.opened = False
        self.status = ""
        self.retry_at = 0

    def report(self, message):
        if self.status != message:
            logging.info(message)
            self.status = message

    def tick(self):
        if self.paused or time.monotonic() < self.retry_at:
            return
        port = find_port(self.device["key"])
        if not port:
            self.report("登録したCoreS3の接続待ち")
            return
        if not running(self.bridge):
            if busy(8794):
                self.report("8794 使用中・既存ブリッジを優先")
                return
            self.bridge = launch([self.device["python"], "-X", "utf8", "-u",
                                  str(HOST / "ver002_bridge.py"), "--port", port,
                                  "--watch-id", self.device["key"]], HOST)
            self.retry_at = time.monotonic() + 2
            self.report(f"{port} ブリッジ起動中")
            return
        if not verified(port):
            self.report(f"{port} USB v20 応答待ち（ログを確認）")
            return
        if not hub_ready():
            if busy(5173):
                self.report("5173 使用中・Hubの応答待ち")
                return
            if not running(self.vite):
                self.vite = launch([self.device["node"], str(VITE), "--host", "0.0.0.0",
                                    "--port", "5173", "--strictPort"], HUB)
                self.retry_at = time.monotonic() + 2
            self.report(f"{port} Hub 起動中")
            return
        if not self.opened:
            browser()
            self.opened = True
        self.report(f"{port} USB v20 接続中")

    def pause(self):
        if running(self.bridge) and getattr(self.bridge, "com_released", False) is True:
            self.paused = True
            return True
        if running(self.bridge):
            try:
                self.bridge.stdin.write(b"release\n")
                self.bridge.stdin.flush()
                self.bridge.wait(timeout=3)
            except subprocess.TimeoutExpired:
                # The child may still be hashing or archiving a long experiment.
                # Never restart the bridge in the middle of a firmware upload.
                if getattr(self.bridge, "com_released", False) is True:
                    self.paused = True
                    self.bridge.stdin.close()
                    self.report("一時停止中・COM解放済み・記録の保存処理中")
                    return True
                self.report("一時停止不可・トルクと記録を停止してください")
                return False
            except OSError:
                if running(self.bridge):
                    raise
        if self.bridge:
            self.bridge.stdin.close()
        self.bridge = None
        self.paused = True
        if busy(8794):
            self.report("一時停止中・別のブリッジを確認してください")
        else:
            self.report("一時停止中・自動ブリッジ停止済み")
        return True

    def resume(self):
        self.paused = False
        self.retry_at = 0
        self.report("監視再開")

    def close(self):
        if not self.pause():
            return False
        if running(self.vite):
            self.vite.terminate()
            self.vite.wait(timeout=5)
        return True


def tray(watch):
    import pystray
    from PIL import Image, ImageDraw

    actions = queue.Queue()
    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((2, 6, 62, 58), radius=14, fill="#122335", outline="#48dbbf", width=4)
    for x in (20, 44):
        draw.ellipse((x-6, 22, x+6, 34), fill="#48dbbf")
    draw.line((22, 44, 42, 44), fill="white", width=4)

    def item(label, name):
        return pystray.MenuItem(label, lambda: actions.put(name))

    icon = pystray.Icon("yuuki-lab", image, "Yuuki Lab", pystray.Menu(
        pystray.MenuItem(lambda _: watch.status or "監視開始", None, enabled=False),
        item("Robotics Hubを開く", "open"), item("記録フォルダを開く", "folder"),
        item("ログを開く", "log"), item("一時停止（書き込み用）", "pause"),
        item("監視を再開", "resume"), item("終了", "quit")))

    def loop(icon):
        icon.visible = True
        while True:
            try:
                if QUIT.exists():
                    QUIT.unlink()
                    action = "quit"
                else:
                    try:
                        action = actions.get(timeout=1)
                    except queue.Empty:
                        action = "tick"
                if action == "quit":
                    if watch.close():
                        icon.stop()
                        return
                    icon.notify(watch.status)
                elif action == "pause":
                    watch.pause()
                    icon.notify(watch.status)
                elif action == "resume":
                    watch.resume()
                elif action == "open":
                    if hub_ready():
                        browser()
                        watch.opened = True
                    else:
                        icon.notify("Hubの接続を確認してください")
                elif action == "log":
                    subprocess.Popen(["notepad.exe", str(LOG)])
                elif action == "folder":
                    if str(HOST.parent / "py") not in sys.path:
                        sys.path.insert(0, str(HOST.parent / "py"))
                    from private_storage import settings
                    folder = settings().local / "experiments"
                    if not folder.is_dir():
                        folder = HOST.parent / "data" / "recordings"
                    if folder.is_dir():
                        os.startfile(folder)
                    else:
                        icon.notify("記録フォルダはまだありません")
                else:
                    watch.tick()
                title = "Yuuki Lab · " + watch.status
                if icon.title != title:
                    icon.title = title
                    icon.update_menu()
            except Exception:
                logging.exception("Tray action")
                watch.report("エラー・ログを確認してください")
                time.sleep(2)

    icon.run(setup=loop)


def main():
    import msvcrt
    parser = argparse.ArgumentParser()
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--port", default="")
    args = parser.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    with (HOME / "watch.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if args.register:
                parser.error("登録変更前にトレイから監視を終了してください")
            return
        if args.register:
            from serial.tools.list_ports import comports
            import pystray
            import PIL.Image
            import flask_socketio
            import flask_cors
            node = shutil.which("node.exe")
            if not node or not VITE.is_file():
                parser.error("Install Node.js and run npm ci in robotics-hub")
            ports = list(comports())
            try:
                key = enroll(ports, args.port)
            except ValueError as exc:
                parser.error(str(exc))
            config = dict(key=key, node=node, python=sys.executable)
            CONFIG.write_text(json.dumps(config), encoding="utf-8")
            QUIT.unlink(missing_ok=True)
            print("CoreS3:", find_port(key, ports))
            return
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                            handlers=[RotatingFileHandler(LOG, maxBytes=1_000_000,
                                                         backupCount=2, encoding="utf-8")])
        try:
            tray(Watch(json.loads(CONFIG.read_text(encoding="utf-8"))))
        except Exception:
            logging.exception("Watcher failed")
            raise


if __name__ == "__main__":
    main()
