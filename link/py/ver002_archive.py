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
from tempfile import TemporaryDirectory

from private_storage import Roots, check_tree, settings
from ver002_take import DOCS, FILES, FORMAT, atomic, digest

TAKE = re.compile(r"[0-9]{3,}_[0-9]{6}")
GUIDES = {"PROJECT.md": "PROJECT.md", "DATA_SCHEMA.md": FORMAT + ".md"}


def read_json(path):
    check_tree(path)
    return json.loads(path.read_text(encoding="utf-8"))


def verify(folder):
    manifest = read_json(folder / "manifest.json")
    if manifest["format_id"] != FORMAT or set(manifest["files"]) != set(FILES):
        raise ValueError("Unexpected file list")
    for name in FILES:
        path = folder / name
        check_tree(path)
        if not path.is_file() or digest(path) != manifest["files"][name]:
            raise ValueError(f"Verification failed: {name}")
    meta = read_json(folder / "meta.json")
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


def publish(roots: Roots, folder: Path):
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
        # Stage on the same volume. Hidden work directories are never indexed.
        with TemporaryDirectory(prefix=".copy-", dir=dest.parent) as work:
            stage = Path(work) / "take"
            stage.mkdir()
            for name in (*FILES, "manifest.json"):
                shutil.copyfile(folder / name, stage / name)
            if verify(stage) != manifest:
                raise ValueError("Source changed while copying")
            stage.rename(dest)
    if verify(dest) != manifest:
        raise FileExistsError("Take name already used. No overwrite.")
    index(dest.parent)
    atomic(folder / ".copied", receipt(roots, manifest))
    return "copied_to_folder"


def retry(roots):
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
            publish(roots, folder)
        except (OSError, ValueError, KeyError, TypeError) as error:
            failures[str(folder.relative_to(base))] = str(error)
    return failures


class Archive:
    """Single worker serializes index updates. Inspect futures outside the USB loop."""
    def __init__(self, roots):
        self.roots = roots
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="take-copy")
        self.recovery = self.pool.submit(retry, roots)

    def submit(self, folder):
        return self.pool.submit(publish, self.roots, folder)

    def close(self):
        self.pool.shutdown(wait=True)


if __name__ == "__main__":
    errors = retry(settings())
    print(json.dumps(errors, ensure_ascii=False, indent=2))
    raise SystemExit(bool(errors))
