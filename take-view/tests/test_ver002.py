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


def make_trace(root, statuses=("ok", "ok", "timeout", "ok"), observed=12):
    take = Take(Roots(root, None), boot_id=42, controls={}, git_commit=None,
                firmware=None, start_ns=0, started_at=datetime.fromisoformat(DAY + "T16:32:12+09:00"))
    take.append("events", dict(source="hub", stage="stop_requested", reason="USER_STOP"), received_ns=100_000_000)
    take.append("commands", dict(stage="dispatch", op="stop", request_id=12), received_ns=120_000_000)
    take.append("events", dict(source="core", reason="OFF_REPORTED", request_id=12, seq=1), received_ns=198_000_000)
    take.append("events", dict(source="core", reason="REQUEST_OBSERVED", mode="idle",
                               request_id=observed), received_ns=201_000_000)
    for i, status in enumerate(statuses):
        stamp = i * 200_000_000
        joints = [dict(id=node, ch=ch, status=status, error=0, actual_deg=-2, goal_deg=0 if not i else None,
                       target_deg=10, volt=12, amp=.25, temp_c=55+i, torque=int(not i), raw=2025)
                  for ch, node in enumerate(ver002.IDS)]
        feet = [dict(id=node, status="ok", foot_grams=[(100 if node == 19 else 300) if i != 1 else 0] * 4,
                     foot_mv=[1, 2, 3, 4], foot_saturated_mask=0) for node in (19, 29)]
        take.append("telemetry", dict(seq=i, period_us=200000, scan_us=75000, tx_drops=0,
                    drive=dict(mode="idle" if i else "holding", request_id=12 if i else 11),
                    joints=joints, feet=feet), received_ns=stamp)
        take.append("diagnostics", dict(kind="usb", seq=i, crc_errors=[2, 4, 9, 0][i],
                    epoch=int(i > 1)), received_ns=stamp)
    take.finish("USB_DISCONNECT", end_ns=800_000_000)


def test_stop_and_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(tmp_path))
    make_trace(tmp_path)
    client = TestClient(app)
    a = client.get(BASE + "/analysis").json()
    review = a["review"]
    request, transition = review["traces"]
    assert request["reason"] == "USER_STOP" and request["observed"] == .201
    assert transition["off"] == ver002.IDS and transition["report"] == "OFF_REPORTED"
    assert review["nodes"][0]["rise"] == 3
    assert review["nodes"][0]["counts"] == {"ok": 3, "timeout": 1}
    assert review["crc"] == [{"t": .2, "count": 2}]
    assert {"usb_crc", "hot_servo", "rs485_loss"} <= {f["kind"] for f in a["findings"]}
    keys = "sys.right_pct,sys.left_pct,sys.missing_servos,sys.load_kg"
    s = client.get(BASE + "/window", params={"channels": keys}).json()["series"]
    assert s["sys.right_pct"]["v"] == [25, None, 25, 25]
    assert s["sys.left_pct"]["v"] == [75, None, 75, 75]
    assert s["sys.missing_servos"]["v"] == [0, 0, 10, 0]


def test_no_response_is_not_torque_off(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(tmp_path))
    make_trace(tmp_path, ("timeout",) * 4, observed=99)
    a = TestClient(app).get(BASE + "/analysis").json()
    assert a["review"]["all_missing"] == 4
    assert not {"hot_servo", "rs485_loss"} & {f["kind"] for f in a["findings"]}
    request, transition = a["review"]["traces"]
    assert "observed" not in request and transition["off"] == []


def test_initial_silence_and_later_loss_are_distinct(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(tmp_path))
    make_trace(tmp_path, ("timeout", "ok", "timeout", "ok"))
    a = TestClient(app).get(BASE + "/analysis").json()
    assert a["review"]["first_loss"] == 0
    assert a["review"]["first_reply"] == .2
    assert a["review"]["loss_after_reply"] == .4
    assert next(f for f in a["findings"] if f["kind"] == "rs485_loss")["first_offset"] == .4


@pytest.mark.parametrize("profile,kind,raw,diag_boot,diag_seq,limits,angle,excess", [
    ("previous_split", "feedback_range", 1820, 42, 2, [-20, 90], -20.0390625, .0390625),
    ("margins", "hold_range", 1831, 42, 2, [-19, 89], -19.072265625, .072265625),
    ("previous_split", "hold_range", 1820, 42, 2, [-20, 90], -20.0390625, .0390625),
    ("margins", "feedback_range", 1820, 99, 2, [-20, 90], None, None),
    ("margins", "feedback_range", 1820, 42, 1, [-20, 90], None, None),
    ("unknown", "feedback_range", 1820, 42, 2, None, -20.0390625, None),
])
def test_range_fault_uses_recorded_limits_and_matching_diagnostic(
        tmp_path, monkeypatch, profile, kind, raw, diag_boot, diag_seq, limits, angle, excess):
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(tmp_path))
    take = Take(Roots(tmp_path, None), boot_id=42, controls={}, git_commit=None,
                firmware=None, limits_profile=profile, start_ns=0,
                started_at=datetime.fromisoformat(DAY + "T16:32:12+09:00"))
    for i, mode in enumerate(("holding", "fault"), 1):
        stamp = i * 100_000_000
        # The post-stop position is different from the frozen fault detail.
        joints = [dict(id=node, ch=ch, status="ok", error=0, actual_deg=-19,
                       goal_deg=0, volt=12, amp=.1, torque=int(i == 1), raw=1832)
                  for ch, node in enumerate(ver002.IDS)]
        feet = [dict(id=node, status="ok", foot_grams=[100]*4,
                     foot_mv=[1]*4, foot_saturated_mask=0) for node in (19, 29)]
        drive = dict(mode=mode, fault=kind if i == 2 else "none",
                     fault_ch=3 if i == 2 else None, request_id=123, unconfirmed=0)
        take.append("telemetry", dict(seq=i, period_us=100000, scan_us=75000,
                    tx_drops=0, drive=drive, joints=joints, feet=feet), received_ns=stamp)
    take.append("diagnostics", dict(kind="timing", seq=diag_seq, boot_id=diag_boot,
                fault_detail=raw), received_ns=200_000_000)
    take.append("events", dict(source="core", reason="OFF_REPORTED",
                request_id=123, seq=2), received_ns=200_000_000)
    take.finish("USB_DISCONNECT", end_ns=300_000_000)
    client = TestClient(app)
    response = client.get(BASE + "/analysis")
    assert response.status_code == 200
    data = response.json()
    assert data["joint_ids"] == ver002.IDS
    trace = data["review"]["traces"][0]
    assert trace["ch"] == 3 and trace["off"] == ver002.IDS and trace["report"] == "OFF_REPORTED"
    fault = trace["range_fault"]
    assert fault["id"] == 14 and fault["limits_deg"] == limits and fault["angle_deg"] == angle
    assert fault["raw"] == (raw if angle is not None else None)
    assert fault.get("excess_deg") == excess
    assert fault.get("boundary") == ("lower" if excess is not None else None)
