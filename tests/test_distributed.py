import os
import sys
import threading
import time
import unittest
import uuid
from contextlib import contextmanager
from unittest.mock import Mock, patch

import psycopg

from ayllu_core.coordination import distributed
from ayllu_core.coordination.cluster import Cluster, init, pool, presence
from ayllu_core.coordination.distributed import (
    DistributedCheckpoint,
    Uncertain,
    serve_agent,
)
from ayllu_core.coordination.market import NotStarted

# The adapter answers with the raw JSON that the request carries.
ECHO = """
import json, sys
r = json.load(sys.stdin)
print('{"id":"%s",%s}' % (r["id"], r["raw"]))
"""
VERIFY = """
import json, sys
print(json.dumps({"id": json.load(sys.stdin)["id"], "passed": True}))
"""
SPEC = {
    "command": [sys.executable, "-c", ECHO],
    "skills": ["test"],
    "reviews": ["test"],
}
STEP = {"id": "one", "kind": "test", "goal": "Compare", "acceptance": "Known answer"}


@unittest.skipUnless(
    os.getenv("AYLLU_TEST_DB") == "1", "needs a test PostgreSQL instance"
)
class DistributedTests(unittest.TestCase):
    def setUp(self):
        init()
        self.c = Cluster("test-" + uuid.uuid4().hex)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for table in ("ay_nodes", "ay_jobs", "ay_calls", "ay_scores"):
            self.c.query("DELETE FROM " + table + " WHERE room=%s")

    def start(self, name):
        """Run an agent until the test ends."""
        errors, stops = [], []

        @contextmanager
        def watched(*args):
            with presence(*args) as stop:
                stops.append(stop)
                yield stop

        def serve():
            try:
                with patch.object(distributed, "presence", watched):
                    serve_agent(self.c, name, SPEC)
            except Exception as exc:  # noqa: BLE001 - the test reports it
                errors.append(exc)

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        self.wait(lambda: stops or errors)

        def halt():
            for stop in stops:
                stop.set()
            worker.join(15)
            self.assertFalse(worker.is_alive())

        self.addCleanup(halt)
        return worker, errors

    def wait(self, ready):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if value := ready():
                return value
            time.sleep(0.05)
        self.fail("Timed out")

    def call(self, agent, stage, raw, seconds=30):
        key = uuid.uuid4().hex
        self.c.query(
            """INSERT INTO ay_calls(room,id,agent,job,request,deadline)
            VALUES(%s,%s,%s,'job',%s,now()+%s*interval '1 second')""",
            key,
            agent,
            psycopg.types.json.Jsonb(
                {"id": key, "stage": stage, "kind": "test", "raw": raw}
            ),
            seconds,
        )
        return key

    def row(self, key):
        return self.c.query(
            "SELECT status,reply FROM ay_calls WHERE room=%s AND id=%s", key
        )[0]

    def settled(self, key):
        return self.wait(
            lambda: (
                row
                if (row := self.row(key))["status"] not in ("queued", "executing")
                else None
            )
        )

    def test_refused_replies_do_not_stop_the_agent(self):
        worker, errors = self.start("go")
        refused = {
            '"confidence":NaN': "InvalidTextRepresentation",
            '"confidence":-Infinity': "InvalidTextRepresentation",
            r'"comment":"a\u0000b"': "UntranslatableCharacter",
        }
        for stage in ("bid", "review", "execute"):
            for raw, name in refused.items():
                with self.subTest(stage=stage, raw=raw):
                    row = self.settled(self.call("go", stage, raw))
                    self.assertEqual(
                        row["status"], "uncertain" if stage == "execute" else "error"
                    )
                    self.assertEqual(row["reply"], {"error": name})
        row = self.settled(self.call("go", "bid", '"confidence":0.5'))
        self.assertEqual((row["status"], row["reply"]["confidence"]), ("done", 0.5))
        self.assertTrue(worker.is_alive())
        self.assertEqual(errors, [])

    def test_lost_connection_still_ends_the_agent(self):
        lost = psycopg.OperationalError("connection lost")
        with patch.object(distributed, "answer", side_effect=lost):
            worker, errors = self.start("go")
            key = self.call("go", "bid", '"confidence":0.5')
            worker.join(15)
        self.assertEqual(errors, [lost])
        self.assertEqual(self.row(key)["status"], "executing")

    def checkpoint(self, agents):
        for name in agents:
            self.c.query(
                """INSERT INTO ay_nodes VALUES(%s,%s,'agent','s',
                '{"skills":["test"],"reviews":[]}',now()+interval '1 minute')""",
                name,
            )
        job = self.c.submit([STEP])["jobs"]["one"]
        row = self.c.claim("north")
        self.assertEqual(row["id"], job)
        return DistributedCheckpoint(self.c, row)

    def invoke(self, cp, stage="execute", timeout=1):
        request = {"id": "x", "contract": cp.job, "stage": stage, "kind": "test"}
        return cp.invoke(["busy"], request, timeout)

    def test_call_expired_before_execution(self):
        cp = self.checkpoint(["busy"])
        for _ in range(2):  # A replacement coordinator gets the same answer.
            with self.assertRaises(NotStarted):
                self.invoke(cp)
        calls = self.c.query("SELECT id,status FROM ay_calls WHERE room=%s")
        self.assertEqual([c["status"] for c in calls], ["expired"])
        self.c.query("UPDATE ay_nodes SET expires=now() WHERE room=%s")
        self.start("busy")
        self.settled(self.call("busy", "bid", '"confidence":0.5'))
        self.assertEqual(self.row(calls[0]["id"])["status"], "expired")

    def test_call_expired_during_execution(self):
        cp = self.checkpoint(["busy"])
        taken = threading.Thread(
            target=self.wait,
            args=(
                lambda: self.c.query(
                    """UPDATE ay_calls SET status='executing'
                    WHERE room=%s AND status='queued' RETURNING id"""
                ),
            ),
        )
        taken.start()
        with self.assertRaises(Uncertain):
            self.invoke(cp, timeout=2)
        taken.join()

    def test_busy_agent_keeps_its_score_and_the_job_moves_on(self):
        cp = self.checkpoint(["busy", "idle"])
        stop = threading.Event()

        def agents():
            # "busy" answers bids but never takes the execution.
            while not stop.wait(0.05):
                self.c.query(
                    """UPDATE ay_calls SET status='done',reply=request ||
                    '{"decision":"bid","confidence":0.9,"artifact":"ok"}'
                    WHERE room=%s AND status='queued'
                    AND (agent='idle' OR request->>'stage'='bid')"""
                )

        thread = threading.Thread(target=agents)
        thread.start()
        team = Mock()
        team.history.return_value = []
        verifier = [sys.executable, "-c", VERIFY]
        try:
            cp.work(team, {"verifier": verifier, "timeout": 3})
        finally:
            stop.set()
            thread.join()
        job = self.c.query("SELECT status,data FROM ay_jobs WHERE room=%s")[0]
        self.assertEqual(job["status"], "accepted")
        self.assertEqual(job["data"]["result"]["worker"], "idle")
        scores = self.c.query("SELECT agent,passed FROM ay_scores WHERE room=%s")
        self.assertEqual(scores, [{"agent": "idle", "passed": True}])


def tearDownModule():
    if pool.cache_info().currsize:
        pool().close()
        pool.cache_clear()


if __name__ == "__main__":
    unittest.main()
