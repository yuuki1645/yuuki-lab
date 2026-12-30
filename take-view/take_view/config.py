"""Private local data or Dropbox desktop folder. No legacy archive lookup."""
from __future__ import annotations

import os
from pathlib import Path


def storage_configured() -> bool:
    """True when this PC has a private archive path. Viewers do not."""
    return (Path.home() / ".yuuki-lab" / "storage.yaml").is_file()


def _archive_from_storage(ssd=False) -> Path | None:
    import sys
    shared = str(Path(__file__).resolve().parents[2] / "link" / "py")
    if shared not in sys.path:
        sys.path.insert(0, shared)
    from private_storage import settings, check_tree
    if not storage_configured():
        return None
    try:
        roots = settings()
        root = roots.local if ssd else roots.dropbox or roots.local
        check_tree(root)
        return root
    except (OSError, ValueError):
        return None


def lab_experiments_root() -> Path:
    """Folder of year/month/day/take. May not exist yet."""
    raw = (os.getenv("LAB_EXPERIMENTS_ROOT") or "").strip()
    if raw:
        return Path(raw).expanduser()
    archive = _archive_from_storage()
    if archive is not None:
        return archive
    # Not a real folder. The day list then reports available=false.
    return Path.home() / ".yuuki-lab" / "archive-unset"
