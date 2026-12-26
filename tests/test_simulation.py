import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ayllu_core.coordination.goals import digest
from ayllu_core.evaluation.simulation import cli, runner


class Simulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {
            row["scenario"]: row for row in runner.run(seed=17)["body"]["results"]
        }

    def events(self, name):
        return self.results[name]["events"]

    def test_matrix(self):
        self.assertEqual(set(self.results), set(runner.SCENARIOS))
        for key, row in self.results.items():
            with self.subTest(key):
                self.assertEqual(row["decision"], runner.SCENARIOS[key])
                self.assertEqual(row["votes"], 3 if row["decision"] == "ready" else 0)
                self.assertEqual(
                    [e["step"] for e in row["events"]],
                    list(range(1, len(row["events"]) + 1)),
                )

    def test_failover(self):
        for name, delay in (("outage", 120), ("quota", 3600)):
            events = self.events(name)
            self.assertNotEqual(events[0]["actor"], events[2]["actor"])
            self.assertNotEqual(events[3]["actor"], events[4]["actor"])
            self.assertEqual(events[5]["elapsed"], delay)

    def test_timeout(self):
        events = self.events("stall")
        self.assertEqual(events[1]["action"], "heartbeat")
        self.assertNotEqual(events[1]["actor"], events[2]["actor"])
        self.assertEqual(events[2]["actor"], events[3]["actor"])

    def test_hold_reasons(self):
        self.assertEqual(self.events("exhausted")[-1]["tokens"], 1000)
        self.assertEqual(self.events("conflict")[-1]["reason"], "overlap")
        self.assertEqual(
            self.events("restart")[-1]["action"], "operator inspection required"
        )
        self.assertEqual(self.events("stale")[-1]["action"], "stale evidence rejected")
        self.assertEqual(self.events("dissent")[-1]["actor"], "operator")

    def test_corrected_candidate(self):
        self.assertEqual(self.events("regression")[1]["reason"], "isolated_failure")
        self.assertEqual(self.events("regression")[3]["action"], "candidate")

    def test_vote_reset(self):
        self.assertIn("local", self.results["rotation"]["jury"])
        self.assertEqual(
            sum(e["action"] == "approve" for e in self.events("rotation")), 4
        )

    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            html = Path(tmp) / "index.html"
            path = Path(tmp) / "matrix.json"
            cli.main(
                [
                    "--scenario",
                    "quota",
                    "--runs",
                    "4",
                    "--json",
                    str(path),
                    "--html",
                    str(html),
                ]
            )
            self.assertEqual(html.read_text().count("<details>"), 4)
            self.assertEqual(json.loads(path.read_text()), runner.replay(path))
            data = json.loads(path.read_text())
            data["body"]["results"][0]["votes"] = 0
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "digest"):
                runner.replay(path)
            data["digest"] = digest(data["body"])
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Replay mismatch"):
                runner.replay(path)

    def test_limits(self):
        for scenario, seed, runs in [
            ("unknown", 0, 1),
            ("all", -1, 1),
            ("all", 0, 0),
            ("all", 0, 13),
            ("all", True, 1),
        ]:
            with self.assertRaises(ValueError):
                runner.run(scenario, seed, runs)

    def test_isolation(self):
        with patch.dict(
            os.environ, AYLLU_PAUSED_AGENTS="codex,gemini,claude", GIT_DIR="/invalid"
        ):
            with patch(
                "socket.socket.connect",
                side_effect=AssertionError("Unexpected network"),
            ):
                result = runner.run("quota", 5, 4)
            self.assertEqual(os.environ["GIT_DIR"], "/invalid")
            self.assertIn("claude", os.environ["AYLLU_PAUSED_AGENTS"])
        self.assertEqual(result, runner.run("quota", 5, 4))
