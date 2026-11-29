# -*- coding: utf-8 -*-
"""Published catalog listing and zip unpack. No network."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from take_view import public_catalog
from take_view import router as lab_router
from take_view.public_catalog import extract_take_zip


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(lab_router.router)
    return TestClient(app)


def test_public_days_come_from_the_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list does not require the take bodies to be on disk."""
    manifest = tmp_path / "public_takes.json"
    manifest.write_text(
        json.dumps(
            {
                "takes": [
                    {"path": "2026/11/29/001_091916", "day": "2026-11-29", "take_id": "001_091916", "format_id": "core_take_v2"},
                    {"path": "sim/2026/11/28/001_132301", "day": "2026-11-28", "take_id": "001_132301", "format_id": "sim_play_v1"},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(public_catalog, "MANIFEST_PATH", manifest)
    monkeypatch.setattr(public_catalog, "CACHE_ROOT", tmp_path / "cache")
    body = _client().get("/api/lab/days", params={"source": "public"}).json()
    assert [item["day"] for item in body["days"]] == ["2026-11-29", "2026-11-28"]
    takes = _client().get("/api/lab/takes", params={"source": "public", "day": "2026-11-28"}).json()
    assert takes["takes"][0]["side"] == "sim"
    assert takes["takes"][0]["cached"] is False


def test_extract_writes_the_take_and_refuses_to_climb(tmp_path: Path) -> None:
    """Dropbox zips the folder name around the files. A .. entry must not escape."""
    archive = tmp_path / "take.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("001_091916/meta.json", "{}")
        bundle.writestr("001_091916/sensors/part-000.jsonl", "{}\n")
        bundle.writestr("001_091916/../../outside.txt", "nope")
    dest = tmp_path / "cache" / "2026" / "11" / "29" / "001_091916"
    extract_take_zip(archive, dest)
    assert (dest / "meta.json").is_file()
    assert (dest / "sensors" / "part-000.jsonl").is_file()
    assert not (tmp_path / "outside.txt").exists()
