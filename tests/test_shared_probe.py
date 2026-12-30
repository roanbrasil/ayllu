import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from ayllu_core.cli.reconnect import reserve
from ayllu_core.coordination import shared_probe
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.providers import (
    failed,
    locked_out,
    recovered,
    reserve_probe,
)


class SharedProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "provider-probes.sqlite3"
        for override in (
            patch.object(shared_probe, "STATE", self.root),
            patch.dict(os.environ, AYLLU_PROBE_ACCOUNT_CODEX="private-label"),
        ):
            override.start()
            self.addCleanup(override.stop)
        self.rooms = [
            create("/private-project", name, "private mission", ["private check"])
            for name in ("first-room", "second-room")
        ]
        for g in self.rooms:
            g.update(
                live=True,
                coordination={
                    "checked": 5000,
                    "peers": {"codex": {"mode": "working", "at": 1000}},
                },
            )

    def test_two_rooms_one_launch(self):
        first, second = self.rooms
        failed(first, "codex", "QuotaExhausted", 1000, reset_at=5000)
        self.assertFalse(reserve(second, "codex", 4999, manual=True))
        barrier = Barrier(2)

        def start(room):
            barrier.wait(timeout=5)
            return reserve(room, "codex", 5000)

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(start, self.rooms))
        self.assertCountEqual(results, [True, False])
        loser = self.rooms[results.index(False)]
        self.assertNotIn("codex", loser.get("reconnect", {}))
        self.assertFalse(reserve_probe(loser, "codex", 5299))
        self.assertTrue(reserve_probe(loser, "codex", 5300))
        recovered(first, "codex", 5000)
        self.assertEqual(locked_out(second, "codex", 5301), "QuotaExhausted")
        recovered(loser, "codex", 5300)
        self.assertIsNone(locked_out(second, "codex", 5302))
        for private in (b"private", b"first-room", b"second-room"):
            self.assertNotIn(private, self.db.read_bytes())
        self.assertNotIn("private-label", json.dumps(self.rooms))

    def test_separate_accounts_and_private_failures(self):
        first, second = self.rooms
        failed(first, "codex", "PolicyBlocked", 100)
        self.assertFalse(self.db.exists())
        self.assertIsNone(locked_out(second, "codex", 101))
        failed(first, "codex", "RateLimited", 5000)
        with patch.dict(os.environ, AYLLU_PROBE_ACCOUNT_CODEX="other"):
            self.assertTrue(reserve_probe(second, "codex", 5001))
        self.assertEqual(locked_out(second, "codex", 5001), "RateLimited")
        recovered(second, "codex", 4999)
        self.assertEqual(locked_out(second, "codex", 5002), "RateLimited")

    def test_no_account_no_sharing(self):
        first, second = self.rooms
        with patch.dict(os.environ, AYLLU_PROBE_ACCOUNT_CODEX=""):
            failed(first, "codex", "QuotaExhausted", 100)
            self.assertTrue(reserve_probe(second, "codex", 101))
            self.assertFalse(self.db.exists())

    def test_offline_and_storage_failure(self):
        first, second = self.rooms
        first["offline_simulation"] = True
        failed(first, "codex", "QuotaExhausted", 100)
        self.assertFalse(self.db.exists())
        with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError()):
            self.assertFalse(reserve_probe(second, "codex", 5000))
