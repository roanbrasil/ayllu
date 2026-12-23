import os
import unittest
import uuid
from unittest.mock import Mock, patch

from ayllu_core.coordination.cluster import Cluster, LostLease, init, presence, validate
from ayllu_core.coordination.fleet import batch_plan, plan, stages, tick

TASK = {
    "id": "check",
    "goal": "Fix boundary",
    "kind": "boundary",
    "acceptance": "Includes equality",
}


class PlannerChecks(unittest.TestCase):
    def test_reject_bad_graphs(self):
        for steps in (
            [],
            [TASK, TASK],
            [dict(TASK, depends=["check"])],
            [dict(TASK, depends=["later"]), dict(TASK, id="later")],
            [dict(TASK, kind="unknown")],
            [dict(TASK, payload="file")],
        ):
            with self.assertRaises(ValueError):
                validate(steps, ["boundary"])

    def test_compiled_plan(self):
        graph = stages(
            "boundary API || boundary lote, depois boundary gateway", ["boundary"]
        )
        self.assertEqual(graph[2]["depends"], ["step-1", "step-2"])
        self.assertIsNone(stages("missing -> boundary", ["boundary"]))

    def test_batch(self):
        cluster = Mock()
        cluster.skills.return_value = ["boundary"]
        graph = batch_plan(
            cluster, "boundary", "fix", "include equality", [{}, {}], TASK
        )
        self.assertEqual(graph[-1]["depends"], ["part-1", "part-2"])

    @patch("ayllu_core.coordination.fleet.ask")
    @patch("ayllu_core.coordination.fleet.Cluster")
    def test_planner_strips_extra_fields(self, cluster, ask):
        import json

        cluster.return_value.skills.return_value = ["boundary"]
        ask.return_value = (
            json.dumps([dict(TASK, command="not-allowed", payload="hidden")]),
            1,
        )
        self.assertEqual(plan(Mock(key="test"), "fix"), [dict(TASK, depends=[])])


@unittest.skipUnless(
    os.getenv("AYLLU_TEST_DB") == "1", "needs a test PostgreSQL instance"
)
class Integration(unittest.TestCase):
    def setUp(self):
        init()
        self.c = Cluster("test-" + uuid.uuid4().hex)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for table in ("ay_nodes", "ay_jobs", "ay_schedule", "ay_evals"):
            self.c.query("DELETE FROM " + table + " WHERE room=%s")

    def test_fence_and_dependencies(self):
        c = self.c
        with presence(c, "go", "agent", {"skills": ["boundary"]}):
            c.submit([TASK, dict(TASK, id="last", depends=["check"])])
            one = c.claim("a")
            self.assertIsNone(c.claim("b"))
            c.query("UPDATE ay_jobs SET expires=now() WHERE room=%s")
            two = c.claim("b")
            self.assertEqual(two["epoch"], 2)
            with self.assertRaises(LostLease):
                c.touch(one, status="accepted")
            c.touch(two, status="failed")
            self.assertIsNone(c.claim("a"))
            self.assertIn("blocked", [j["status"] for j in c.snapshot()["jobs"]])

    def test_registry(self):
        with presence(self.c, "go", "agent", {"skills": ["boundary"]}):
            self.assertEqual(self.c.skills(), ["boundary"])
            with self.assertRaises(ValueError), presence(self.c, "go", "agent", {}):
                pass
        self.assertEqual(self.c.skills(), [])

    @patch("ayllu_core.coordination.fleet.evaluate")
    def test_scheduled_once(self, evaluate):
        self.c.query("INSERT INTO ay_schedule(room,interval_s) VALUES(%s,3600)")
        team = Mock(key=self.c.room)
        tick(team)
        tick(team)
        evaluate.assert_called_once()

    def test_review_gate(self):
        c = self.c
        with presence(c, "go", "agent", {"skills": ["boundary"]}):
            for allowed in (False, True):
                plan_id = c.submit([TASK], review=True)["plan"]
                self.assertIsNone(c.claim("a"))
                self.assertEqual(c.snapshot()["pending"][0]["plan"], plan_id)
                self.assertTrue(c.decide(plan_id, allowed))
                self.assertFalse(c.decide(plan_id, not allowed))
                self.assertEqual(bool(c.claim("a")), allowed)

    def test_recall(self):
        c = self.c
        with presence(c, "go", "agent", {"skills": ["boundary"]}):
            c.submit([TASK])
            job = c.claim("a")
            self.assertFalse(c.memory("boundary"))
            job["data"]["result"] = {"artifact": "verified"}
            c.touch(job, job["data"], "accepted")
            self.assertEqual(c.memory("boundary")[0]["artifact"], "verified")
            self.assertFalse(c.memory("boundary", "not found"))
            with patch.dict(os.environ, AYLLU_EMBED="off"):
                found = c.memory("boundary", "fix", semantic=True)
                self.assertEqual(found[0]["method"], "keywords")
                self.assertFalse(c.memory("other", "fix", semantic=True))

    def test_routes(self):
        from ayllu_core.collaboration.council import LOCAL

        for model, status in zip(LOCAL, ["timeout", "passed"]):
            self.c.query(
                "INSERT INTO ay_evals(room,suite,kind,model,status) VALUES(%s,'t','patch',%s,%s)",
                model[1],
                status,
            )
        self.assertEqual(self.c.routes()["patch"][0]["wins"], 1)
