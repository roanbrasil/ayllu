import hashlib
import json
import logging
import threading

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from ayllu_core.coordination.cluster import TTL, Cluster, LostLease, connect, presence
from ayllu_core.coordination.market import NotStarted, _round, exchange
from ayllu_core.coordination.recovery import Checkpoint


class Uncertain(RuntimeError):
    pass


def failure(request, exc):
    state = "uncertain" if request.get("stage") == "execute" else "error"
    return state, {"error": type(exc).__name__}


def answer(cluster, call, state, reply):
    cluster.query(
        """WITH scope AS (SELECT %s::text r) UPDATE ay_calls SET status=%s,reply=%s
        FROM scope WHERE room=scope.r AND id=%s AND status='executing'""",
        state,
        Jsonb(reply),
        call,
    )


def serve_agent(cluster, name, spec):
    card = {key: spec.get(key, []) for key in ("skills", "reviews")}
    with presence(cluster, name, "agent", card) as stop:
        while not stop.is_set():
            jobs = cluster.query(
                """WITH pick AS (SELECT id FROM ay_calls WHERE room=%s
                AND agent=%s AND status='queued' AND deadline>now()
                ORDER BY created LIMIT 1 FOR UPDATE SKIP LOCKED)
                UPDATE ay_calls c SET status='executing' FROM pick
                WHERE c.id=pick.id RETURNING c.id,c.request,extract(epoch FROM deadline-now()) AS seconds""",
                name,
            )
            if not jobs:
                stop.wait(0.4)
                continue
            row = jobs[0]
            req = row["request"]
            try:
                stage = req["stage"]
                skills = card["reviews"] if stage == "review" else card["skills"]
                if (
                    stage not in ("bid", "execute", "review")
                    or req["kind"] not in skills
                ):
                    raise ValueError("Unexpected request")
                reply = exchange(spec["command"], req, float(row["seconds"]))
                state = "done"
            except (ValueError, OSError, KeyError, RecursionError) as exc:
                state, reply = failure(req, exc)
            try:
                answer(cluster, row["id"], state, reply)
            except (psycopg.DataError, psycopg.errors.StatementTooComplex) as exc:
                # Python accepts JSON that jsonb refuses, such as NaN or \u0000.
                answer(cluster, row["id"], *failure(req, exc))


