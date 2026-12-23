import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from ayllu_core.coordination.assignments import next_assignment, transition
from ayllu_core.coordination.goals import Goals, create, sync, update


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "test", "Ship", ["Verify"])
        self.loop = {
            "last_poll": time.time(),
            "tasks": {
                "unit": {"status": "passed", "revision": "abc"},
                "idea-z": {"owner": "codex", "goal": "Run verification"},
            },
        }
        sync(self.g, "abc", True, self.loop)

    def act(self, agent, action, ticket):
        return transition(
            self.g, agent, action, "idea-z", "abc", ticket, "Checked result"
        )

    def test_resumes_and_requires_peer(self):
        self.assertIsNone(next_assignment(self.g, "claude", "abc")["item"])
        claim = next_assignment(self.g, "codex", "abc")
        self.assertEqual(claim, next_assignment(self.g, "codex", "abc"))
        ticket = claim["work"]["ticket"]
        self.act("codex", "renew", ticket)
        self.act("codex", "submit", ticket)
        for agent in ("codex", "local"):
            with self.assertRaises(ValueError):
                self.act(agent, "accept", ticket)
        self.g["checks"]["unit"] = "failed"
        with self.assertRaises(ValueError):
            self.act("claude", "accept", ticket)
        self.g["checks"]["unit"] = "passed"
        self.act("claude", "accept", ticket)
        self.assertEqual(self.g["items"]["idea-z"]["resolution"]["agent"], "claude")
        self.assertFalse(self.g["votes"])

    def test_expired_worker_cannot_submit(self):
        with patch("ayllu_core.coordination.assignments.time.time", return_value=1):
            first = next_assignment(self.g, "codex", "abc")
        second = next_assignment(self.g, "gemini", "abc")
        self.assertEqual(second["work"]["attempt"], 2)
        with self.assertRaises(ValueError):
            self.act("codex", "submit", first["work"]["ticket"])

    def test_returns_and_revision_change(self):
        first = next_assignment(self.g, "codex", "abc")["work"]
        self.act("codex", "submit", first["ticket"])
        self.act("claude", "return", first["ticket"])
        self.assertEqual(next_assignment(self.g, "codex", "abc")["work"]["attempt"], 2)
        sync(self.g, "def", True, self.loop)
        self.assertNotIn("work", self.g["items"]["idea-z"])
        with self.assertRaises(ValueError):
            next_assignment(self.g, "codex", "abc")

    def test_cannot_skip_review_or_claim_criterion(self):
        with self.assertRaises(ValueError):
            update(
                self.g, "claude", self.g["round"], "resolve", "done", "why", "idea-z"
            )
        with self.assertRaises(ValueError):
            transition(self.g, "codex", "claim", "C1", "abc")

    def test_concurrent_claims(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.com",
                    "commit",
                    "-qm",
                    "init",
                    "--allow-empty",
                ],
                check=True,
            )
            store = Goals("lab", "test", Path(d))
            with store.transaction(create(repo, "test", "Ship", ["Verify"])) as g:
                g["items"]["idea-one"] = {
                    "text": "One",
                    "owner": "team",
                    "kind": "finding",
                }
                rev = g["revision"]

            def claim(agent):
                with store.transaction() as g:
                    return next_assignment(g, agent, rev)["item"]

            with ThreadPoolExecutor(2) as workers:
                results = list(workers.map(claim, ["claude", "codex"]))
            self.assertCountEqual(results, [None, "idea-one"])
