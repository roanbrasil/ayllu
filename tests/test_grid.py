import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import grid, grid_run
from ayllu_core.evaluation.record import digest


class Grid(unittest.TestCase):
    def test_domain(self):
        tasks = grid.cases()
        self.assertEqual(len(tasks), 100)
        self.assertEqual(len({r["truth"] for r in tasks.values()}), 100)
        self.assertEqual(sum(t["correct"] for t in tasks.values()), 50)
        for key, task in tasks.items():
            i, j = map(int, key[1:])
            transform = grid.TRANSFORMS[i][1]
            _, oracle, mutant = grid.PREDICATES[j]
            fn = oracle if task["correct"] else mutant
            hidden = set(range(128)) - set(task["visible"])
            self.assertEqual(len(hidden), 126)
            self.assertTrue(
                all(fn(transform(x)) == oracle(transform(x)) for x in task["visible"])
            )
            self.assertEqual(
                all(fn(transform(x)) == oracle(transform(x)) for x in hidden),
                task["correct"],
            )

    def test_policy(self):
        def group(votes):
            return {"case": [{"vote": v, "input": 3, "output": 2} for v in votes]}

        tasks = {"case": {"correct": False}}
        for threshold, fp, saved in [(3, 0, 10), (2, 1, 0)]:
            m = grid_run.policy(tasks, group([False, True, True]), threshold)
            self.assertEqual(m["projected_early_stop_savings"], saved)
            self.assertEqual(m["false_accepts"], fp)
            self.assertIsNone(m["tokens_per_correct_acceptance"])
        m = grid_run.policy(tasks, group([True, True, None]), 2)
        self.assertEqual(m["incomplete"], 1)
        self.assertEqual(m["correct"], 0)

    def test_schedule_and_corruption(self):
        tasks = grid.cases()
        entries = list(grid_run.schedule(tasks))
        self.assertEqual(len({(s, k) for s, _, k in entries}), 600)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "manifest.json").write_text(
                json.dumps(
                    {
                        "cases": digest(tasks),
                        "models": [digest(m) for m in grid_run.MODELS],
                    }
                )
            )
            file = path / "calls.jsonl"
            lines = [
                json.dumps(
                    {
                        "seat": s,
                        "model": m,
                        "task": k,
                        "vote": tasks[k]["correct"],
                        "input": 10,
                        "output": 5,
                        "ms": 1,
                        "load_ms": 0,
                    }
                )
                for s, m, k in entries
            ]
            file.write_text("\n".join(lines))
            grid_run.seal(path, json.loads((path / "manifest.json").read_text()))
            with patch.dict("os.environ", AYLLU_RATES_JSON="{}"):
                report = grid_run.compare(path)
            self.assertEqual(
                report["copies"]["unanimity"]["tokens_per_correct_acceptance"], 90
            )
            self.assertIsNone(report["mixed"]["estimated_usd"])
            self.assertEqual(report["mixed_tokens_saved_vs_copies"], 0)
            file.write_text("\n".join(lines).replace('"input": 10', '"input": 11', 1))
            with self.assertRaises(ValueError):
                grid_run.load(path, tasks)
            for invalid in (lines[:-1], lines + [lines[0]], lines[::-1]):
                file.write_text("\n".join(invalid))
                with self.assertRaises(ValueError):
                    grid_run.load(path, tasks)
