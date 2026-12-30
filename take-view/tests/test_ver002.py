"""Exercise the actual recorder and the read-only analysis API together."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from serve import app
from take_view import ver002
from private_storage import Roots
from ver002_take import Take

DAY = "2026-12-30"
BASE = f"/api/lab/takes/{DAY}/001_163212"


@pytest.fixture
def recording(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(tmp_path))
    take = Take(Roots(tmp_path, None), boot_id=42, controls={}, git_commit=None,
                firmware=None, start_ns=0, started_at=datetime.fromisoformat(DAY + "T16:32:12+09:00"))
    for i, seq in enumerate([1, 4]):
        stamp = i * 200_000_000
        joints = [dict(id=node, ch=ch, status="ok", error=0, actual_deg=-2, goal_deg=0,
                       target_deg=10, volt=12, amp=.25, temp_c=35, torque=1, raw=2025)
                  for ch, node in enumerate(ver002.IDS)]
        if i:
            joints[0]["status"] = "timeout"
        feet = [dict(id=node, status="ok", foot_grams=[100, 200, 300, 400],
                     foot_mv=[1, 2, 3, 4], foot_saturated_mask=i if node == 29 else 0)
                for node in [19, 29]]
        take.append("telemetry", dict(seq=seq, uptime_ms=i*200, period_us=120000, scan_us=75000,
                                     tx_drops=0, drive=dict(mode="idle"), joints=joints, feet=feet),
                    received_ns=stamp)
        take.append("diagnostics", dict(kind="usb", seq=seq, crc_errors=i), received_ns=stamp)
        take.append("diagnostics", dict(kind="timing", seq=seq, boot_id=42+i, control_ms=5), received_ns=stamp)
    take.append("events", dict(message="RS485 ID 11: ok error=0"), received_ns=100)
    take.finish("USB_DISCONNECT", end_ns=300_000_000)
    return take.path


def test_recording(recording):
    client = TestClient(app)
    assert client.get("/api/lab/takes", params={"day": DAY}).json()["takes"][0]["take_id"] == recording.name
    a = client.get(BASE + "/analysis").json()
    assert a["system_stats"]["crc_errors"] == 1
    assert a["system_stats"]["seq_dropped_total"] == 2
    assert a["context"]["servos"] == ["SM105BL"] * 10
    expected = {"j0.target": [10, 10], "j0.cmd": [0, None], "j0.corr": [-2, None],
                "j0.err": [-2, None], "j0.watt": [3, None], "j9.torque": [1, 1],
                "foot.force_kg": [1, 1], "foot_left.force_kg": [1, None],
                "foot_left.tl_mv": [1, 1], "sys.control_ms": [5, None]}
    series = client.get(BASE + "/window", params={"channels": ",".join(expected)}).json()["series"]
    for key, values in expected.items():
        assert series[key]["v"] == values
    assert "goal_deg" in client.get(BASE + "/sample?index=0").json()["raw_line"]
    assert "j9.temp_c" in client.get(BASE + "/export.csv").text
    assert a["events"][0]["level"] == "info"
    assert "error=0" in client.get(BASE + "/events").json()["events"][0]["text"]


def test_recheck_integrity_and_hide_incomplete(recording):
    client = TestClient(app)
    assert client.get(BASE + "/analysis").status_code == 200
    (recording / "events.jsonl").write_text("")
    assert client.get(BASE + "/analysis").status_code == 422
    (recording / "manifest.json").unlink()
    assert not client.get("/api/lab/takes", params={"day": DAY}).json()["takes"]
