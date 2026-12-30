"""Exercise launcher recovery without touching the developer's Python."""
import subprocess
from unittest.mock import Mock

import pytest

import bootstrap as boot


@pytest.fixture
def env(tmp_path, monkeypatch):
    env = tmp_path / ".venv"
    env.mkdir()
    (env / "pyvenv.cfg").write_text("version = 3.8.3")
    exe = env / "python.exe"
    exe.touch()
    monkeypatch.setattr(boot, "ROOT", tmp_path)
    monkeypatch.setattr(boot, "ENV", env)
    monkeypatch.setattr(boot, "PYTHON", exe)
    monkeypatch.setattr(boot, "candidates", lambda: [["python"], ["py", "-3"]])
    return env


def result(status=0):
    return subprocess.CompletedProcess([], status, "", "DLL load failed: _ssl" if status else "")


def test_reuse_without_install(env, monkeypatch):
    run = Mock(side_effect=[result(), result()])
    monkeypatch.setattr(subprocess, "run", run)
    boot.ensure_environment()
    boot.ensure_dependencies()
    assert "--check" in run.call_args.args[0]
    assert not list(env.parent.glob(".venv-*"))


def test_rebuild_and_keep_old(env, monkeypatch):
    old = env.parent / ".venv_old"
    old.mkdir()

    def create(cmd):
        assert cmd[0] == "python"
        assert not env.exists()
        env.mkdir()
        boot.PYTHON.touch()
        return result()

    monkeypatch.setattr(boot, "probe", Mock(side_effect=[False, True, True]))
    monkeypatch.setattr(subprocess, "run", create)
    boot.ensure_environment()
    assert old.is_dir()
    assert next(env.parent.glob(".venv-backup-*/pyvenv.cfg")).read_text() == "version = 3.8.3"


def test_broken_ssl_fallback_and_restore(env, monkeypatch):
    run = Mock(side_effect=[result(1), result(1), result(), result(1)])
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="SSL"):
        boot.ensure_environment()
    assert run.call_args.args[0][:2] == ["py", "-3"]
    assert (env / "pyvenv.cfg").read_text() == "version = 3.8.3"


def test_unrelated_directory_untouched(env, monkeypatch):
    (env / "pyvenv.cfg").unlink()
    boot.PYTHON.unlink()
    with pytest.raises(RuntimeError, match="手動"):
        boot.ensure_environment()
    assert env.is_dir()


def test_install_only_when_needed_and_recheck(env, monkeypatch):
    run = Mock(side_effect=[result(1), result(), result()])
    monkeypatch.setattr(subprocess, "run", run)
    boot.ensure_dependencies()
    checks = [call.args[0] for call in run.call_args_list]
    assert checks[0] == checks[2]
    assert "install" in checks[1] and checks[1][0] == boot.PYTHON


def test_check_installed_versions(env):
    req = env.parent / "requirements.txt"
    req.write_text("pytest>=8")
    boot.dependencies_ready()
    req.write_text("pytest>=100")
    with pytest.raises(ValueError, match="installed"):
        boot.dependencies_ready()


@pytest.fixture
def web(tmp_path, monkeypatch):
    root = tmp_path / "web"
    (root / "src").mkdir(parents=True)
    for name in ("package.json", "package-lock.json", "index.html", "tsconfig.json",
                 "vite.config.ts", "src/app.ts"):
        (root / name).write_bytes(b"initial\r\n")
    monkeypatch.setattr(boot, "ROOT", tmp_path)
    monkeypatch.setattr(boot.shutil, "which", lambda _: "npm")
    return root


def test_web_rebuild_does_not_reinstall_or_write_lock(web, monkeypatch):
    calls = []

    def run(cmd, cwd):
        assert cwd == web
        calls.append(cmd[1:])
        if cmd[1] == "ci":
            tools = web / "node_modules" / ".bin"
            tools.mkdir(parents=True, exist_ok=True)
            for tool in ("tsc", "vite"):
                (tools / (tool + (".cmd" if boot.os.name == "nt" else ""))).touch()
        else:
            (web / "dist").mkdir(exist_ok=True)
            (web / "dist/index.html").touch()
        return result()

    monkeypatch.setattr(subprocess, "run", run)
    ci, build = ["ci", "--include=dev"], ["run", "build"]
    boot.ensure_web()
    boot.ensure_web()
    assert calls == [ci, build]
    source = web / "src/app.ts"
    source.write_text("changed")
    boot.ensure_web()
    source.unlink()
    boot.ensure_web()
    assert calls == [ci, build, build, build]
    lock = web / "package-lock.json"
    assert lock.read_bytes() == b"initial\r\n"
    lock.write_bytes(b"updated\n")
    calls.clear()
    boot.ensure_web()
    assert calls == [ci, build]
    assert lock.read_bytes() == b"updated\n"


def test_ci_failure_never_falls_back_to_install(web, monkeypatch):
    run = Mock(return_value=result(1))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="npm ci"):
        boot.ensure_web()
    run.assert_called_once_with(["npm", "ci", "--include=dev"], cwd=web)
    assert not (web / "node_modules/.take-view-deps").exists()
    assert not (web / "dist/.take-view-build").exists()
