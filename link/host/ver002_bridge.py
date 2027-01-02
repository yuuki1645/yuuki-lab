#!/usr/bin/env python3
"""CoreS3 USB v20 bridge -> Robotics Hub, Socket.IO :8794.

This is the only process opening the selected COM port. Joint selection is local to the Hub on a private LAN. Recording commands act on PC disk only.
"""
from __future__ import annotations

from collections import deque
import argparse
import ipaddress
import math
from urllib.parse import urlparse
import os
from pathlib import Path
import secrets
from struct import error as struct_error
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import ver002_usb_proto as proto
import ver002_usb_v20 as v20
import ver002_imu as imu

# Inward-rounded centered URDF limits; cross-checked with firmware in tests.
RIGHT_LIMITS = ((1821,2560),(797,2389),(2048,3527),(1821,3072),(1707,2275))
HEARTBEAT_SECONDS = 1.0
STALE_SECONDS = 3.0
REOPEN_SECONDS = 6.0
OWNER_WARN = .5
OWNER_HOLD = .9
OWNER_EXPIRE = 1.5
RECOVERY_SECONDS = 1.0

def private_ipv4(value):
    try:
        addr = ipaddress.IPv4Address(value)
        return any(addr in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
    except (ValueError, TypeError):
        return False

def control_origin_allowed(peer, origin):
    """Allow the Hub on localhost or a private IPv4 LAN without login/setup."""
    if peer in ("127.0.0.1", "::1") and origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        return True
    if not origin or not private_ipv4(peer):
        return False
    try:
        parsed = urlparse(origin)
        return (parsed.scheme == "http" and parsed.port == 5173 and private_ipv4(parsed.hostname)
                and origin == f"http://{parsed.hostname}:5173")
    except ValueError:
        return False


class Session:
    """USB session state machine, independent of pyserial and Socket.IO."""

    def __init__(self, port, clock=time.monotonic, control_enabled=False, *, use_v20=True, recorder=None):
        self.calibration, self.calibration_error = imu.load()
        self.recorder = recorder
        self.wire = v20 if use_v20 else proto
        self.limits = v20.LIMITS if use_v20 else RIGHT_LIMITS
        self.port = port
        self.control_enabled = control_enabled
        self.clock = clock
        self.bridge_id = uuid.uuid4().hex
        self.epoch = 0
        self.next_id = secrets.randbits(32)
        self.usb_open = False
        self.parser = self.wire.FrameParser()
        self.invalid_payloads = 0
        self.duplicates = 0
        self.gaps = 0
        self.error = None
        self.events = deque(maxlen=5000)
        self.event_seq = 0
        self.possibly_energized = False
        self.last_evidence_key = None
        self._reset_link()

    def record(self, stream, **data):
        if self.recorder:
            self.recorder.emit(stream, data)

    def event(self, message):
        self.record("events", source="bridge", reason="LOG", message=message)
        self.event_seq += 1
        self.events.append(time.strftime("%H:%M:%S") + " " + message)

    def _reset_link(self):
        self.waist = imu.Waist(self.calibration)
        self.timing = None
        self.last_detail = None
        self.feedback_fault = None
        self.fault_evidence = None
        self.can_drive = self.wire is proto
        self.split_limits = False
        self.protective_hold = False
        self.hold_latched = False
        self.resume_id = None
        self.healthy_since = None
        self.held_since = None
        self.owner_gap_ms = None
        self.boot = None
        self.hello_id = None
        self.servo_config_seen = set()
        self.last_tracking_seq = None
        self.last_tracking_fault = None
        self.owner = None
        self.owner_at = None
        self.control_queue = None
        self.control_pending = None
        self.last_lease = None
        self.stop_id = None
        self.bus_state = None
        self.sample = None
        self.sample_at = None
        self.live_feet = deque(maxlen=16)
        self.sample_wall = None
        self.last_ack = None
        self.last_sent = None
        self.pending = None
        self.lost_at = self.clock()
        self.rtt_ms = None
        self.gaps = 0
        self.duplicates = 0

    def connection(self, opened, error=None):
        if opened != self.usb_open or error != self.error:
            self.event("USB open" if opened else "USB closed: " + str(error or "stopped"))
        if not opened and self.recorder:
            self.recorder.end("USB_DISCONNECT" if error else "BRIDGE_EXIT")
        self.usb_open = opened
        self.error = error
        self.parser = self.wire.FrameParser()
        self.invalid_payloads = 0
        self._reset_link()

    def _lose(self, reason):
        if reason.startswith("CoreS3 restarted"):
            if self.recorder:
                self.recorder.end("CORE_RESTART")
        elif reason.startswith("USB heartbeat"):
            self.record("events", source="bridge", reason="HEARTBEAT_TIMEOUT",
                        value=(self.clock()-self.last_ack)*1000, threshold=STALE_SECONDS*1000, unit="ms")
        self._reset_link()
        self.error = reason
        self.event(reason)

    def _new_id(self):
        self.next_id = (self.next_id + 1) & 0xFFFFFFFF
        return self.next_id

    def _stop_drive(self, reason, source="bridge", value=None, threshold=None):
        self.record("events", source=source, reason=reason, stage="stop_requested",
                    value=value, threshold=threshold, unit="ms" if threshold else None,
                    mask=self.sample["drive"]["mask"] if self.sample else None)
        self.event("Stop requested: " + reason)
        self.owner = self.owner_at = None
        self.resume_id = None
        self.control_pending = None
        self.control_queue = ("stop", 0, 0)

    def _hold_drive(self, reason, source="bridge", value=None, threshold=None):
        # Never replace an explicit STOP, and do not keep forwarding leases.
        if not self.protective_hold:
            return self._stop_drive(reason, source, value, threshold)
        if self.stop_id is not None or (self.control_queue and self.control_queue[0]=="stop"):
            return
        if self.hold_latched:
            return
        self.record("events", source=source, reason=reason, stage="hold_requested",
                    value=value, threshold=threshold, unit="ms" if threshold else None)
        self.hold_latched = True
        self.resume_id = None
        self.healthy_since = None
        self.control_pending = None
        self.control_queue = ("hold", 0, 0)

    def _drive_fresh(self, now):
        return (self.boot is not None and self.hello_id is not None and
                self.bus_state == "ready" and self.sample_at is not None and
                now - self.sample_at < 1.0 and self.last_ack is not None and
                now - self.last_ack < STALE_SECONDS)

    def _stale_stop(self, now):
        if self.sample_at is not None and now - self.sample_at >= 1:
            self._hold_drive("FEEDBACK_STALE", value=(now-self.sample_at)*1000, threshold=1000)
        else:
            self._hold_drive("LINK_NOT_READY")

    def request_control(self, sid, body):
        result = self._request_control(sid, body)
        op = body.get("op") if isinstance(body, dict) else None
        if op in ("stop","hold","resume","lease","arm","zero","plus","minus","target","targets"):
            fields = {}
            if op == "lease":
                fields["interval_ms"] = self.owner_gap_ms if result["ok"] else None
                for key in ("timer_late_ms", "rtt_ms"):
                    value = body.get(key)
                    if type(value) in (int,float) and math.isfinite(value) and 0 <= value <= 60000:
                        fields[key] = value
            if result["ok"] and op in ("arm", "target", "targets"):
                _, mask, raw = self.control_queue
                fields["mask"] = mask
                if op != "arm":
                    fields["target_raw"] = raw
            self.record("commands", source="hub", op=op, stage="bridge_decision", **fields, **result)
        return result

    def _request_control(self, sid, body):
        """Validated, single-owner, no offline/queued motion. Caller holds lock."""
        now = self.clock()
        if not self.control_enabled or not self.can_drive or not isinstance(body, dict):
            return {"ok": False, "error": "制御無効"}
        op = body.get("op")
        if not isinstance(op, str):
            return {"ok": False, "error": "不正な指令"}
        if op in ("stop", "hold"):
            reason = body.get("reason")
            if reason not in ("USER_STOP", "PAGE_HIDE", "HIDDEN", "BLUR", "UNMOUNT",
                              "UI_TIMEOUT", "UI_FEEDBACK_STALE", "UI_STATE_STALE", "UI_LINK_LOST",
                              "UI_REJECTED", "UI_LEASE_FAILED", "BACKGROUND", "USER_HOLD"):
                reason = "UNKNOWN"
            limit = {"UI_TIMEOUT":2000, "UI_FEEDBACK_STALE":1000, "UI_STATE_STALE":900 if self.protective_hold else 650}.get(reason)
            value = body.get("value_ms")
            if type(value) not in (float,int) or not 0 <= value < 1e12:
                value = None
            # Old Hub clients send STOP for automatic communication reasons.
            if op == "hold" or (self.protective_hold and reason not in ("USER_STOP","UNKNOWN")):
                if sid != self.owner and not self.hold_latched:
                    return {"ok": False, "error": "操作権限なし"}
                self._hold_drive(reason, "hub", value, limit)
            else:
                self._stop_drive(reason, "hub", value, limit)
            return {"ok": True}
        if not self._drive_fresh(now):
            if self.owner: self._stale_stop(now)
            return {"ok": False, "error": "実機フィードバック未取得"}
        if self.owner and now - self.owner_at >= (OWNER_HOLD if self.protective_hold else .65):
            self._hold_drive("OWNER_DELAY" if self.protective_hold else "OWNER_EXPIRED",
                             value=(now-self.owner_at)*1000, threshold=900 if self.protective_hold else 650)
            if not self.protective_hold:
                return {"ok": False, "error": "操作リース失効"}
            if now-self.owner_at >= OWNER_EXPIRE:
                self.owner = self.owner_at = None
        drive = self.sample["drive"]
        if op == "resume":
            if (not self.protective_hold or drive["mode"]!="protective_hold" or
                    not self.hold_latched or self.owner not in (None,sid) or self.control_queue or
                    self.control_pending or self.stop_id is not None or self.healthy_since is None or
                    now-self.healthy_since < RECOVERY_SECONDS or drive["unconfirmed"]):
                return {"ok": False, "error": "保護保持からの復帰条件未成立", "rejected": True}
            self.owner, self.owner_at = sid, now
            self.hold_latched = False
            self.control_queue = ("resume",0,0)
            return {"ok": True}
        if op == "arm":
            mask = body.get("mask")
            if self.wire is v20 and any(n["status"] == "ok" and n["torque"]
                                        for n in self.sample["nodes"][:10]):
                return {"ok": False, "error": "トルクONを検出しました"}
            if (type(mask) is not int or (self.wire is proto and mask not in (1,2,4,8,16,31)) or
                (self.wire is v20 and not 0 < mask <= v20.ALL) or self.owner or self.control_queue or
                self.control_pending or self.stop_id is not None or
                drive["mode"] != "idle" or drive["unconfirmed"]):
                return {"ok": False, "error": "駆動開始条件を満たしていません"}
            for n in self.sample["nodes"][:len(self.limits)]:
                ch = n["ch"]
                low, high = (v20.HOLD if self.wire is v20 else self.limits)[ch]
                if (self.wire is v20 and mask & (1 << ch) and n["raw"] is not None
                        and not low <= n["raw"] <= high):
                    a, b = v20.HOLD_DEG[ch]
                    return {"ok": False, "error": f'ID {n["id"]} 保持範囲外 · 実測 {n["delta_deg"]:.2f}° / {a}〜{b}°'}
                if mask & (1 << n["ch"]) and (n["status"] != "ok" or n["torque"] != 0 or
                        n["moving"] != 0 or (self.wire is v20 and n["speed_raw"] & 0x7fff) or
                        n["servo_status"] != 0 or n["raw"] is None or not low <= n["raw"] <= high or
                        not (10 <= n["volt"] <= 13) or n["temp_c"] > 55 or n["current_raw"] > 230):
                    return {"ok": False, "error": f'ID {n["id"]} フィードバック異常'}
            self.owner, self.owner_at = sid, now
            if self.protective_hold: self.possibly_energized = True
            self.hold_latched = False
            self.control_queue = (op, mask, 0)
            return {"ok": True}
        if sid != self.owner:
            return {"ok": False, "error": "操作権限なし"}
        if self.hold_latched:
            return {"ok": False, "error": "保護姿勢保持中"}
        if op == "lease":
            self.owner_gap_ms = (now-self.owner_at)*1000
            self.owner_at = now
            return {"ok": True}
        if drive["mode"] not in ("holding", "moving"):
            return {"ok": False, "error": "現在の状態では移動できません"}
        if op == "target" or (self.wire is v20 and op == "targets"):
            items = [body] if op == "target" else body.get("joints")
            if not isinstance(items, list) or not 1 <= len(items) <= len(self.limits):
                return {"ok": False, "error": "指令対象が不正です"}
            values = {}
            mask = 0
            for item in items:
                if not isinstance(item, dict):
                    return {"ok": False, "error": "不正な関節指定"}
                ch, deg = item.get("ch"), item.get("deg")
                if (type(ch) is not int or not 0 <= ch < len(self.limits) or ch in values
                        or not drive["mask"] & (1 << ch)
                        or type(deg) not in (int,float) or not -180 <= deg <= 180 or not math.isfinite(deg)):
                    return {"ok":False,"error":"指令対象または角度が不正です"}
                lo, hi = self.limits[ch]
                if self.wire is v20:
                    a, b = v20.COMMAND_DEG[ch]
                    if not a <= deg <= b:
                        return {"ok":False, "error":f'ID {self.sample["nodes"][ch]["id"]} 指令 {deg:.2f}° / 許容 {a}〜{b}°'}
                raw = round(2048 + deg*4096/360)
                if raw < lo-1 or raw > hi+1:
                    return {"ok":False,"error":"設計可動範囲外"}
                mask |= 1 << ch
                values[ch] = max(lo, min(hi,raw))
            if self.control_queue and self.control_queue[:2] != (op,mask):
                return {"ok":False,"error":"別の指令を処理中"}
            self.control_queue = (op, mask, values if op == "targets" else values[ch])
            self.owner_at = now
            return {"ok":True}
        if (op not in ("zero", "plus", "minus") or self.control_queue or self.control_pending or
                (op != "zero" and (not drive["mask"] or drive["mask"] & (drive["mask"] - 1)))):
            return {"ok": False, "error": "現在の状態では移動できません"}
        if self.wire is v20:
            for ch, value in enumerate(drive["targets"]):
                if value is None:
                    continue
                lo, hi = self.limits[ch]
                if (op == "minus" and value < lo) or (op == "plus" and value > hi):
                    return {"ok": False, "error": "保持範囲から外側への移動はできません", "rejected": True}
        self.control_queue = (op, 0, 0)
        return {"ok": True}

    def release(self, sid):
        if sid == self.owner:
            self._hold_drive("SOCKET_DISCONNECT")
            self.owner = self.owner_at = None

    def _drive_tick(self, now):
        if not self.control_enabled or not self.can_drive or self.boot is None or self.hello_id is None:
            return None
        if self.owner:
            gap = now-self.owner_at
            if not self.hold_latched:
                if gap >= (OWNER_HOLD if self.protective_hold else .65):
                    self._hold_drive("OWNER_DELAY" if self.protective_hold else "OWNER_EXPIRED",
                                     value=gap*1000, threshold=900 if self.protective_hold else 650)
                elif not self._drive_fresh(now):
                    self._stale_stop(now)
                elif self.control_pending and now-self.control_pending[1]>=1.5:
                    self._hold_drive("COMMAND_TIMEOUT", value=(now-self.control_pending[1])*1000, threshold=1500)
            if self.protective_hold and self.hold_latched and gap>=OWNER_EXPIRE:
                self.record("events", source="bridge", reason="OWNER_EXPIRED", stage="lease_expired",
                            value=gap*1000, threshold=1500, unit="ms")
                self.owner = self.owner_at = None
        if self.hold_latched and self.control_pending and now-self.control_pending[1]>=1.5:
            self.control_pending = None # CoreS3 local lease still expires independently.
        # Stop is highest priority and never waits for a command ACK.
        if self.control_queue and (self.control_queue[0] in ("stop","hold") or not self.control_pending):
            op, mask, target = self.control_queue
            self.control_queue = None
            req = self._new_id()
            self.record("commands", source="bridge", stage="dispatch", op=op, request_id=req,
                        mask=mask, target_raw=target if op in ("target","targets") else None)
            if op == "stop":
                self.stop_id = req
            else:
                self.control_pending = (req, now)
                if op in ("arm","resume"): self.last_lease = now
                if op == "resume": self.resume_id = req
            if op == "targets":
                return v20.targets_frame(req, self.boot, self.hello_id, target)
            return self.wire.control_frame(req, self.boot, self.hello_id, op, mask, target)
        if self.owner and not self.hold_latched and (self.last_lease is None or now - self.last_lease >= 0.2):
            interval = (now-self.last_lease)*1000 if self.last_lease is not None else None
            self.last_lease = now
            req = self._new_id()
            self.record("commands", source="bridge", stage="dispatch", op="lease", request_id=req,
                        core_interval_ms=interval)
            return self.wire.control_frame(req, self.boot, self.hello_id, "lease")
        return None

    def tick(self):
        """Return next whitelisted request, or None. At most one per second."""
        if not self.usb_open:
            return None
        now = self.clock()
        if self.last_ack is not None and now - self.last_ack >= STALE_SECONDS:
            self._lose("USB heartbeat timeout; handshaking again")
        drive_request = self._drive_tick(now)
        if drive_request is not None:
            return drive_request
        if self.last_sent is not None and now - self.last_sent < HEARTBEAT_SECONDS:
            return None
        self._new_id()
        command = proto.HELLO_REQUEST if self.boot is None else proto.PING
        self.pending = (command, self.next_id)
        self.last_sent = now
        return self.wire.request_frame(command, self.next_id)

    def should_reopen(self):
        return (self.usb_open and self.boot is None and
                self.clock() - self.lost_at >= REOPEN_SECONDS)

    def feed(self, data):
        now = self.clock()
        for msg, payload in self.parser.feed(data, now):
            try:
                if (self.wire is v20 and msg in (proto.HELLO, proto.ACK)
                        and payload and payload[0] == proto.VERSION):
                    if self.boot is not None:
                        self._reset_link()
                    self.error = "USB v19 を検出しました。CoreS3 を最新の ver002 に更新してください"
                    self.last_sent = now  # keep the normal HELLO retry interval
                    continue
                if msg == proto.HELLO:
                    h = self.wire.decode_hello(payload)
                    if self.pending != (proto.HELLO_REQUEST, h["request_id"]):
                        continue  # stale/unrequested HELLO
                    self.epoch += 1
                    self.feedback_fault = None
                    self.fault_evidence = None
                    self.live_feet.clear()
                    self.waist = imu.Waist(self.calibration)
                    self.boot, self.bus_state = h["boot_id"], h["bus_state"]
                    if self.recorder:
                        self.recorder.begin(self.boot, limits_profile=(
                            "margins" if h.get("control") and self.wire is v20 else
                            "previous_split" if h.get("split_limits") else "unknown"),
                            protective_hold=h.get("protective_hold", False))
                    self.hello_id = h["session"]
                    self.servo_config_seen.clear()
                    self.last_tracking_seq = None
                    self.last_tracking_fault = None
                    self.can_drive = h.get("control", True)
                    self.split_limits = h.get("split_limits", False)
                    self.protective_hold = h.get("protective_hold", False)
                    self.last_ack = now
                    self.rtt_ms = (now - self.last_sent) * 1000
                    self.pending = None
                    self.error = None if self.can_drive else "CoreS3 を最新の ver002 に更新してください"
                    self.event("HELLO: CoreS3 RS485 " + self.bus_state)
                elif msg == proto.ACK:
                    ack = self.wire.decode_ack(payload)
                    if self.pending != (ack["command"], ack["request_id"]):
                        continue
                    if ack["result"] != 0:
                        self._lose("USB request rejected (result=%d)" % ack["result"])
                    elif ack["command"] == proto.PING and self.boot == ack["boot_id"]:
                        self.last_ack = now
                        self.rtt_ms = (now - self.last_sent) * 1000
                        self.pending = None
                    elif self.boot is not None and self.boot != ack["boot_id"]:
                        self._lose("CoreS3 restarted; handshaking again")
                elif self.wire is v20 and msg == imu.FRAME:
                    for row in self.waist.ingest(payload, self.boot, now):
                        self.record("imu", **row)
                elif self.wire is v20 and msg == v20.USB_TX:
                    # Independent of a valid snapshot: evidence is useful even
                    # if the corresponding sweep was lost. Never renew freshness.
                    tx = v20.decode_usb_tx(payload)
                    if self.boot == tx["boot_id"]:
                        self.record("diagnostics", kind="usb_tx", epoch=self.epoch, **tx)
                elif self.wire is v20 and msg == v20.USB_PROGRESS:
                    # Transport-only diagnostics, not a sample or heartbeat.
                    progress = v20.decode_usb_progress(payload)
                    if self.boot == progress["boot_id"]:
                        self.record("diagnostics", kind="usb_progress", epoch=self.epoch, **progress)
                elif self.wire is v20 and msg == v20.SCHEDULE:
                    schedule = v20.decode_schedule(payload)
                    if self.sample and self.boot == schedule["boot_id"] and self.sample["seq"] == schedule["seq"]:
                        self.record("diagnostics", kind="schedule", **schedule)
                elif self.wire is v20 and msg == v20.ARM_TIMING:
                    report = v20.decode_arm_timing(payload)
                    if self.sample and self.boot == report["boot_id"] and self.sample["seq"] == report["seq"]:
                        drive = self.sample["drive"]
                        self.record("diagnostics", kind="arm_timing", fault=drive["fault"],
                                    fault_ch=drive["fault_ch"], **report)
                elif self.wire is v20 and msg == v20.FEEDBACK_FAULT:
                    diag = v20.decode_feedback_fault(payload)
                    drive = self.sample and self.sample["drive"]
                    if (not drive or self.boot != diag["boot_id"] or self.sample["seq"] != diag["seq"]
                            or drive["mode"] != "fault" or drive["fault"] != "feedback"
                            or drive["fault_ch"] != diag["channel"]):
                        continue
                    if self.feedback_fault and self.feedback_fault["event_id"] == diag["event_id"]:
                        continue
                    if (diag["probe_status"] == "feedback_deadline_exceeded" and self.timing
                            and self.timing["seq"] == diag["seq"] and self.timing["boot_id"] == self.boot):
                        diag["deadline_age_ms"] = self.timing["fault_detail"]
                    diag["unconfirmed_mask"] = drive["unconfirmed"]
                    self.feedback_fault = diag
                    self.record("events", source="core", reason="SERVO_FAULT", **diag)
                    self.record("diagnostics", kind="servo_fault", **diag)
                    self.event(f'Feedback ID{diag["servo_id"]} {diag["phase"]}: {", ".join(diag["reasons"])}')
                elif self.wire is v20 and msg == v20.SERVO_CONFIG:
                    cfg = v20.decode_servo_config(payload)
                    if (self.boot == cfg["boot_id"] and self.hello_id == cfg["session"]
                            and cfg["channel"] not in self.servo_config_seen):
                        self.servo_config_seen.add(cfg["channel"])
                        self.record("diagnostics", kind="servo_config", epoch=self.epoch, **cfg)
                elif self.wire is v20 and msg == v20.TRACKING:
                    diag = v20.decode_tracking(payload)
                    if (not self.sample or self.boot != diag["boot_id"]
                            or self.sample["seq"] != diag["seq"]
                            or self.last_tracking_seq == diag["seq"]):
                        continue
                    axes = v20.tracking_rows(diag, self.sample)
                    self.last_tracking_seq = diag["seq"]
                    self.record("diagnostics", kind="tracking", epoch=self.epoch,
                                mode=self.sample["drive"]["mode"], axes=axes, **diag)
                    event = diag["fault_event_id"]
                    if event is not None and event != self.last_tracking_fault:
                        self.last_tracking_fault = event
                        self.record("diagnostics", kind="tracking_fault", epoch=self.epoch, **diag)
                elif self.wire is v20 and msg == v20.FAULT_EVIDENCE:
                    diag = v20.decode_fault_evidence(payload)
                    drive = self.sample and self.sample["drive"]
                    if (not drive or self.boot != diag["boot_id"] or self.sample["seq"] != diag["seq"]
                            or drive["mode"] != "fault" or drive["fault"] != diag["fault"]
                            or drive["fault_ch"] != diag["channel"]):
                        continue
                    key = (diag["boot_id"], diag["event_id"])
                    if self.fault_evidence and key == (self.fault_evidence["boot_id"], self.fault_evidence["event_id"]):
                        continue
                    diag["unconfirmed_mask"] = drive["unconfirmed"]
                    diag["context_window_ms"] = [-5000, 2000]
                    self.fault_evidence = diag
                    # Resetting HELLO within the same boot must not duplicate archive rows.
                    if key != self.last_evidence_key:
                        self.last_evidence_key = key
                        self.record("events", source="core", reason="FAULT_EVIDENCE", **diag)
                        self.record("diagnostics", kind="fault_evidence", **diag)
                        self.event(f'Fault ID{diag["servo_id"]}: {diag["fault"]} / {diag["cause"]}')
                elif self.wire is v20 and msg == v20.TIMING:
                    t = v20.decode_timing(payload)
                    if self.sample and t["boot_id"] == self.boot and t["seq"] == self.sample["seq"]:
                        self.timing = t
                        self.record("diagnostics", kind="timing", **t)
                        drive = self.sample["drive"]
                        if self.split_limits and drive["mode"] == "fault":
                            drive["detail"] = t["fault_detail"]
                            key = (self.boot, drive["request_id"], drive["fault"], drive["detail"])
                            if key != self.last_detail:
                                if drive["fault"] == "timeout" and drive["detail"] > 0:
                                    self.record("events", source="core", reason="FEEDBACK_DEADLINE_EXCEEDED",
                                                ch=drive["fault_ch"], request_id=drive["request_id"],
                                                deadline_age_ms=drive["detail"], seq=t["seq"])
                                self.event(f'Fault {drive["fault"]} ch={drive["fault_ch"]} detail={drive["detail"]}')
                                self.last_detail = key
                elif msg == proto.SNAPSHOT:
                    s = (v20.decode_snapshot(payload, legacy=not self.split_limits,
                                                 previous_limits=not self.can_drive)
                         if self.wire is v20 else proto.decode_snapshot(payload))
                    if self.boot is None:
                        continue
                    if s["boot_id"] != self.boot:
                        self._lose("CoreS3 restarted; handshaking again")
                        continue
                    if self.bus_state != "ready":
                        raise ValueError("Sample while RS485 not ready")
                    delta = None
                    if self.sample is not None:
                        delta = (s["seq"] - self.sample["seq"]) & 0xFFFFFFFF
                        if delta == 0 or delta >= 0x80000000:
                            self.duplicates += 1
                            continue
                        self.gaps += delta - 1
                    prior = {n["id"]: (n["status"], n["error"]) for n in self.sample["nodes"]} if self.sample else {}
                    for n in s["nodes"]:
                        if prior.get(n["id"]) != (n["status"], n["error"]):
                            self.event(f'RS485 ID {n["id"]}: {n["status"]} error={n["error"]}')
                    drive = s["drive"]
                    if self.protective_hold or self.possibly_energized:
                        if drive["mode"] in ("holding","moving","protective_hold") or drive["unconfirmed"] or any(n["torque"] for n in s["nodes"][:10]):
                            self.possibly_energized = True
                        elif drive["mode"]=="idle" and all(n["status"]=="ok" and n["torque"]==0 for n in s["nodes"][:10]) and not self.control_queue and not self.control_pending:
                            self.possibly_energized = False
                    self.record("diagnostics", kind="usb", seq=s["seq"], epoch=self.epoch,
                                boot_id=self.boot, tx_drops=s["tx_drops"],
                                seq_gap=delta-1 if delta is not None else None,
                                sample_gap_ms=(now-self.sample_at)*1000 if self.sample_at is not None else None,
                                period_us=s["period_us"], scan_us=s["scan_us"],
                                rx_reads=self.parser.rx_reads, rx_bytes=self.parser.rx_bytes,
                                partial_timeouts=self.parser.partial_timeouts,
                                timeout_bytes=self.parser.timeout_bytes,
                                crc_by_type={f"0x{k:02x}": n for k,n in self.parser.crc_by_type.items()},
                                rx_gaps=self.gaps, duplicates=self.duplicates, rtt_ms=self.rtt_ms,
                                crc_errors=self.parser.crc_errors, header_errors=self.parser.header_errors,
                                invalid_payloads=self.invalid_payloads, dropped_bytes=self.parser.dropped_bytes)
                    previous_drive = self.sample["drive"] if self.sample else None
                    # Keep a latched reading even if the next timing packet is lost.
                    if (previous_drive and drive["mode"] == "fault" and "detail" in previous_drive
                            and all(previous_drive[k] == drive[k] for k in ("mode","fault","fault_ch","request_id"))):
                        drive["detail"] = previous_drive["detail"]
                    if previous_drive and previous_drive["mode"]=="protective_hold" and drive["mode"]!="protective_hold":
                        self.record("events", source="core", reason="HOLD_EXIT", stage="hold_exit",
                                    mode=drive["mode"], request_id=drive["request_id"], seq=s["seq"],
                                    duration_ms=(now-self.held_since)*1000 if self.held_since is not None else None)
                    if (not previous_drive or any(drive[k] != previous_drive[k]
                            for k in ("mode","fault","fault_ch","unconfirmed"))):
                        self.record("events", source="core", reason=drive["fault"] if drive["mode"]=="fault"
                                    else "STATE", stage="observed", mode=drive["mode"], ch=drive["fault_ch"],
                                    request_id=drive["request_id"], mask=drive["mask"], seq=s["seq"])
                        if drive["mode"] in ("idle", "fault") and previous_drive:
                            self.record("events", source="core", reason="OFF_UNCONFIRMED" if drive["unconfirmed"]
                                        else "OFF_REPORTED", unconfirmed=drive["unconfirmed"],
                                        request_id=drive["request_id"], seq=s["seq"])
                        label = "Joint control" if self.wire is v20 else "Right test"
                        self.event(f'{label}: {drive["mode"]} mask={drive["mask"]} '
                                   f'fault={drive["fault"]} ch={drive["fault_ch"]} off_unconfirmed={drive["unconfirmed"]}')
                    if self.recorder:
                        # A later timing packet may mutate the live drive detail.
                        self.recorder.emit("telemetry", dict(s, drive=dict(drive)))
                    if (self.sample_at is None or now-self.sample_at>=1 or self.healthy_since is None):
                        self.healthy_since = now
                    if self.wire is v20:
                        self.live_feet.append((s["seq"], time.monotonic_ns(), s["nodes"][10:], s["nodes"][:10]))
                    if (drive["mode"] != "fault" or drive["fault"] != "feedback"
                            or (self.feedback_fault and drive["fault_ch"] != self.feedback_fault["channel"])):
                        self.feedback_fault = None
                    if (drive["mode"] != "fault" or (self.fault_evidence and
                            (drive["fault"] != self.fault_evidence["fault"] or
                             drive["fault_ch"] != self.fault_evidence["channel"]))):
                        self.fault_evidence = None
                    self.sample, self.sample_at = s, now
                    if drive["mode"]=="protective_hold":
                        # A resume in flight must not be undone by the previous snapshot.
                        if not (self.control_queue and self.control_queue[0]=="resume") and not (
                                self.resume_id is not None):
                            self.hold_latched = True
                        if self.held_since is None:
                            self.held_since = now
                            self.healthy_since = now
                    else:
                        self.held_since = None
                        if drive["mode"] in ("idle","fault") and not self.control_queue and not self.control_pending:
                            self.hold_latched=False
                    if ((self.control_pending and drive["request_id"] == self.control_pending[0])
                            or (self.stop_id is not None and drive["request_id"] == self.stop_id)):
                        self.record("events", source="core", reason="REQUEST_OBSERVED",
                                    unconfirmed=drive["unconfirmed"],
                                    request_id=drive["request_id"], mode=drive["mode"], seq=s["seq"])
                    if self.control_pending and drive["request_id"] == self.control_pending[0]:
                        self.control_pending = None
                        if drive["request_id"] == self.resume_id:
                            self.resume_id = None
                            if drive["mode"]=="protective_hold": self.hold_latched=True
                    if self.stop_id is not None and drive["request_id"] == self.stop_id:
                        self.stop_id = None
                    if drive["mode"] == "fault":
                        self.owner = self.owner_at = None
                        self.control_pending = None
                        if self.control_queue and self.control_queue[0] != "stop":
                            self.control_queue = None
                    self.sample_wall = time.time()
            except (ValueError, struct_error):
                self.invalid_payloads += 1

    @property
    def mode(self):
        if not self.control_enabled or not self.can_drive:
            return "read_only"
        return "joint_control" if self.wire is v20 else "right_test"

    def snapshot(self):
        now = self.clock()
        linked = (self.usb_open and self.last_ack is not None
                  and now - self.last_ack < STALE_SECONDS)
        fresh = (linked and self.sample_at is not None
                 and now - self.sample_at < STALE_SECONDS)
        sample = self.sample if fresh else None
        state = dict(protocol=self.wire.VERSION, mode=self.mode, port=self.port,
                    session=f"{self.bridge_id}:{self.epoch}", usb_open=self.usb_open,
                    linked=linked, streaming=fresh,
                    bus_state=self.bus_state if linked else None,
                    rtt_ms=self.rtt_ms if linked else None,
                    seq=sample["seq"] if sample else None,
                    uptime_ms=sample["uptime_ms"] if sample else None,
                    period_us=sample["period_us"] if sample else None,
                    scan_us=sample["scan_us"] if sample else None,
                    age_ms=(now - self.sample_at) * 1000 if sample else None,
                    tx_drops=self.sample["tx_drops"] if self.sample else None,
                    rx_gaps=self.gaps, duplicates=self.duplicates,
                    crc_errors=self.parser.crc_errors,
                    header_errors=self.parser.header_errors,
                    invalid_payloads=self.invalid_payloads,
                    dropped_bytes=self.parser.dropped_bytes,
                    found=sample["found"] if sample else None,
                    expected=len(proto.NODES),
                    nodes=sample["nodes"] if sample else proto.unknown_nodes(),
                    error=self.error, events={"seq": self.event_seq, "lines": list(self.events)})
        if self.wire is v20:
            if self.recorder:
                state["auto_record"] = self.recorder.status()
            state["feedback_fault"] = self.feedback_fault if sample else None
            state["fault_evidence"] = self.fault_evidence if sample else None
            state["timing"] = (self.timing if sample and self.timing
                               and self.timing["seq"] == sample["seq"] else None)
        state.update(protective_hold=self.protective_hold,
                     hold_latched=self.hold_latched,
                     owner_age_ms=(now-self.owner_at)*1000 if self.owner_at is not None else None,
                     hold_age_ms=(now-self.held_since)*1000 if self.held_since is not None else None,
                     resume_ready=bool(self.protective_hold and self.hold_latched and self._drive_fresh(now)
                                       and self.healthy_since is not None and now-self.healthy_since>=RECOVERY_SECONDS),
                     control_enabled=self.control_enabled and self.can_drive, control_owner=self.owner,
                     drive=sample["drive"] if sample else None,
                     control_pending=(self.control_queue is not None or self.control_pending is not None or
                                      self.stop_id is not None))
        state["imu"] = self.waist.snapshot(now) if linked else None
        state["imu_error"] = self.calibration_error
        state["frame"] = proto.m5_frame(state, self.sample_wall)
        return state



def read_usb(session, lock, stop, watch_id=None):
    import serial
    while not stop.is_set():
        error = None
        try:
            if watch_id:
                from ver002_device import find_port
                port = find_port(watch_id)
                if not port:
                    stop.wait(1)
                    continue
                with lock:
                    session.port = port
            # Explicit port only. Do not probe other serial devices.
            device = serial.Serial(port=None, baudrate=115200, timeout=0.05,
                                   write_timeout=0.1, rtscts=False, dsrdtr=False, xonxoff=False)
            device.dtr = False
            device.rts = False
            device.port = session.port
            with device:
                with lock:
                    session.connection(True)
                while not stop.is_set():
                    with lock:
                        request = session.tick()
                        reopen = session.should_reopen()
                    if reopen:
                        raise serial.SerialException(f"No v{session.wire.VERSION} handshake; reopening COM")
                    if request is not None and device.write(request) != len(request):
                        raise serial.SerialException("Partial USB request write")
                    data = device.read(min(max(device.in_waiting, 1), 1024))
                    with lock:
                        session.feed(data)
        except (serial.SerialException, OSError) as exc:
            error = str(exc)
        finally:
            with lock:
                session.connection(False, error)
        stop.wait(1)


def release_for_upload(session):
    """Called under the session lock. Never tear down an active control lease."""
    if (session.possibly_energized or session.owner or session.control_pending or session.control_queue or session.stop_id):
        return False
    if session.sample:
        drive = session.sample["drive"]
        if (drive["mode"] != "idle" or drive["unconfirmed"] or
                any(n["torque"] for n in session.sample["nodes"][:10])):
            return False
    session.control_enabled = False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("VER002_SERIAL_PORT"),
                        help="CoreS3 COM port (or VER002_SERIAL_PORT)")
    parser.add_argument("--bind", default="0.0.0.0", help="Hub bind address")
    parser.add_argument("--listen-port", type=int, default=8794, help="Hub Socket.IO port")
    parser.add_argument("--console", action="store_true",
                        help="decode snapshots in terminal instead of starting Hub bridge")
    parser.add_argument("--recordings", type=Path, help="Optional local recordings directory")
    parser.add_argument("--watch-id", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.watch_id and args.console:
        parser.error("Watcher requires Hub mode")
    if not args.port:
        parser.error("Specify --port COMx or VER002_SERIAL_PORT")
    try:
        import serial  # noqa: F401
        if not args.console:
            from flask import Flask, jsonify, request
            from flask_socketio import SocketIO, emit
            from flask_cors import CORS
    except ImportError:
        parser.error("Install dependencies: python -m pip install -r link/host/requirements.txt")

    enabled = not args.console
    recorder = None
    if enabled:
        from ver002_auto import AutoRecorder
        recorder = AutoRecorder()
    session = Session(args.port, control_enabled=enabled, recorder=recorder)
    lock = threading.Lock()
    stop = threading.Event()

    mirror = None
    mirror_error = None
    config = Path.home() / ".yuuki-lab" / "sim_compare.yaml"
    if enabled:
        try:
            if config.is_file():
                from sim_client import start
                mirror = start(session, lock, stop, config)
        except Exception as exc:
            # Optional comparison must never prevent standalone USB operation.
            mirror_error = str(exc)
            print(f"Sim comparison disabled: {exc}", flush=True)

    def get_state():
        with lock:
            state = session.snapshot()
            if mirror:
                epoch = session.epoch
                history = tuple(session.live_feet) if state["streaming"] else ()
        if mirror:
            state["sim_sync"] = mirror.status(epoch, history)
        elif mirror_error:
            state["sim_sync"] = {"state": "config_error", "mode": "standby", "enabled": False}
        return state

    if not args.console:
        from m5_record_store import M5RecordStore
        from ver002_record_api import register_record_routes
        from policy_trace import register_routes
        store = M5RecordStore(args.recordings)
        app = Flask("ver002_bridge")
        CORS(app)
        record_lock = threading.Lock()
        record_session = None
        record_error = None
        def record_status():
            return {**store.status(), "error": record_error}
        def start_record(body):
            nonlocal record_session, record_error
            with record_lock:
                if stop.is_set():
                    return {"ok": False, "error": "Bridge closing"}
                state = get_state()
                if not state["streaming"]:
                    return {"ok": False, "error": "CoreS3 telemetry unavailable"}
                if not isinstance(body, dict):
                    return {"ok": False, "error": "bad request"}
                if not all(isinstance(body.get(k, ""), str) for k in ("name", "notes")):
                    return {"ok": False, "error": "bad name or notes"}
                record_error = None
                row = store.start(name=body.get("name", ""), notes=body.get("notes", ""),
                                  port=state["port"], atom_name="CoreS3", mode=state["mode"],
                                  hello=f"USB v{session.wire.VERSION} servo and foot feedback")
                record_session = state["session"]
                return row
        def stop_record():
            with record_lock:
                return store.stop()
        register_record_routes(app, store, start_record, stop_record)
        register_routes(app)
        sio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

        @app.get("/api/ver002/status")
        def status():
            return jsonify(get_state())

        @sio.on("connect")
        def on_connect():
            emit("ver002/state", get_state())
            emit("m5/record", record_status())

        calibration_lock = threading.Lock()

        @sio.on("ver002/imu/calibrate")
        def calibrate(body):
            if (not control_origin_allowed(request.remote_addr, request.headers.get("Origin"))
                    or not isinstance(body, dict) or not isinstance(body.get("action"), str)):
                return {"ok": False, "error": "接続元を確認してください"}
            action = body["action"]
            try:
                with calibration_lock:
                    with lock:
                        if session.boot is None or body.get("session") != f"{session.bridge_id}:{session.epoch}":
                            return {"ok": False, "error": "USB 接続を確認してください"}
                        cal = session.waist.prepare(action, session.clock())
                        if action == "yaw":
                            session.waist.apply(action, cal)
                            session.record("events", source="imu", reason="yaw")
                            return {"ok": True}
                    # No disk I/O while holding the USB/control lock.
                    from ver002_take import atomic, encode
                    imu.CONFIG.parent.mkdir(parents=True, exist_ok=True)
                    atomic(imu.CONFIG, encode(cal))
                    with lock:
                        session.calibration = cal
                        session.calibration_error = None
                        session.waist.apply(action, cal)
                        session.record("events", source="imu", reason=action, calibration=cal)
                return {"ok": True}
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            except OSError:
                return {"ok": False, "error": "IMU 補正を保存できません"}

        def publish_imu():
            previous = None
            while not stop.wait(.04):
                with lock:
                    data = session.waist.snapshot(session.clock())
                    key = (session.epoch, session.waist.seq, data and data.get("issue"))
                if data and key != previous:
                    sio.emit("ver002/imu", dict(data, session=f"{session.bridge_id}:{key[0]}"))
                    previous = key

        @sio.on("ver002/sim")
        def on_sim(body):
            if (not mirror or not isinstance(body, str) or
                    not control_origin_allowed(request.remote_addr, request.headers.get("Origin"))):
                return {"ok": False}
            return {"ok": mirror.select(body)}

        @sio.on("ver002/control")
        def on_control(body):
            with lock:
                if not enabled or not control_origin_allowed(request.remote_addr, request.headers.get("Origin")):
                    return {"ok": False, "error": "操作はローカルPC・プライベートLANからのみ可能です"}
                return session.request_control(request.sid, body)

        @sio.on("disconnect")
        def on_disconnect(*_):
            with lock:
                session.release(request.sid)

        # Disk-only whitelist. No motor, calibration or USB passthrough.
        @sio.on("m5/cmd")
        def on_cmd(body):
            if not isinstance(body, dict):
                return
            if body.get("op") == "record_start":
                result = start_record(body)
                if not result.get("ok"):
                    emit("m5/record", {**record_status(), "error": result.get("error")})
            elif body.get("op") == "record_stop":
                stop_record()

        def publish():
            nonlocal record_error
            while not stop.wait(0.25):
                state = get_state()
                try:
                    with record_lock:
                        if store.is_recording():
                            if not state["streaming"] or state["session"] != record_session:
                                store.stop("USB telemetry interrupted")
                                record_error = "USB telemetry interrupted; recording stopped"
                            else:
                                store.append(state["frame"])
                except OSError as exc:
                    record_error = str(exc)
                    try:
                        stop_record()
                    except OSError:
                        pass
                sio.emit("ver002/state", state)
                sio.emit("m5/record", record_status())

    worker = threading.Thread(target=read_usb, args=(session, lock, stop, args.watch_id), daemon=True)
    worker.start()
    print(f"Ver_002 USB v{session.wire.VERSION}, {session.mode}, {args.port}", flush=True)
    try:
        if args.console:
            last = None
            while not stop.wait(0.25):
                state = get_state()
                key = (state["session"], state["seq"], state["linked"], state["bus_state"], state["error"], session.waist.seq)
                if key != last:
                    print(state, flush=True)
                    last = key
        else:
            sio.start_background_task(publish)
            sio.start_background_task(publish_imu)
            print(f"Hub bridge: Socket.IO {args.bind}:{args.listen_port}", flush=True)
            def serve():
                sio.run(app, host=args.bind, port=args.listen_port, allow_unsafe_werkzeug=True,
                        use_reloader=False)

            if not args.watch_id:
                serve()
            else:
                # Only the parent owns this pipe. No HTTP shutdown/control endpoint.
                server = threading.Thread(target=serve, daemon=True)
                server.start()

                def supervise():
                    while True:
                        line = sys.stdin.readline()
                        if line and line.strip() != "release":
                            continue
                        with record_lock, lock:
                            if not line or (not store.is_recording() and release_for_upload(session)):
                                stop.set()
                                return
                        print("Stop torque and finish recording before pause", flush=True)

                threading.Thread(target=supervise, daemon=True).start()
                while server.is_alive() and not stop.wait(0.2):
                    pass
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join()
        if recorder:
            if args.watch_id:
                try:
                    print("VER002_COM_RELEASED", flush=True)
                except OSError:
                    pass  # Parent already exited. Still drain the take.
            recorder.close()
        if not args.console:
            stop_record()


if __name__ == "__main__":
    main()
