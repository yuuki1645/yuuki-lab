from datetime import datetime
from io import BytesIO
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from serve import app
from take_view import ver002
from private_storage import PRIVATE, Roots
from ver002_take import Take, atomic, encode, digest
from ver002_archive import publish, verify
from ver002_sim_analysis import FILES

DAY = "2027-01-01"


def fixture(root, n=3, events_only=False):
    (root / "Dropbox").mkdir(parents=True, exist_ok=True)
    roots = Roots(root / "SSD", root / "Dropbox" / PRIVATE)
    take = Take(roots, boot_id=42, controls={}, git_commit=None, firmware=None, start_ns=0,
                started_at=datetime.fromisoformat(DAY + "T10:02:40+09:00"))
    for i in range(n):
        t = 200_000_000 * i
        joints = [dict(id=node, ch=ch, status="ok", error=0, actual_deg=i, goal_deg=2,
                       target_deg=2, volt=12, amp=.25, temp_c=35, torque=1, raw=2025)
                  for ch, node in enumerate(ver002.IDS)]
        feet = [dict(id=node, status="ok", foot_grams=[250]*4, foot_mv=[100]*4,
                     foot_saturated_mask=int(node == 29 and i == 1)) for node in (19, 29)]
        take.append("telemetry", dict(seq=i, uptime_ms=i*200, period_us=200000, scan_us=75000,
                    tx_drops=0, drive=dict(mode="holding"), joints=joints, feet=feet), received_ns=t)
        mode = "preview" if i == 0 else "follow"
        packet = dict(seq=i, revision=1, received_ns=t+(160_000_000 if i == 2 else 50_000_000),
                      sync_mode=mode, real_time_factor=.7, com_world_m=[0, .1, .43],
                      base=dict(position_m=[0, 0, .75]), secret="PRIVATE_CONTEXT",
                      joints=[dict(id=node, ch=ch, actual_deg=3, goal_deg=2, torque_nm=.35)
                              for ch, node in enumerate(ver002.IDS)],
                      feet=dict(left=dict(normal_n=9.80665), right=dict(normal_n=None)))
        sample = dict(packet=packet, connection=1, selected=mode, offset_ns=0, rtt_ns=4_000_000)
        event = dict(state="disconnected" if i == 2 else "ready", fallen=i == 0)
        take.sim.append((event, None if events_only else sample), t+180_000_000)
    return roots, take.finish("USB_DISCONNECT", end_ns=n*200_000_000)


@pytest.mark.parametrize("legacy", [True, False])
def test_sim(tmp_path, monkeypatch, legacy):
    roots, folder = fixture(tmp_path)
    manifest = verify(folder)
    if legacy:
        for name in FILES:
            del manifest["files"][name]
            (folder / name).unlink()
        atomic(folder / "manifest.json", encode(manifest))
    publish(roots, folder)
    copied = roots.dropbox / folder.relative_to(roots.local)
    assert verify(copied) == verify(folder)
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(roots.dropbox))
    api = TestClient(app)
    url = f"/api/lab/takes/{DAY}/{folder.name}"
    info = api.get(url + "/analysis").json()["sim"]
    assert (info["matched"], info["samples"], info["follow"]) == (2, 3, 1)
    assert info["joints"][0]["mean"] == -2
    assert info["feet"]["left"]["n"] == 0
    assert [e["kind"] for e in info["alerts"]] == ["fallen", "disconnected"]
    data = api.get(url + "/sim-window?joint=3").json()
    assert data["t"] == [.05, .25, .56]
    assert data["series"]["j3.actual"]["v"] == [0, 1, None]
    assert data["series"]["j3.diff"]["v"] == [-3, -2, None]
    assert data["series"]["left"]["v"] == [1, None, None]
    assert data["series"]["sim_left"]["v"] == [1, 1, 1]
    assert api.get(url + "/sim-window?source=public").status_code == 404
    assert api.get(url + "/sim-window?joint=10").status_code == 422
    with ZipFile(BytesIO(api.get(url + "/analysis.zip").content)) as z:
        for name in FILES:
            assert b"PRIVATE_CONTEXT" not in z.read(name)
            if not legacy:
                assert z.read(name).decode() == (copied / name).read_text(encoding="utf-8")
        assert json.loads(z.read("summary.json"))["sim"]["matched"] == 2
    with (copied / "comparison.jsonl").open("ab") as f:
        f.write(b" ")
    assert api.get(url + "/analysis").status_code == 422


def test_bad_pair_leaves_hardware_visible(tmp_path, monkeypatch):
    roots, folder = fixture(tmp_path)
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(roots.local))
    path = folder / "comparison.jsonl"
    rows = path.read_text().splitlines()
    first = json.loads(rows[0])
    first["data"]["real_seq"] = 88
    atomic(path, encode(first) + "\n".join(rows[1:]) + "\n")
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"][path.name] = digest(path)
    atomic(folder / "manifest.json", encode(manifest))
    data = TestClient(app).get(f"/api/lab/takes/{DAY}/{folder.name}/analysis").json()
    assert data["sim_error"] and data["sample_count"] == 3


def test_event_only(tmp_path, monkeypatch):
    roots, folder = fixture(tmp_path, events_only=True)
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(roots.local))
    info = TestClient(app).get(f"/api/lab/takes/{DAY}/{folder.name}/analysis").json()["sim"]
    assert info["samples"] == 0 and info["match_rate"] is None and info["alerts"]


def test_long_recording(tmp_path, monkeypatch):
    roots, folder = fixture(tmp_path, n=3100)
    monkeypatch.setenv("LAB_EXPERIMENTS_ROOT", str(roots.local))
    api = TestClient(app)
    url = f"/api/lab/takes/{DAY}/{folder.name}"
    wide = api.get(url + "/sim-window").json()
    assert wide["mode"] == "envelope"
    assert max(v for v in wide["series"]["j0.actual"]["max"] if v is not None) == 3099
    assert api.get(url + "/sim-window?from=1&to=3").json()["mode"] == "raw"
    assert len((folder / FILES[-1]).read_text().splitlines()) <= 1001
    assert api.get(url + "/analysis").json()["sim"]["samples"] == 3100
