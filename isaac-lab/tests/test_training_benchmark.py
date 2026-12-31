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

        scale = scope[fn.name]
        scale(cfg, 4096)
        self.assertEqual(cfg.algorithm.num_mini_batches, 48)
        for count in [48, 24, 12, 8, 4]:
            scale(cfg, 4096, count)
            self.assertEqual(cfg.algorithm.num_mini_batches, count)
        for bad in (0, -1, 7):
            with self.assertRaises(ValueError):
                scale(cfg, 4096, bad)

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
            for tag in metrics.PPO_TAGS:
                writer.add_scalar(tag, 0.01, it)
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
        self.assertEqual(original.call_count, 2 + len(metrics.PPO_TAGS))
        original.side_effect = RuntimeError("network")
        with self.assertRaises(RuntimeError):
            logger.log(it=1, collect_time=2, learn_time=1)
        first, second = report.rows(self.root / "iterations.jsonl")
        self.assertEqual(first["fps"], 512)
        self.assertEqual(first["tilted"], 0.6)
        self.assertEqual(second["cumulative_steps"], 3072)
        for key in metrics.PPO_TAGS.values():
            self.assertEqual(first[key], 0.01)
            self.assertNotIn(key, second)
        self.assertEqual(first["seconds_per_update"], 1 / 40)
        self.assertEqual(first["ppo_samples_per_s"], 1536 * 5)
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

    def test_sweep_cli(self):
        args = ["--num_envs", "4096", "--mini_batches", "48", "24", "12", "8", "4", "--dry-run"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(bench.main(args), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 5)
        for mb, line in zip((48, 24, 12, 8, 4), lines):
            self.assertIn(f"--num_mini_batches {mb}", line)
            self.assertIn(f"bench_v14_4096env_mb{mb:03d}_50iter", line)
            self.assertIn("--num_envs 4096 --max_iterations 50 --seed 42", line)
        for invalid in [
            ["--mini_batches", "4"],
            *[args[:3] + values for values in (["4", "4"], ["-1"], ["0"], ["7"], ["0.5"])],
        ]:
            with (
                self.subTest(invalid=invalid),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                bench.main([*invalid, "--dry-run"])

    def test_equal_time_excludes_future_rewards(self):
        a, b = {}, {}
        report.compare_rewards(
            [
                (a, [{"elapsed_s": i * 10, "mean_reward": i} for i in range(1, 8)]),
                (b, [{"elapsed_s": 30, "mean_reward": 2}, {"elapsed_s": 61, "mean_reward": 4}]),
            ]
        )
        self.assertEqual(a["common_elapsed_s"], 61)
        self.assertEqual(a["reward_at_common"], 4)
        self.assertEqual(b["reward_at_common"], 3)
        self.assertEqual(b["reward_at_60s"], 2)
        self.assertIsNone(report.reward_mean([{}, {"mean_reward": 2}]))

    def test_sweep_end_to_end(self):
        fake = self.root / "train.py"
        fake.write_text(
            """
import json, os, sys
from pathlib import Path
def arg(name):
    return sys.argv[sys.argv.index(name)+1]
folder = Path(arg('--benchmark_dir'))
mb = int(arg('--num_mini_batches'))
assert 'minibatch' in os.environ['WANDB_TAGS']
assert os.environ['WANDB_RUN_GROUP'].startswith('benchmark_v14_minibatch_')
assert arg('--run_name') == f'bench_v14_4096env_mb{mb:03d}_50iter'
cfg = dict(envs=4096,seed=42,iterations=50,steps_per_env=24,epochs=5,mini_batches=mb)
if mb == 4 and not (folder.parent/'retry').exists():
    cfg['mini_batches'] = 8
(folder/'config.json').write_text(json.dumps(cfg))
learn = mb/24
sec = 1+learn
with (folder/'iterations.jsonl').open('w') as f:
    for i in range(50):
        print(json.dumps(dict(iteration=i, steps=98304, collection_s=1, learning_s=learn,
              iteration_s=sec, wall_s=sec, start=i*sec, end=(i+1)*sec, elapsed_s=(i+1)*sec,
              mean_reward=i, learning_rate=0.001)), file=f)
""",
            encoding="utf-8",
        )
        root = self.root / "out"
        monitor = Mock()
        monitor.identity.return_value = ["GPU"]
        monitor.sample.return_value = {"time": 10, "vram_mb": 1000}
        args = ["--num_envs", "4096", "--mini_batches", "48", "24", "12", "8", "4"]
        with patch.object(bench, "TRAIN", fake), patch.object(bench, "Monitor", return_value=monitor):
            self.assertEqual(bench.main([*args, "--output", str(root)]), 1)
            self.assertEqual(report.summarize(root)[-1]["status"], "failed")
            (root / "retry").touch()
            self.assertEqual(bench.main([*args, "--resume", str(root)]), 0)
            self.assertEqual(len(list(root.glob("*_previous_*"))), 1)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                bench.main(["--num_envs", "4096", "--resume", str(root)])
        summary = report.read(root / "summary.json")
        self.assertEqual(len(summary["statistics"]), 5)
        table = summary["results"]
        self.assertEqual([r["mini_batch_size"] for r in table], [2048, 4096, 8192, 12288, 24576])
        self.assertEqual([r["total_updates"] for r in table], [12000, 6000, 3000, 2000, 1000])
        self.assertEqual([r["ppo_speedup"] for r in table], [1, 2, 4, 6, 12])
        self.assertEqual(table[1]["speedup"], 1.5)
        self.assertEqual(table[0]["final_reward"], 49)
        self.assertEqual(table[0]["last10_reward"], 44.5)
        self.assertEqual(table[0]["measured"], 40)
        self.assertEqual(table[0]["reward_at_30s"], 7)
        self.assertEqual(table[0]["ppo_samples_per_s"], 245760)
        self.assertIn("4096env_mb004", (root / "report.md").read_text(encoding="utf-8"))
        self.assertIn("ppo_speedup", (root / "summary.csv").read_text(encoding="utf-8-sig"))
        (root / "4096env_mb048" / "status.json").unlink()
        self.assertNotIn("speedup", report.summarize(root)[1])