class DistributedCheckpoint(Checkpoint):
    def __init__(self, cluster, job):
        super().__init__(None, job["id"], job["data"])
        self.cluster = cluster
        self.row = job
        self.stop = threading.Event()

    def guard(self):
        if self.stop.is_set():
            raise LostLease(self.job)
        self.cluster.touch(self.row)

    def beat(self):
        while not self.stop.wait(TTL / 4):
            try:
                self.guard()
            except (LostLease, psycopg.Error, PoolTimeout):
                self.stop.set()
                return

    def save(self, status, **changes):
        with self.mutex:
            self.data.update(changes)
            self.cluster.touch(self.row, self.data)

    def execute(self, agent, callback):
        # The durable mailbox, keyed by job and request body, owns the execution.
        return callback()

    def invoke(self, command, request, timeout):
        self.guard()
        if request["stage"] == "verify":
            return exchange(command, request, timeout)
        agent = command[0]
        body = {k: v for k, v in request.items() if k != "id"}
        key = hashlib.sha256(
            json.dumps([agent, body], sort_keys=True).encode()
        ).hexdigest()
        request["id"] = key
        with connect() as db:
            if not db.execute(
                """SELECT id FROM ay_jobs WHERE id=%s AND status='running'
                AND epoch=%s AND expires>now() FOR UPDATE""",
                (self.job, self.row["epoch"]),
            ).fetchone():
                raise LostLease(self.job)
            db.execute(
                """INSERT INTO ay_calls(room,id,agent,job,request,deadline)
              VALUES(%s,%s,%s,%s,%s,now()+%s*interval '1 second') ON CONFLICT DO NOTHING""",
                (self.cluster.room, key, agent, self.job, Jsonb(request), timeout),
            )
        while not self.stop.is_set():
            row = self.cluster.query(
                "SELECT status,reply,deadline<=now() expired FROM ay_calls WHERE room=%s AND id=%s",
                key,
            )[0]
            if row["status"] == "done":
                self.guard()
                return row["reply"]
            if row["status"] == "uncertain" or (
                row["expired"]
                and row["status"] == "executing"
                and request["stage"] == "execute"
            ):
                raise Uncertain(self.job)
            if row["status"] == "queued" and row["expired"]:
                # The agent may have taken the call since the read above.
                self.cluster.query(
                    """UPDATE ay_calls SET status='expired' WHERE room=%s AND id=%s
                    AND status='queued' AND deadline<=now()""",
                    key,
                )
                continue
            if row["status"] == "expired":
                raise NotStarted("The call expired in the queue")
            if row["status"] == "error" or row["expired"]:
                raise TimeoutError("No valid response")
            self.stop.wait(0.2)
        raise LostLease(self.job)

    def scores(self, kind):
        return self.cluster.query(
            """SELECT agent,count(*) attempts,count(*) FILTER(WHERE passed) passed
                            FROM ay_scores WHERE room=%s AND kind=%s GROUP BY agent""",
            kind,
        )

    def save_score(self, run, kind, agent, model, passed, tokens, replay=False):
        self.guard()
        with connect() as db:
            if not db.execute(
                """SELECT id FROM ay_jobs WHERE id=%s AND status='running'
                AND epoch=%s AND expires>now() FOR UPDATE""",
                (self.job, self.row["epoch"]),
            ).fetchone():
                raise LostLease(self.job)
            db.execute(
                """INSERT INTO ay_scores VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING""",
                (self.cluster.room, run, kind, agent, passed),
            )

    def work(self, team, config):
        from types import SimpleNamespace

        thread = threading.Thread(target=self.beat, daemon=True)
        thread.start()
        try:
            if self.row["epoch"] > 1:
                team.bus.send(
                    self.row["owner"], "Recovered expired lease", "resumed", self.job
                )
            if "agents" not in self.data:
                cards = self.cluster.agents()
                if not any(
                    self.data["task"]["kind"] in card["skills"]
                    for card in cards.values()
                ):
                    self.cluster.touch(self.row, status="queued")
                    return
                parents = self.cluster.query(
                    """SELECT step,data->'result'->>'artifact' artifact
                    FROM ay_jobs WHERE room=%s AND id=ANY(%s)""",
                    self.row["deps"],
                )
                if parents:
                    task = self.data["task"]
                    task["payload"] = {
                        **(task.get("payload") or {}),
                        "upstream": {p["step"]: p["artifact"] for p in parents},
                    }
                self.save("snapshot", agents=cards, verifier=config["verifier"])
            if self.data["verifier"] != config["verifier"]:
                raise ValueError("Verifier mismatch")
            agents = {
                name: {**card, "command": [name]}
                for name, card in self.data["agents"].items()
            }
            result = self.data.get("result") or _round(
                team,
                {**config, "agents": agents},
                self,
                self.invoke,
                SimpleNamespace(scores=self.scores, save=self.save_score),
            )
            status = "accepted" if result["status"] == "accepted" else "failed"
            if result["status"] == "verification_unavailable":
                status = "paused"
            self.cluster.touch(self.row, self.data, status)
        except LostLease:
            raise
        except Exception as exc:
            self.data["error"] = type(exc).__name__
            self.cluster.touch(
                self.row,
                self.data,
                "uncertain" if isinstance(exc, Uncertain) else "paused",
            )
            raise
        finally:
            self.stop.set()


def serve_coordinator(team, name, config):
    cluster = Cluster(team.key)
    with presence(cluster, name, "coordinator", {}) as stop:
        while not stop.is_set():
            row = cluster.claim(name)
            if not row:
                stop.wait(0.6)
                continue
            print(name, row["id"], row["epoch"], flush=True)
            try:
                DistributedCheckpoint(cluster, row).work(team, config)
            except Exception:
                logging.getLogger(__name__).exception(
                    "Coordinator could not finish %s", row["id"]
                )
