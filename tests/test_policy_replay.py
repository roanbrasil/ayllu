import json
import subprocess
import sys
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path

from ayllu_core.evaluation.lab import load
from ayllu_core.evaluation.policies import compare
from ayllu_core.evaluation.record import ROLES, export
from tests.test_lab import ready

FIXTURES = Path(__file__).resolve().parents[1] / "examples/lab"


class PolicyReplay(unittest.TestCase):
    def test_all_combinations(self):
        g = ready()
        g["votes"] = {}
        snapshot = export(g)
        candidate = snapshot["body"]["candidate"]
        for states in product(
            ("yes", "no", "abstain", "missing", "reproduced"), repeat=3
        ):
            reviews = []
            for i, state in enumerate(states):
                if state == "missing":
                    continue
                proof = None
                if state == "reproduced":
                    proof = {
                        "candidate": candidate,
                        "failed": True,
                        "verifier": ROLES[(i + 1) % 3],
                        "artifact": "b" * 64,
                    }
                reviews.append(
                    {
                        "agent": ROLES[i],
                        "candidate": candidate,
                        "answer": "no" if proof else state,
                        "reproduction": proof,
                    }
                )
            supplement = {
                "version": "review-lab/1",
                "snapshot": snapshot["digest"],
                "reviews": reviews,
            }
            for role, state in zip(ROLES, states):
                outcome = compare(snapshot, role, supplement)["would_pass"]
                yes = states.count("yes")
                self.assertEqual(
                    outcome,
                    {
                        "tests_only": True,
                        "single": state == "yes",
                        "majority": yes >= 2,
                        "unanimity": yes == 3,
                        "evidence_veto": yes >= 2
                        and "missing" not in states
                        and "reproduced" not in states,
                    },
                )
            for row in reviews:
                for extra in (
                    row,
                    dict(row, candidate={**candidate, "round": "0" * 32}),
                ):
                    bad = {
                        **supplement,
                        "reviews": reviews + [extra] if extra is row else [extra],
                    }
                    with self.assertRaises(ValueError):
                        compare(snapshot, "codex", bad)

    def test_independent_reproduction(self):
        doc = load(FIXTURES / "mission.json")
        original = deepcopy(doc)
        self.assertFalse(compare(doc, "codex")["would_pass"]["evidence_veto"])
        for name, expected in (("opinion", True), ("reproduced", False)):
            supplement = load(FIXTURES / (name + ".json"))
            rules = compare(doc, "codex", supplement)["would_pass"]
            self.assertTrue(rules["majority"])
            self.assertFalse(rules["unanimity"])
            self.assertEqual(rules["evidence_veto"], expected)
        for change in ({"verifier": "gemini"}, {"artifact": ""}, {"candidate": {}}):
            data = deepcopy(supplement)
            data["reviews"][0]["reproduction"].update(change)
            with self.assertRaises(ValueError):
                compare(doc, "claude", data)
        supplement["reviews"][0]["agent"] = "codex"
        with self.assertRaises(ValueError):
            compare(doc, "claude", supplement)
        self.assertEqual(doc, original)

    def test_failed_check_holds_every_arm(self):
        g = ready()
        g["votes"] = {}
        g["checks"]["build"] = "failed"
        self.assertFalse(any(compare(export(g), "gemini")["would_pass"].values()))

    def test_no_mission_or_broker_dependencies(self):
        script = """
import sys,json
from ayllu_core.evaluation.policies import compare
doc=json.load(sys.stdin)
before=json.dumps(doc)
out=compare(doc,'claude')
assert json.dumps(doc)==before
assert out['simulation_only']
assert all(out['would_pass'].values())
assert not any(k.startswith(('ayllu_core.runtime','ayllu_core.coordination','kafka')) for k in sys.modules)
print(json.dumps(out))
"""
        output = subprocess.check_output(
            [sys.executable, "-B", "-c", script],
            input=json.dumps(export(ready())),
            text=True,
        )
        self.assertNotIn("production_ready", output)
        self.assertNotIn("approve", output)
