"""Identify the enrolled USB serial device without opening candidate ports."""
from __future__ import annotations

import hashlib


def identity(port):
    serial = (port.serial_number or "").strip()
    if port.vid is None or port.pid is None or not serial:
        return None
    key = f"{port.vid:04x}:{port.pid:04x}:{serial.casefold()}"
    return hashlib.sha256(key.encode()).hexdigest()


def find_port(key, ports=None):
    if ports is None:
        from serial.tools.list_ports import comports
        ports = comports()
    matches = [p.device for p in ports if key and identity(p) == key]
    return matches[0] if len(matches) == 1 else None


def enroll(ports, selected):
    # An explicit port can also enroll a board with a custom USB descriptor.
    candidates = [p for p in ports if (p.device.casefold() == selected.casefold()
                  if selected else (p.vid, p.pid) == (0x303a, 0x1001))]
    if len(candidates) != 1:
        raise ValueError("CoreS3を接続し、対象を明示してください。例: just usb-watch-on COM10")
    key = identity(candidates[0])
    if not find_port(key, ports):
        raise ValueError("固有のUSBシリアル番号を確認できません。手動起動を使用してください。")
    return key
