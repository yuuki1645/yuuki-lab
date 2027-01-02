"""Automatic capture. Only begin/emit/end/status run under the bridge session lock."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
from threading import Thread
import time

from private_storage import Roots, settings
from ver002_archive import Archive
from ver002_take import Take, atomic, encode

# Reference values from the matching firmware source, not measured registers.
CONTROLS = dict(lease_ms=900, monitor_ms=125, torque_limit_raw=400,
                speed_raw=69, ramp_counts_s=68, follow_counts=91, pause_counts=68,
                stall_ms=4000, owner_ms=650, feedback_ms=1000, command_ms=1500)


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=2, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


@dataclass
class Segment:
    boot: int
    limits_profile: str = "margins"
    protective_hold: bool = False
    start: int = field(default_factory=time.monotonic_ns)
    wall: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    lost: Counter = field(default_factory=Counter)
    reason: str = ""
    end: int = 0
    ended: datetime | None = None
    frames: int = 0
    folder: str = ""
    sim_state: tuple | None = None
    sim_key: tuple | None = None


class AutoRecorder:
    def __init__(self, local=None, capacity=4096):
        self.archive = None
        self.local = local
        self.capacity = capacity
        self.queue = Queue(capacity + 64)  # reserve room for stop and lifecycle events
        self.segment = None
        self.error = self.copy_error = None
        self.thread = Thread(target=self._run, name="ver002-writer", daemon=True)
        self.thread.start()

    def begin(self, boot, *, limits_profile="margins", protective_hold=False):
        if self.segment and self.segment.boot == boot:
            return
        self.end("CORE_RESTART")
        self.segment = Segment(boot, limits_profile=limits_profile, protective_hold=protective_hold)
        self.emit("events", dict(source="bridge", reason="USB_HELLO", boot_id=boot))

    def emit(self, stream, data):
        seg = self.segment
        if seg is None:
            return
        # A burst of IMU frames must not displace drive events or joint snapshots.
        limit = max(1, self.capacity // 3) if stream == "imu" else self.capacity
        if stream != "events" and self.queue.qsize() >= limit:
            seg.lost[stream] += 1
            return
        try:
            self.queue.put_nowait((seg, stream, data, time.monotonic_ns()))
        except Full:
            seg.lost[stream] += 1

    def record_sim(self, event, sample, stamp):
        """Session lock held. Coalesce repeated polls and reserve space for USB."""
        seg = self.segment
        if seg is None or stamp < seg.start:
            return
        state = tuple(sorted(event.items()))
        if sample:
            packet = sample["packet"]
            key = (sample["connection"], packet["revision"], packet["seq"])
            if key == seg.sim_key:
                sample = None
        if state == seg.sim_state:
            event = None
        if not event and not sample:
            return
        if self.queue.qsize() >= max(1, self.capacity // 2):
            seg.lost["sim"] += 1
            return
        try:
            self.queue.put_nowait((seg, "sim", (event, sample), stamp))
        except Full:
            seg.lost["sim"] += 1
            return
        seg.sim_state = state
        if sample:
            seg.sim_key = key

    def end(self, reason):
        seg = self.segment
        if seg:
            self.emit("events", dict(source="bridge", reason=reason))
            seg.end = time.monotonic_ns()
            seg.ended = datetime.now(timezone.utc)
            seg.reason = reason
            self.segment = None
            try:
                self.queue.put_nowait((seg, "finish", None, seg.end))
            except Full:
                # The writer also checks for segment changes and queue drain.
                self.error = "自動記録キュー上限・欠落あり"

    def status(self):
        s = self.segment
        copy = self.archive.status if self.archive else {}
        return dict(active=bool(s and s.folder and not self.error),
                    folder=s.folder if s else None, frames=s.frames if s else 0,
                    dropped=sum(s.lost.values()) if s else 0, pending=self.queue.qsize(),
                    error=self.error, copy_error=self.copy_error or copy.get("copy_error"),
                    copy_state=copy.get("copy_state"), copy_folder=copy.get("copy_folder"))

    def close(self):
        # Only after USB shutdown, outside the session lock.
        self.end("BRIDGE_EXIT")
        while self.thread.is_alive():
            try:
                self.queue.put(None, timeout=.25)
                break
            except Full:
                continue
        self.thread.join()

    def _run(self):
        archive = None
        try:
            try:
                roots = Roots(Path(self.local), None) if self.local else settings()
            except (ValueError, OSError, RuntimeError):
                logging.exception("Invalid storage settings")
                roots = Roots(Path.home() / "YuukiLab_Data", None)
                self.copy_error = "storage.yaml 設定異常・既定SSDのみに記録"
            archive = Archive(roots)
            self.archive = archive
            self._consume(roots, archive, revision())
        except Exception:
            logging.exception("Automatic recording unavailable")
            self.error = "自動記録を開始できません"
        finally:
            if archive:
                archive.close()

    def _consume(self, roots, archive, commit):
        current = take = None
        flushed = 0

        def finish():
            nonlocal take
            if take:
                take.meta["dropped_by_stream"] = dict(current.lost)
                path = take.finish(current.reason, dropped=sum(current.lost.values()),
                                   end_ns=current.end, ended_at=current.ended.astimezone())
                take = None
                archive.submit(path)
                try:
                    (path / ".open.json").unlink(missing_ok=True)
                except OSError:
                    logging.exception("Finalized take has a leftover marker")

        while True:
            item = ()
            try:
                try:
                    item = self.queue.get(timeout=.25)
                except Empty:
                    if current and current.reason and self.queue.empty():
                        finish()
                    elif take:
                        take.flush()
                    continue
                if item is None:
                    finish()
                    return
                seg, stream, data, stamp = item
                if current is not seg:
                    finish()
                    current = seg
                    take = Take(roots, boot_id=seg.boot, git_commit=commit, firmware=None,
                                controls={**CONTROLS, **({"torque_limit_raw":250} if seg.limits_profile != "margins" else {}),
                                          **({"pause_counts":34} if not seg.protective_hold or seg.limits_profile != "margins" else {}),
                                          **({"owner_ms":1500, "owner_hold_ms":900, "owner_warn_ms":500, "recovery_ms":1000} if seg.protective_hold else {})},
                                limits_profile=seg.limits_profile, start_ns=seg.start, started_at=seg.wall.astimezone())
                    atomic(take.path / ".open.json", encode(take.meta))
                    seg.folder = take.path.name
                    self.error = None
                if not take:
                    continue
                if stream == "finish":
                    finish()
                elif stream == "sim":
                    take.sim.append(data, stamp)
                elif stream == "telemetry":
                    take.snapshot(data, received_ns=stamp)
                    seg.frames += 1
                else:
                    take.append(stream, data, received_ns=stamp)
                if take and time.monotonic() - flushed >= .5:
                    take.flush()
                    flushed = time.monotonic()
            except Exception:
                logging.exception("Automatic take write failed")
                self.error = "自動記録失敗・SSD容量と保存設定を確認"
                if take:
                    try:
                        take.abort()
                    except OSError:
                        pass
                    take = None
                if item is None:
                    return
