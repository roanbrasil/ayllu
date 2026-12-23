import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.evaluation.evidence import Evidence
from ayllu_core.coordination.market import resume, run
from ayllu_core.coordination.recovery import Journal, RecoveryRequired
from tests.test_market import CONFIG, TASK


class RestartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.team = Mock()
        self.team.history.return_value = []
        self.journal = Journal("lab", root)
        self.db = Evidence("lab", root / "scores.db")
        self.calls = []
        self.stop = None

    def invoke(self, cmd, msg, timeout):
        stage = msg["stage"]
        self.calls.append(stage)
        if self.stop == stage:
            raise SystemExit
        return {
            "bid": {"decision": "bid", "confidence": 0.7},
            "execute": {"artifact": "ok"},
            "review": {"comment": "check"},
            "verify": {"passed": True},
        }[stage]

    def start(self):
        return run(self.team, CONFIG, TASK, self.invoke, self.db, self.journal)

    def restart(self, job, **kwargs):
        return resume(
            self.team, CONFIG, job, self.invoke, self.db, self.journal, **kwargs
        )

    def test_unknown_outcome(self):
        self.stop = "execute"
        with self.assertRaises(SystemExit):
            self.start()
        job = self.journal.pending()[0]["id"]
        with self.assertRaises(RecoveryRequired):
            self.restart(job)
        with self.assertRaises(ValueError):
            self.restart(job, recovered=("b", "bad"))
        self.assertEqual(self.restart(job, recovered=("a", "ok"))["status"], "accepted")
        self.assertEqual(self.calls.count("execute"), 1)
        self.assertEqual(self.calls.count("verify"), 1)

    def test_exclusive_and_scope(self):
        self.stop = "review"
        with self.assertRaises(SystemExit):
            self.start()
        job = self.journal.pending()[0]["id"]
        with self.journal.open(job, CONFIG), self.assertRaises(RecoveryRequired):
            self.restart(job)
        with self.assertRaises(ValueError), self.journal.open(job, {}):
            pass
        other = Journal("other", self.journal.root)
        with self.assertRaises(ValueError), other.open(job, CONFIG):
            pass

    def test_verified_before_publication(self):
        def send(agent, text, stage, job):
            if stage == "verdict":
                raise RuntimeError("broker offline")

        self.team.bus.send.side_effect = send
        with self.assertRaises(RuntimeError):
            self.start()
        job = self.journal.pending()[0]["id"]
        self.team.bus.send.side_effect = None
        result = self.restart(job)
        self.assertEqual(result, self.restart(job))
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(self.db.scores("test")[0]["attempts"], 1)
        for stage in ("execute", "review", "verify"):
            self.assertEqual(self.calls.count(stage), 1)

    def test_verifier_pause(self):
        def adapter(cmd, msg, timeout):
            if msg["stage"] == "verify":
                raise TimeoutError
            return self.invoke(cmd, msg, timeout)

        result = run(self.team, CONFIG, TASK, adapter, self.db, self.journal)
        self.assertEqual(result["status"], "verification_unavailable")
        self.assertEqual(self.journal.pending()[0]["status"], "paused")
        self.assertEqual(self.restart(result["contract"])["status"], "accepted")
        self.assertEqual(self.calls.count("execute"), 1)
        self.assertEqual(self.journal.pending(), [])
