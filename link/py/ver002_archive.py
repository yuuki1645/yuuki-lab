"""Private, local filesystem publication only. No cloud API or shared links."""
from __future__ import annotations

import csv
import hashlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import re
import shutil
import logging
from tempfile import mkdtemp
from threading import Event, Thread
import time

from private_storage import Roots, check_tree, settings
from ver002_sim_analysis import FILES as REPORT_FILES
from ver002_sim_record import FILES as SIM_FILES
from ver002_take import DOCS, FILES, FORMAT, atomic, digest

TAKE = re.compile(r"[0-9]{3,}_[0-9]{6}")
GUIDES = {"PROJECT.md": "PROJECT.md", "DATA_SCHEMA.md": FORMAT + ".md"}


def read_json(path):
    check_tree(path)
    return json.loads(path.read_text(encoding="utf-8"))


def verify(folder):
    manifest = read_json(folder / "manifest.json")
    allowed = (FILES, FILES + SIM_FILES, FILES + SIM_FILES + REPORT_FILES)
    allowed += tuple(names + ("imu.jsonl",) for names in allowed)
    if manifest["format_id"] != FORMAT or not any(set(manifest["files"]) == set(names) for names in allowed):
        raise ValueError("Unexpected file list")
    for name in manifest["files"]:
        path = folder / name
        check_tree(path)
        if not path.is_file() or digest(path) != manifest["files"][name]:
            raise ValueError(f"Verification failed: {name}")
    meta = read_json(folder / "meta.json")
    for name in SIM_FILES + ("imu.jsonl",):
        if (name in manifest["files"]) != (name[:-6] in meta["counts"]):
            raise ValueError("Inconsistent optional streams")
    if meta["experiment_id"] != manifest["experiment_id"] or meta["format_id"] != FORMAT:
        raise ValueError("Inconsistent experiment ID or format")
    return manifest


def guides(root):
    check_tree(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, source in GUIDES.items():
        # Preserve user edits to project notes.
        dest = root / name
        check_tree(dest)
        if not dest.exists():
            atomic(dest, (DOCS / source).read_text(encoding="utf-8"))


def index(day):
    """One recording PC owns the day. Readers never update the index."""
    check_tree(day)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["experiment_id", "folder", "started_at", "duration_s", "name",
                     "reason", "frames", "events", "dropped"])
    for folder in sorted(day.iterdir()):
        if not TAKE.fullmatch(folder.name):
            continue
        check_tree(folder)
        if not (folder / "manifest.json").is_file():
            continue
        meta = read_json(folder / "meta.json")
        if meta["format_id"] != FORMAT:
            continue
        row = [meta["experiment_id"], folder.name, meta["started_at"],
               round(meta["duration_ns"] / 1e9, 3), meta["name"], meta["reason"],
               meta["counts"]["telemetry"], meta["counts"]["events"], meta["dropped"]]
        writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                         else v for v in row])
    atomic(day / "index.csv", out.getvalue())


def receipt(roots, manifest):
    # A receipt is only for this local desktop path, not cloud sync confirmation.
    return hashlib.sha256(str(roots.dropbox).encode()).hexdigest() + ":" + manifest["experiment_id"]


BACKOFF = (.5, 1, 2, 4, 8)


def publish(roots: Roots, folder: Path, *, progress=None):
    """Share one bounded retry budget across the whole publication."""
    delays = iter(BACKOFF)

    def retry_locked(action):
        while True:
            try:
                return action()
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33):
                    raise
                delay = next(delays, None)
                if delay is None:
                    raise
                logging.warning("Locked during publication of %s, retry in %ss: %s",
                                folder.name, delay, exc)
                if progress:
                    progress("retrying", folder)
                time.sleep(delay)

    if progress:
        progress("copying", folder)
    return retry_locked(lambda: _publish(roots, folder, retry_locked))


def _stage_parent(roots, day):
    # Keep temporary contents outside the sync tree whenever rename is possible.
    return roots.local if roots.local.stat().st_dev == day.stat().st_dev else day


