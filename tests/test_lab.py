import json
import os
import tempfile
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

from ayllu_core.coordination.goals import create, update
from ayllu_core.evaluation import messages, panels, patches, record
from ayllu_core.evaluation.lab import load
from ayllu_core.runtime.harness import encode_event


def ready():
    g = create(Path("/private"), "bench", "private", ["private"])
    g.update(
        commit="1" * 40,
        revision="a" * 64,
        clean=True,
        live=True,
        checks={"private": "passed"},
        check_plan="abc",
    )
    g["items"]["C1"]["resolution"] = True
    for action in ("recommend", "approve"):
        for role in record.ROLES:
            update(g, role, g["round"], action, "private", "private")
    return g


def synthetic():
    rows = []
    for index, votes in enumerate(product((False, True), repeat=3)):
        row = {"task": str(index), "correct": False}
        for arm in ("copies", "mixed"):
            copies = arm == "copies"
            ids = ["a"] * 3 if copies else ["a", "b", "c"]
            row[arm] = {
                "models": ids,
                "families": ids,
                "votes": [votes[0]] * 3 if copies else list(votes),
                "local": None,
                "remote": 0,
                "ms": 1,
            }
        rows.append(row)
    return rows


class Experiments(unittest.TestCase):
    def test_replay(self):
        g = ready()
        doc = record.export(g)
        self.assertNotIn("private", json.dumps(doc))
        self.assertEqual(
            record.verify(json.loads(json.dumps(doc)))["decision"], "ready"
        )
        g["votes"]["codex"]["round"] = "b" * 32
        with self.assertRaises(ValueError):
            record.export(g)
        for modify in [
            lambda b: b["ballots"].append(b["ballots"][0]),
            lambda b: b["ballots"][0].update(round="c" * 32),
            lambda b: b["evidence"].pop(),
            lambda b: b["checks"].clear(),
            lambda b: b["recommendations"].pop(),
        ]:
            bad = deepcopy(doc)
            modify(bad["body"])
            bad["digest"] = record.digest(bad["body"])
            with self.assertRaises(ValueError):
                record.verify(bad)

    def test_dissent(self):
        g = ready()
        update(g, "codex", g["round"], "reject", "private", "private")
        r = record.export(g)
        self.assertEqual(len(r["body"]["dissent"]), 1)
        self.assertEqual(record.verify(r)["decision"], "hold")

    def test_oracle(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent"
            patches.freeze(path)
            votes = {"p1": False, "p2": True, "p3": True, "p4": False}
            seal = patches.seal(path, votes)
            pin = seal["digest"]
            out = patches.score(path, seal, pin)
            self.assertEqual(out["per_approved"]["estimate"], 1)
            self.assertEqual(out["per_incorrect"]["estimate"], 0.5)
            self.assertEqual(out["inconclusive"], 1)
            self.assertEqual(len(out["results"]), 4)
            votes["p1"] = True
            with self.assertRaises(ValueError):
                patches.score(path, patches.seal(path, votes), pin)
            (path / "hidden").touch()
            with self.assertRaises(ValueError):
                patches.score(path, seal, pin)
            f = path / "visible.txt"
            f.write_text('{"a":true,"a":false}')
            with self.assertRaises(ValueError):
                load(f)

    @patch.dict(os.environ, {"AYLLU_CHAT_KIB": "1", "AYLLU_MESSAGE_KIB": "8"})
    def test_utf8(self):
        e = {"id": "1", "kind": "message", "text": "á"}
        e["text"] += "a" * (1024 - len(encode_event(e, "kafka")))
        self.assertEqual(len(encode_event(e, "kafka", compact=True)), 1024)
        with self.assertRaises(ValueError):
            encode_event(e, "chaski", compact=True)
        e["text"] += "x"
        with self.assertRaises(ValueError):
            encode_event(e, "kafka", compact=True)
        for b in ("chaski", "kafka"):
            rows = messages.replay(b, "compact")["rows"]
            self.assertIsNone(rows[1]["rejected"])
            self.assertEqual(rows[2]["rejected"], "words")
            self.assertEqual(messages.replay(b, "relaxed", 1)["wire_bytes"], 0)
            self.assertEqual(messages.replay(b, "reference")["rejected"], 0)

    def test_panels(self):
        data = synthetic()
        result = panels.compare(data)
        for arm, expected in (("copies", 1), ("mixed", 0)):
            r = result[arm]
            self.assertEqual(r["local_tokens"]["unknown"], 8)
            self.assertIsNone(r["remote_tokens"]["per_correct_acceptance"])
            for pair in r["pairwise_error_phi"].values():
                self.assertEqual(pair["estimate"], expected)
        self.assertEqual(result["paired_false_approval_delta"]["estimate"], -0.375)
        data[0]["correct"] = True
        data[0]["mixed"]["votes"] = [True] * 3
        data[0]["mixed"]["remote"] = 42
        data[1]["copies"]["votes"][0] = None
        out = panels.compare(data)
        self.assertEqual(out["mixed"]["remote_tokens"]["per_correct_acceptance"], 42)
        self.assertEqual(out["copies"]["coverage"], 7 / 8)
        with self.assertRaises(ValueError):
            panels.compare(data + data)
