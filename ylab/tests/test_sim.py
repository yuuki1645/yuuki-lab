import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import psutil

from ylab import cli, sim


class SimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(sim, "STATE", Path(self.tmp)))

    def test_dry_run(self):
        with (
            patch.object(
                sim, "states", return_value={n: (sim.OFF, "—") for n in sim.ROLES}
            ),
            patch.object(sim, "launch") as spawn,
        ):
            self.assertEqual(cli.main(["sim", "start", "--dry-run"]), 0)
            spawn.assert_not_called()
            self.assertEqual(list(sim.STATE.iterdir()), [])

    def test_stale_pid(self):
        info = {"pid": os.getpid(), "born": 0, "root": str(sim.ROOT)}
        (sim.STATE / "bridge.json").write_text(json.dumps(info), encoding="utf8")
        self.assertIsNone(sim.owned("bridge"))

    def test_conflict(self):
        with (
            patch.object(sim, "http", return_value=b"<title>other app</title>"),
            patch.object(sim, "launch") as spawn,
        ):
            with self.assertRaises(RuntimeError):
                sim.start("hub", print)
            spawn.assert_not_called()

    def test_self_check_failure(self):
        with (
            patch.object(
                sim.sp, "run", side_effect=subprocess.CalledProcessError(1, "test")
            ),
            patch.object(psutil, "Popen") as spawn,
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                sim.launch("isaac", print)
            spawn.assert_not_called()

    def test_order(self):
        order = []
        with (
            patch.object(sim, "start", side_effect=lambda n, *a, **kw: order.append(n)),
            patch.object(sim, "stop", side_effect=lambda n: order.append("-" + n)),
            patch.object(cli, "table", return_value="ok"),
        ):
            self.assertEqual(cli.main(["sim", "restart", "--no-browser"]), 0)
        self.assertEqual(order, ["-isaac", "-bridge", "-hub", "hub", "bridge", "isaac"])

    @unittest.skipUnless(
        os.getenv("YLAB_INTEGRATION") == "1", "requires free local test ports"
    )
    def test_real_bridge(self):
        if any(state != sim.OFF for state, _ in sim.states().values()):
            self.skipTest("existing session")
        hub = sim.STATE / "index.html"
        hub.write_text("<title>Robotics Hub</title>", encoding="utf8")
        fake = sim.STATE / "fake.py"
        fake.write_text(
            f"MODEL_ID = {sim.MODEL_ID!r}\n"
            """
import sys,socket,time,json
if '--self-check' not in sys.argv:
    with socket.create_connection(('127.0.0.1',8796)) as conn:
        conn.sendall((json.dumps(dict(op='joints',model=MODEL_ID,rad=[0]*10))+'\\n').encode())
        time.sleep(45)
""",
            encoding="utf8",
        )
        original = sim.command

        def cmd(name):
            if name == "hub":
                return sim.STATE, [
                    sys.executable,
                    "-m",
                    "http.server",
                    "5173",
                    "--bind",
                    "127.0.0.1",
                ]
            if name == "isaac":
                return sim.STATE, [sys.executable, str(fake)]
            return original(name)

        with patch.object(sim, "command", side_effect=cmd):
            cwd, args = original("bridge")
            external = subprocess.Popen(
                args, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT
            )
            try:
                for _ in range(60):
                    if sim.states()["bridge"][0] == sim.READY:
                        break
                    time.sleep(0.1)
                self.assertEqual(sim.states()["bridge"], (sim.READY, "外部"))
                for _ in range(2):
                    self.assertEqual(cli.main(["sim", "start", "--no-browser"]), 0)
                    proc = sim.owned("isaac")
                    self.assertIsNotNone(proc)
                    if _ == 0:
                        first = proc
                    self.assertEqual(first, proc)
                    self.assertEqual(sim.states()["isaac"], (sim.LINKED, "ylab"))
                self.assertEqual(cli.main(["sim", "stop"]), 0)
                self.assertIsNone(sim.owned("hub"))
                self.assertIsNone(sim.owned("isaac"))
                self.assertIsNone(external.poll())
            finally:
                for name in ("isaac", "hub"):
                    sim.stop(name)
                external.terminate()
                external.wait(timeout=5)