def _publish(roots: Roots, folder: Path, retry_locked):
    """Close locally first. A failed copy remains eligible for retry without a queue file."""
    relative = folder.relative_to(roots.local / "experiments")
    if not re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}/" + TAKE.pattern, relative.as_posix()):
        raise ValueError("Not a take directory")
    manifest = verify(folder)
    guides(roots.local)
    index(folder.parent)
    if roots.dropbox is None:
        atomic(folder / ".indexed", manifest["experiment_id"])
        return "local_only"
    dest = roots.dropbox / "experiments" / relative
    check_tree(dest)
    if not roots.dropbox.parent.is_dir():
        raise FileNotFoundError("Dropbox desktop folder unavailable")
    guides(roots.dropbox)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        stage = Path(mkdtemp(prefix=".copy-", dir=_stage_parent(roots, dest.parent)))
        try:
            if REPORT_FILES[0] in manifest["files"]:
                (stage / "analysis").mkdir()
            for name in (*manifest["files"], "manifest.json"):
                shutil.copyfile(folder / name, stage / name)
            if verify(stage) != manifest:
                raise ValueError("Source changed while copying")

            def promote():
                check_tree(dest)
                if dest.exists():
                    raise FileExistsError("Take name already used. No overwrite.")
                stage.rename(dest)

            # Keep the verified directory intact while waiting for Windows.
            retry_locked(promote)
        except Exception:
            # Clean only this invocation's temporary directory. A second
            # sharing violation must not hide the original error.
            try:
                shutil.rmtree(stage)
            except OSError:
                logging.warning("Could not remove temporary copy %s", stage, exc_info=True)
            raise
    if verify(dest) != manifest:
        raise FileExistsError("Take name already used. No overwrite.")
    index(dest.parent)
    atomic(folder / ".copied", receipt(roots, manifest))
    return "copied_to_folder"


def retry(roots, *, progress=None):
    """Run on startup or manually. Each failed take remains independent."""
    failures = {}
    base = roots.local / "experiments"
    check_tree(base)
    for path in base.glob("*/*/*/*/manifest.json"):
        folder = path.parent
        try:
            mark = folder / ".copied"
            check_tree(mark)
            if roots.dropbox is None:
                mark = folder / ".indexed"
                check_tree(mark)
            if mark.is_file():
                manifest = read_json(path)
                expected = receipt(roots, manifest) if roots.dropbox else manifest["experiment_id"]
                if mark.read_text(encoding="utf-8") == expected:
                    continue
            publish(roots, folder, progress=progress)
            if progress:
                progress("complete", folder)
        except (OSError, ValueError, KeyError, TypeError) as error:
            failures[str(folder.relative_to(base))] = str(error)
    return failures


class Archive:
    """Single worker serializes index updates. Inspect futures outside the USB loop."""
    def __init__(self, roots, retry_interval=60):
        self.roots = roots
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="take-copy")
        self.status = dict(copy_state=None, copy_folder=None, copy_error=None)
        self.last_folder = None
        self.failures = set()  # changed only by the single archive worker
        self.pending = Event()
        self.stopping = Event()
        self.recovery = self.pool.submit(self._scan)
        self.timer = Thread(target=self._periodic, args=(retry_interval,), daemon=True)
        self.timer.start()

    def _progress(self, state, folder=None):
        self.last_folder = folder
        if not self.roots.dropbox:
            state = None
        self.status = dict(copy_state=state, copy_folder=folder.name if folder else None,
                           copy_error="実験の索引・コピー失敗・自動再試行待ち" if self.failures else None)

    def _update(self, folder=None):
        if self.failures:
            self.pending.set()
            self._progress("failed", next(iter(self.failures)))
        else:
            self.pending.clear()
            self._progress("complete" if folder else None, folder)

    def _scan(self):
        try:
            errors = retry(self.roots, progress=self._progress)
        except Exception:
            logging.exception("Archive scan failed")
            self.failures.add(None)
            self._update()
            raise
        self.failures = {self.roots.local / "experiments" / name for name in errors}
        if errors:
            logging.warning("Unpublished experiments: %s", errors)
        self._update(self.last_folder)
        return errors

    def _periodic(self, interval):
        while not self.stopping.wait(interval):
            if self.pending.is_set():
                try:
                    self.pool.submit(self._scan).result()
                except Exception:
                    pass  # _scan reported the error and left the retry scheduled

    def _copy(self, folder):
        try:
            result = publish(self.roots, folder, progress=self._progress)
        except Exception:
            logging.exception("Experiment publication failed: %s", folder)
            self.failures.add(folder)
            self._update(folder)
            raise
        self.failures.discard(folder)
        self._update(folder)
        return result

    def submit(self, folder):
        return self.pool.submit(self._copy, folder)

    def close(self):
        self.stopping.set()
        self.timer.join()
        self.pool.shutdown(wait=True)


if __name__ == "__main__":
    errors = retry(settings())
    print(json.dumps(errors, ensure_ascii=False, indent=2))
    raise SystemExit(bool(errors))
