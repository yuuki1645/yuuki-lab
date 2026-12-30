"""Storage policy shared by experiment tools. Never follow legacy network settings."""
from dataclasses import dataclass
import os
from pathlib import Path
import stat

PRIVATE = "Private_YuukiLab_Data"
PUBLIC = "Public_YuukiLab_Data"


def check_local(path: Path) -> None:
    # Check lexical components before filesystem access (including on Windows).
    if (not path.is_absolute() or str(path).startswith(("//", "\\\\"))
            or ".." in path.parts
            or any(p.rstrip(" .").casefold() == PUBLIC.casefold() for p in path.parts)):
        raise ValueError("Expected an absolute, non-public local path")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) not in (2, 3):
            raise ValueError("Expected a local drive")


def check_tree(path: Path) -> None:
    check_local(path)
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == 0xA0000003:  # Windows junction
            raise ValueError("Storage path contains a link or junction")


@dataclass(frozen=True)
class Roots:
    local: Path
    dropbox: Path | None

    def __post_init__(self):
        check_tree(self.local)
        if self.dropbox is None:
            return
        check_local(self.dropbox)
        if self.dropbox.name != PRIVATE:
            raise ValueError(f"Dropbox target must end in {PRIVATE}")
        if self.local.is_relative_to(self.dropbox.parent) or self.dropbox.is_relative_to(self.local):
            raise ValueError("Keep the local working directory outside Dropbox")


def settings(file: Path | None = None) -> Roots:
    """Flat UTF-8 key: value subset. No implicit archive until explicitly configured."""
    file = file or Path.home() / ".yuuki-lab" / "storage.yaml"
    values = {}
    if file.is_file():
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition(":")
            key = key.strip()
            if not sep or key in values or key not in ("local_root", "dropbox_root"):
                raise ValueError("Update storage.yaml from link/storage.example.yaml")
            values[key] = value.strip().strip("'\"")
    if "local_root" in values and not values["local_root"]:
        raise ValueError("local_root cannot be empty")
    local = Path(values.get("local_root", "~/YuukiLab_Data")).expanduser()
    archive = values.get("dropbox_root")
    return Roots(local, Path(archive).expanduser() if archive else None)
