"""Windows launcher setup. Only the standard library is needed to start."""
import os
import stat
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PROBE = """
import sys
if sys.version_info < (3, 10):
    sys.exit("Python " + sys.version.split()[0] + " < 3.10")
import ssl, venv
print(sys.executable, ssl.OPENSSL_VERSION)
"""


def dependencies_ready():
    """Check the simple module>=release entries used by requirements.txt."""
    import importlib
    import importlib.metadata
    import re

    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        entry = line.partition("#")[0].strip()
        if not entry:
            continue
        module, sep, minimum = entry.partition(">=")
        if not sep:
            raise ValueError("Unsupported requirement: " + entry)
        version = importlib.metadata.version(module)
        if not re.fullmatch(r"\d+(\.\d+)*", version) or (
            tuple(map(int, version.split("."))) < tuple(map(int, minimum.split(".")))
        ):
            raise ValueError(entry + " (installed: " + version + ")")
        importlib.import_module(module)


def probe(command, *, existing=False):
    try:
        code = PROBE + ("\nimport pip" if existing else "")
        result = subprocess.run([*command, "-I", "-c", code], capture_output=True,
                                timeout=20, text=True, errors="replace")
    except FileNotFoundError:
        return False
    if result.returncode:
        print("Python・SSL の確認に失敗:", *command, result.stderr.strip(), flush=True)
        return False
    print("使用可能:", result.stdout.strip(), flush=True)
    return True


def candidates():
    yield ["python"]
    yield ["py", "-3"]
    if os.name == "nt":
        miniconda = Path.home() / "miniconda3" / "python.exe"
        if miniconda.is_file():
            yield [str(miniconda)]


def ensure_environment():
    if PYTHON.is_file() and probe([PYTHON], existing=True):
        return
    if os.path.lexists(ENV):
        # Even on Python <3.12, never move a Windows junction or an unrelated folder.
        attrs = getattr(ENV.lstat(), "st_file_attributes", 0)
        if ENV.is_symlink() or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT or not (ENV / "pyvenv.cfg").is_file():
            raise RuntimeError(".venv が通常の仮想環境か確認できません。内容を確認して手動で退避してください。")
    backup = None
    try:
        for command in candidates():
            if not probe(command):
                continue
            if ENV.exists():
                backup = ENV.rename(ROOT / (".venv-backup-" + uuid4().hex[:12]))
                print("仮想環境を退避しました:", backup, flush=True)
            print("分析用の仮想環境を作成します:", *command, flush=True)
            created = False
            try:
                result = subprocess.run([*command, "-I", "-m", "venv", ENV])
                created = result.returncode == 0 and PYTHON.is_file() and probe([PYTHON], existing=True)
                if created:
                    return
            finally:
                if not created and ENV.exists():
                    ENV.rename(ROOT / (".venv-failed-" + uuid4().hex[:12]))
    finally:
        if backup is not None and not ENV.exists():
            backup.rename(ENV)
            print("作成できなかったため、元の仮想環境を戻しました。")
    raise RuntimeError("Python 3.10 以上で SSL と venv が必要です。Miniconda を有効にするか、"
                       "Python をインストールしてから再実行してください。")


def ensure_dependencies():
    check = [PYTHON, "-I", Path(__file__).resolve(), "--check"]
    if subprocess.run(check).returncode == 0:
        return
    print("分析用パッケージを準備します。", flush=True)
    install = [PYTHON, "-I", "-m", "pip", "install", "-r", ROOT / "requirements.txt"]
    if subprocess.run(install).returncode or subprocess.run(check).returncode:
        raise RuntimeError("パッケージの準備に失敗しました。上のエラーとネット接続を確認し、再実行してください。")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        try:
            dependencies_ready()
        except Exception as exc:
            sys.exit("依存パッケージの確認: " + str(exc))
    else:
        try:
            ensure_environment()
            ensure_dependencies()
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            sys.exit("起動準備エラー: " + str(exc) + "\n実行中の take-view があれば終了してから再試行してください。")
