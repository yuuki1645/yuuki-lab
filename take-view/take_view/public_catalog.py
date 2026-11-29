# -*- coding: utf-8 -*-
"""Public take list, and a cache of the takes a viewer has opened.

public_takes.json names every published take and its Dropbox view link.
Opening one take downloads that folder only. Later opens read the cache.
The Dropbox app key never appears here.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import urllib.parse
import zipfile
from pathlib import Path

import httpx

from take_view.lab_takes import ERR_NOT_FOUND, SUPPORTED_FORMATS, LabError
from take_view.schemas import LabDay, LabDaysResponse, LabTakeMeta, LabTakesResponse

# Written by the desktop publisher. Viewers receive it with the clone.
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "public_takes.json"

# One folder per opened take. The layout matches the lab archive, including sim/.
CACHE_ROOT = Path.home() / ".yuuki-lab" / "public-cache"

# Two clicks on the same take must not unzip over each other.
_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}

ERR_CATALOG = "公開一覧がありません"
ERR_DOWNLOAD = "この take を Dropbox から取得できませんでした"
ERR_ZIP = "Dropbox の応答が zip ではありませんでした"


def list_public_days() -> LabDaysResponse:
    """Days in the published catalog. Newest first. Nothing is downloaded."""
    rows = _rows()
    counts: dict[str, int] = {}
    for row in rows:
        day = str(row.get("day") or "")
        if not day:
            continue
        counts[day] = counts.get(day, 0) + 1
    days = [LabDay(day=day, take_count=count) for day, count in counts.items()]
    days.sort(key=lambda item: item.day, reverse=True)
    root = CACHE_ROOT
    return LabDaysResponse(root=str(root), available=True, days=days)


def list_public_takes(day: str) -> LabTakesResponse:
    """Catalog rows for one day. cached is true once that folder is on disk."""
    matched = [row for row in _rows() if row.get("day") == day]
    if not matched:
        raise LabError(404, ERR_NOT_FOUND)
    takes = [_meta_from_row(row) for row in matched]
    takes.sort(key=lambda item: item.started_at or "", reverse=True)
    return LabTakesResponse(day=day, takes=takes)


def ensure_cached(day: str, take_id: str, side: str | None) -> Path:
    """The take folder on disk. Download it the first time someone opens it."""
    row = _find(day, take_id, side)
    relative = str(row["path"]).replace("\\", "/").strip("/")
    dest = (CACHE_ROOT / relative).resolve()
    _inside_cache(dest)
    if (dest / "meta.json").is_file():
        return dest
    with _lock(relative):
        # Another request may have finished while this one waited.
        if (dest / "meta.json").is_file():
            return dest
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _download_zip(str(row["url"]), dest)
    if not (dest / "meta.json").is_file():
        raise LabError(502, ERR_DOWNLOAD)
    return dest


def extract_take_zip(archive: Path, dest: Path) -> None:
    """Copy the take folder out of a Dropbox zip. Paths that climb out are refused."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(archive) as bundle:
        names = [item.filename.replace("\\", "/") for item in bundle.infolist() if not item.is_dir()]
        metas = [name for name in names if name.endswith("meta.json") and ".." not in name.split("/")]
        if not metas:
            raise LabError(502, ERR_ZIP)
        # The shortest path is the take itself, not a nested copy.
        prefix = min(metas, key=lambda name: name.count("/")).rsplit("meta.json", 1)[0]
        for info in bundle.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if ".." in name.split("/") or not name.startswith(prefix):
                continue
            relative = name[len(prefix) :]
            if not relative:
                continue
            target = (dest / relative).resolve()
            _inside(root, target)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def _rows() -> list[dict]:
    """Every published take. An empty catalog is a broken clone, not an empty day."""
    if not MANIFEST_PATH.is_file():
        raise LabError(404, ERR_CATALOG)
    try:
        payload = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LabError(404, ERR_CATALOG) from exc
    rows = payload.get("takes") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise LabError(404, ERR_CATALOG)
    return [row for row in rows if isinstance(row, dict)]


