"""CPU-only checks including real subprocesses standing in for Isaac Lab."""

import ast
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import benchmark_training as bench
import summarize_benchmark as report
import training_metrics as metrics

sys.path.pop(0)


class BenchmarkTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_commands_and_actual_minibatches(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(bench.main(["--dry-run"]), 0)
        lines = buffer.getvalue().splitlines()
        self.assertEqual(len(lines), 4)
        tree = ast.parse(bench.TRAIN.read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if getattr(n, "name", "") == "_scale_ppo_minibatches")
        scope = {"RslRlBaseRunnerCfg": object}
        exec(compile(ast.Module([fn], []), "train.py", "exec"), scope)  # noqa: S102 - only the local pure function, without Isaac Sim startup
        for line, n in zip(lines, [64, 128, 256, 512]):
            self.assertIn(f"--num_envs {n} --max_iterations 50 --seed 42", line)
            self.assertIn("--logger wandb --video_every_iterations 0", line)
            self.assertNotIn("--resume", line)
            cfg = NS(num_steps_per_env=24, algorithm=NS())
            scope[fn.name](cfg, n)
            self.assertEqual(cfg.algorithm.num_mini_batches, 8)

    def test_wandb_isolation(self):
        with patch.dict(os.environ, {"WANDB_RUN_ID": "previous", "WANDB_RESUME": "must"}):
            env = bench.environment({"group": "unique"})
            self.assertNotIn("WANDB_RUN_ID", env)
            self.assertNotIn("WANDB_RESUME", env)
            self.assertEqual(env["WANDB_RUN_GROUP"], "unique")
            self.assertEqual(env["WANDB_JOB_TYPE"], "benchmark")
            self.assertEqual(os.environ["WANDB_RUN_ID"], "previous")

    def test_tap_preserves_logging_and_records_partial_failure(self):
        writer = NS(add_scalar=Mock())
        original = writer.add_scalar

        def log(it, collect_time, learn_time):
            writer.add_scalar("Train/mean_reward", 1.2, it)
            writer.add_scalar("Episode_Termination/tilted", 0.6, it)
            return 12

        logger = NS(init_logging_writer=lambda: None, writer=writer, log=log)
        cfg = NS(
            num_steps_per_env=24,
            seed=42,
            max_iterations=2,
            device="cuda:0",
            algorithm=NS(num_mini_batches=8, num_learning_epochs=5),
            logger="wandb",
        )
        metrics.attach_metrics(logger, self.root, cfg, 64, "log")
        logger.init_logging_writer()
        self.assertEqual(logger.log(0, 2, 1), 12)
        self.assertIs(writer.add_scalar, original)
        self.assertEqual(original.call_count, 2)
        original.side_effect = RuntimeError("network")
        with self.assertRaises(RuntimeError):
            logger.log(it=1, collect_time=2, learn_time=1)
        first, second = report.rows(self.root / "iterations.jsonl")
        self.assertEqual(first["fps"], 512)
        self.assertEqual(first["tilted"], 0.6)
        self.assertEqual(second["cumulative_steps"], 3072)
        self.assertIs(writer.add_scalar, original)

    def test_stats_and_missing_sensors(self):
        values = report.stats([{"x": i, "power": None} for i in range(1, 21)])
        self.assertEqual(values["x"]["p95"], 19)
        self.assertEqual(values["x"]["median"], 10.5)
        self.assertNotIn("power", values)
        monitor = metrics.Monitor.__new__(metrics.Monitor)
        monitor.handle = monitor.ps = monitor.nv = None
        monitor.smi = Mock(return_value=["45", "4000", "[N/A]", "65", "1800"])
        self.assertIsNone(monitor.sample()["power_w"])
        self.assertTrue(bench.released(monitor, 3999))
        with patch.object(bench.time, "sleep"):
            self.assertFalse(bench.released(monitor, 1000))

    def test_failure_resume_and_warmup(self):
        fake = self.root / "fake_train.py"
        fake.write_text(
            """
import sys, json
from pathlib import Path
args = sys.argv
folder = Path(args[args.index('--benchmark_dir')+1])
n = int(args[args.index('--num_envs')+1])
if n == 128 and not (folder.parent / 'retry').exists():
    sys.exit(3)
(folder/'config.json').write_text(json.dumps(dict(envs=n, seed=42, iterations=3, steps_per_env=24)))
with (folder/'iterations.jsonl').open('w') as f:
    for i, sec in enumerate([30,1,3]):
        print(json.dumps(dict(iteration=i, steps=n*24, collection_s=sec/2, learning_s=sec/2,
            iteration_s=sec, wall_s=sec, start=10+2*i, end=12+2*i, elapsed_s=34)), file=f)
""",
            encoding="utf-8",
        )
        out = self.root / "results"
        monitor = Mock()
        monitor.identity.return_value = ["GPU"]
        monitor.sample.return_value = {"time": 10, "vram_mb": 1000}
        options = ["--iterations", "3", "--warmup_iterations", "1"]
        with patch.object(bench, "TRAIN", fake), patch.object(bench, "Monitor", return_value=monitor):
            self.assertEqual(bench.main(options + ["--output", str(out)]), 1)
            result = report.summarize(out)
            self.assertEqual([r["status"] for r in result], ["complete", "failed", "complete", "complete"])
            self.assertEqual(result[0]["wall_fps"], 768)
            self.assertEqual(result[0]["hardware_samples"], 0)
            self.assertEqual(result[3]["speedup"], 8)
            self.assertEqual(result[3]["efficiency_pct"], 100)
            (out / "retry").touch()
            self.assertEqual(bench.main(options + ["--resume", str(out)]), 0)
            self.assertEqual(len(list(out.glob("*_previous_*"))), 1)
            self.assertTrue((out / "summary.csv").exists())
            self.assertTrue((out / "report.md").exists())
            self.assertEqual(report.read(out / "summary.json")["results"][1]["status"], "complete")
            with self.assertRaises(SystemExit):
                bench.main(options + ["--resume", str(out), "--seed", "43"])
