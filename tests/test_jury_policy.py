import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.coordination.goals import create, jury, rotate
from ayllu_core.coordination.jury_policy import configure, evaluate, standby
from ayllu_core.coordination.pulse import coordinate

MODEL = "qwen3:30b-a3b"


class JuryPolicy(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, AYLLU_PAUSED_AGENTS="")
        env.start()
        self.addCleanup(env.stop)
        self.g = g = create("/project", "pilot", "Ship", ["Private approval"])
        g.update(
            round="epoch",
            revision="r",
            live=True,
            clean=True,
            commit="a" * 40,
            coordination={
                "ttl": 900,
                "peers": {
                    "gemini": {"at": 0},
                    "codex": {"at": 1000},
                    "claude": {"at": 1000},
                },
            },
        )
        configure(g, "epoch", "gemini", MODEL, 15, "Weekly quota")

    def renew(self, t):
        with patch("time.time", return_value=t):
            standby(self.g, "local", MODEL, "epoch", True)

    def test_expired_member_with_two_live_peers(self):
        g = self.g
        evaluate(g, 1000)
        self.renew(1500)
        evaluate(g, 1899)
        self.assertEqual(g["round"], "epoch")
        for role in ("codex", "claude"):
            g["coordination"]["peers"][role]["at"] = 1900
        evaluate(g, 1900)
        self.assertEqual(jury(g), ("codex", "local", "claude"))
        self.assertNotEqual(g["round"], "epoch")
        self.assertEqual(g["jury_changes"][0]["policy"]["cause"], "heartbeat_expired")
        self.assertNotIn("jury_policy", g)
        for tick in range(1901, 88301, 60):
            evaluate(g, tick)
        self.assertEqual(len(g["jury_changes"]), 1)
        self.assertEqual(g["votes"], {})

    def test_outage_and_recovery_reset_clock(self):
        g = self.g
        evaluate(g, 1000)
        self.renew(1800)
        evaluate(g, 1900)
        self.assertNotIn("since", g["jury_policy"])
        g["coordination"]["peers"]["gemini"]["at"] = 2000
        evaluate(g, 2000)
        self.assertEqual(g["jury_policy"]["state"], "armed")
        g["client_access"] = {"gemini": {"until": 2300}}
        evaluate(g, 2100)
        self.assertEqual(g["jury_policy"]["since"], 2100)
        evaluate(g, 2301)
        self.assertEqual(g["jury_policy"]["state"], "armed")

    @patch.dict(os.environ, AYLLU_PAUSED_AGENTS="gemini")
    def test_locked_round_and_candidate(self):
        g = self.g
        evaluate(g, 1000)
        self.renew(1800)
        g["votes"]["codex"] = {}
        evaluate(g, 1900)
        self.assertEqual(g["jury_policy"]["state"], "manual_decision")
        g["votes"].clear()
        g["items"]["R1"] = {"kind": "reject"}
        evaluate(g, 1901)
        self.assertEqual(g["jury_policy"]["state"], "manual_decision")
        g["items"].pop("R1")
        g["clean"] = False
        evaluate(g, 1902)
        self.assertEqual(g["jury_policy"]["state"], "candidate_unavailable")

    def test_standby_identity_and_revocation(self):
        g = self.g
        for role, model, epoch in [
            ("gemini", MODEL, "epoch"),
            ("local", "other", "epoch"),
            ("local", MODEL, "old"),
        ]:
            with self.assertRaises(ValueError):
                standby(g, role, model, epoch, True)
        self.renew(1500)
        standby(g, "local", MODEL, "epoch", False)
        self.assertNotIn("standby", g["jury_policy"])
        configure(g, "epoch", None, None, 60, "Cancelled")
        self.assertNotIn("jury_policy", g)
        with self.assertRaises(ValueError):
            configure(g, "epoch", "gemini", MODEL, 0, "Invalid")
        configure(g, "epoch", "gemini", MODEL, 60, "Rearm")
        rotate(g, "epoch", "claude", "local", "Manual override", MODEL)
        self.assertNotIn("jury_policy", g)

    def test_guardian_paused_and_stale_standby(self):
        g = self.g
        os.environ["AYLLU_PAUSED_AGENTS"] = "gemini"
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("ayllu_core.coordination.pulse.coordinate_once"),
        ):
            store = Mock(path=Path(folder) / "mission.json")
            store.transaction.side_effect = lambda: nullcontext(g)
            store.path.with_suffix(".pulse").write_text(json.dumps({"peers": {}}))
            self.renew(1000)
            for t in [1000, 1900]:
                with patch("time.time", return_value=t):
                    coordinate(store, None)
            self.assertEqual(g["jury_policy"]["state"], "waiting_for_standby")
            self.renew(1901)
            with patch("time.time", return_value=1902):
                coordinate(store, None)
            self.assertEqual(g["history"][-1]["agent"], "chair")
            self.assertEqual(g["jury_changes"][0]["policy"]["cause"], "operator_pause")