def _find(day: str, take_id: str, side: str | None) -> dict:
    """One catalog row. side picks sim when the same take name exists on both."""
    wanted = side if side in ("robot", "sim") else None
    matches = []
    for row in _rows():
        if row.get("day") != day or row.get("take_id") != take_id:
            continue
        if wanted is not None and _side(str(row.get("path") or "")) != wanted:
            continue
        matches.append(row)
    if not matches:
        raise LabError(404, ERR_NOT_FOUND)
    if len(matches) > 1:
        from take_view.lab_takes import ERR_AMBIGUOUS

        raise LabError(409, ERR_AMBIGUOUS)
    return matches[0]


def _meta_from_row(row: dict) -> LabTakeMeta:
    """List fields the publisher copied from meta.json. Sensors stay on Dropbox."""
    path = str(row.get("path") or "")
    format_id = str(row.get("format_id") or "") or None
    relative = path.replace("\\", "/").strip("/")
    cached = (CACHE_ROOT / relative / "meta.json").is_file() if relative else False
    return LabTakeMeta(
        day=str(row.get("day") or ""),
        take_id=str(row.get("take_id") or ""),
        format_id=format_id,
        side=_side(path),
        started_at=row.get("started_at") if isinstance(row.get("started_at"), str) else None,
        sample_count=row.get("sample_count") if isinstance(row.get("sample_count"), int) else None,
        stop_reason=row.get("stop_reason") if isinstance(row.get("stop_reason"), str) else None,
        duration_sec=row.get("duration_sec") if isinstance(row.get("duration_sec"), (int, float)) else None,
        supported=format_id in SUPPORTED_FORMATS,
        cached=cached,
    )


def _side(path: str) -> str:
    """sim/ at the front of the published path is a playback."""
    return "sim" if path.replace("\\", "/").startswith("sim/") else "robot"


def _download_zip(url: str, dest: Path) -> None:
    """Follow the view link with dl=1 and unpack that folder only."""
    download = _dl_url(url)
    # mkstemp opens the file. Close that handle before writing the zip ourselves.
    handle, name = tempfile.mkstemp(suffix=".zip", prefix="take-")
    os.close(handle)
    tmp = Path(name)
    try:
        # A take can be large. The connection may be slow, so the read has no short cap.
        timeout = httpx.Timeout(30.0, read=None)
        with httpx.stream("GET", download, follow_redirects=True, timeout=timeout) as response:
            response.raise_for_status()
            first = True
            with tmp.open("wb") as out:
                for chunk in response.iter_bytes(256 * 1024):
                    if first:
                        # Dropbox sometimes returns an HTML page instead of the zip.
                        if not chunk.startswith(b"PK"):
                            raise LabError(502, ERR_ZIP)
                        first = False
                    out.write(chunk)
        if first:
            raise LabError(502, ERR_ZIP)
        extract_take_zip(tmp, dest)
    except LabError:
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        raise
    except httpx.HTTPError as exc:
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        raise LabError(502, ERR_DOWNLOAD) from exc
    finally:
        tmp.unlink(missing_ok=True)


def _dl_url(url: str) -> str:
    """The same view link, asking Dropbox for the folder zip."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=False)
    query.pop("st", None)
    query["dl"] = ["1"]
    flat = [(key, values[0]) for key, values in query.items() if values]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(flat), ""))


def _lock(key: str) -> threading.Lock:
    """One lock per take path."""
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def _inside_cache(path: Path) -> None:
    """The published path must stay under the cache."""
    _inside(CACHE_ROOT.resolve(), path)


def _inside(root: Path, path: Path) -> None:
    """Refuse a zip entry that would write outside dest."""
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise LabError(400, ERR_NOT_FOUND) from exc
