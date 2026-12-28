import argparse
import subprocess as sp
import webbrowser
from collections import deque

import psutil
from filelock import FileLock
from rich.console import Console
from rich.live import Live
from rich.table import Table

from . import sim

console = Console()


def table(title="Ver_002"):
    t = Table(
        "構成・役割",
        "状態",
        "管理",
        title=title,
        caption="Hub ↔ Bridge ↔ Isaac Sim  |  外部 = 手動など、停止対象外",
    )
    for name, (state, owner) in sim.states().items():
        t.add_row(sim.ROLES[name], state, owner)
    return t


def plan(names):
    current = sim.states()
    for name in names:
        cwd, args = sim.command(name)
        print(
            name,
            *current[name],
            "→",
            "起動"
            if current[name][0] == sim.OFF
            else "競合"
            if current[name][0] == sim.BUSY
            else "再利用",
        )
        print("  cwd =", cwd)
        if name == "isaac":
            print(" ", sp.list2cmdline([*args, "--self-check"]))
        print(" ", sp.list2cmdline(args))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ylab")
    groups = parser.add_subparsers(dest="group")
    groups.add_parser("status")
    groups.add_parser("doctor")
    actions = groups.add_parser("sim").add_subparsers(dest="action")
    actions.add_parser("status")
    for action in ("start", "stop", "restart", "logs"):
        sub = actions.add_parser(action)
        sub.add_argument(
            "name", choices=list(sim.ROLES), nargs=None if action == "logs" else "?"
        )
        if action == "start":
            sub.add_argument("--dry-run", action="store_true")
        if action != "stop" and action != "logs":
            sub.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    if args.group == "doctor":
        return sim.doctor()
    action = getattr(args, "action", None)
    name = getattr(args, "name", None)
    names = [name] if name else list(sim.ROLES)
    try:
        if action in (None, "status"):
            console.print(table())
            print(
                "ylab doctor / ylab status / ylab sim start [--dry-run] | stop | restart | logs  (hub / bridge / isaac)"
            )
            return 0
        if action == "logs":
            path = sim.log(name)
            print(path)
            with path.open(encoding="utf8", errors="replace") as f:
                print("".join(deque(f, 80)), end="")
            return 0
        if getattr(args, "dry_run", False):
            plan(names)
            return 0
        sim.STATE.mkdir(parents=True, exist_ok=True)
        with (
            FileLock(sim.STATE / "control.lock", timeout=0),
            Live(console=console, auto_refresh=False) as live,
        ):

            def update(title):
                live.update(table(title), refresh=True)

            if action in ("stop", "restart"):
                for name in reversed(names):
                    update(f"{name} 停止確認")
                    sim.stop(name)
            if action != "stop":
                for name in names:
                    update(f"{name} 確認中")
                    sim.start(name, update, standalone=bool(args.name))
            update("Ver_002")
        if action != "stop" and args.name is None:
            print(sim.URL)
            if not args.no_browser:
                webbrowser.open(sim.URL)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        psutil.Error,
        sp.SubprocessError,
    ) as exc:
        console.print(f"失敗 {name or ''} {exc}", style="red", markup=False)
        if name and action in ("start", "restart"):
            print("詳細: ylab sim logs", name)
        return 1
