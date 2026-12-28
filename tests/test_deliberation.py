import unittest
from pathlib import Path

from ayllu_core.evaluation.deliberation import compare, freeze


class Deliberation(unittest.TestCase):
    def test_paired(self):
        folder = Path(__file__).resolve().parents[1] / "examples/lab/grid-113"
        seal, votes = freeze(folder)
        same = compare(folder, seal, {"seal": seal, "votes": votes})
        self.assertEqual(same["changed_ballots"], 0)
        self.assertEqual(same["blind"], same["after"])
        simulation = compare(folder, seal)
        self.assertEqual(simulation["corrected"], 6)
        with self.assertRaises(ValueError):
            compare(folder, "wrong")
        votes.pop("T00")
        with self.assertRaises(ValueError):
            compare(folder, seal, {"seal": seal, "votes": votes})
