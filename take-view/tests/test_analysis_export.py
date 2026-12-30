"""USB v20 emulator -> recorder -> private desktop copy -> viewer -> ZIP."""
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from serve import app
from take_view import ver002
from ver002_archive import verify
from ver002_auto import AutoRecorder


def test_usb_to_analysis(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "link/tests"))
    from test_ver002_v20 import Clock, Session, hello20, p, sample

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("LAB_EXPERIMENTS_ROOT", raising=False)
    ssd = tmp_path / "SSD"
    private = tmp_path / "Dropbox/Private_YuukiLab_Data"
    private.parent.mkdir()
    settings = tmp_path / ".yuuki-lab/storage.yaml"
    settings.parent.mkdir()
    settings.write_text(f"local_root: {ssd}\ndropbox_root: {private}\n", encoding="utf-8")
    recorder = AutoRecorder()
    try:
        clock = Clock()
        session = Session("fake", clock, control_enabled=True, recorder=recorder)
        session.connection(True)
        request = p.REQUEST_STRUCT.unpack(session.tick()[5:-2])[1]
        session.feed(hello20(request) + sample(1))
        session.event("PRIVATE_LOG_SHOULD_NOT_BE_EXPORTED")
        assert session.request_control("fixture", dict(op="arm", mask=1023))["ok"]
        session.tick()
        session.feed(sample(2, session.next_id, 1023))
        clock.now = .651
        session.tick()
        session.feed(sample(4, session.next_id))
        session.connection(False, "simulated")
    finally:
        recorder.close()

    manifest, = ssd.glob("experiments/*/*/*/*/manifest.json")
    folder = manifest.parent
    copy = private / folder.relative_to(ssd)
    original = verify(folder)
    assert verify(copy) == original
    assert not (private.parent / "Public_YuukiLab_Data").exists()
    client = TestClient(app)
    for source in ("ssd", "local"):
        day = client.get("/api/lab/days", params={"source": source}).json()["days"][0]["day"]
        url = f"/api/lab/takes/{day}/{folder.name}"
        analysis = client.get(url + "/analysis", params={"source": source}).json()
        assert analysis["sample_count"] == 3
        response = client.get(url + "/analysis.zip", params={"source": source})
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            assert set(archive.namelist()) == {"summary.json", "README.md", "timeline.csv",
                                              "events.jsonl", "commands.jsonl"}
            content = b"".join(archive.read(name) for name in archive.namelist())
            assert b"PRIVATE_LOG_SHOULD_NOT_BE_EXPORTED" not in content
            assert str(tmp_path).encode() not in content
            report = json.loads(archive.read("summary.json"))
            assert report["recording"]["experiment_id"] == original["experiment_id"]
            assert report["recording"]["reason"] == "USB_DISCONNECT"
            assert report["review"] == analysis["review"]
            assert report["system"]["seq_dropped_total"] == 1
            assert [joint["id"] for joint in report["joints"]] == ver002.IDS
            assert any(row.get("reason") == "OWNER_EXPIRED" and "observed" in row
                       for row in report["review"]["traces"])
            timeline = archive.read("timeline.csv")
            assert timeline == client.get(url + "/export.csv", params={"source": source}).content
            rows = list(csv.DictReader(StringIO(timeline.decode())))
            assert [row["sys.seq"] for row in rows] == ["1", "2", "4"]
            assert [row["j9.torque"] for row in rows] == ["0", "1", "0"]
            assert rows[0]["j9.cmd"] == ""
    assert verify(folder) == verify(copy) == original
    assert client.get(url + "/analysis.zip?source=public").status_code == 404
    (copy / "events.jsonl").write_text("")
    assert client.get(url + "/analysis.zip?source=local").status_code == 422
    assert client.get(url + "/analysis.zip?source=ssd").status_code == 200
