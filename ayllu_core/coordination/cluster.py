"""PostgreSQL coordination for a trusted Ayllu installation."""

import os
import re
import threading
import uuid
from contextlib import contextmanager
from functools import lru_cache

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ayllu_core.runtime.team import STATE

TTL = 12
DDL = """
CREATE TABLE IF NOT EXISTS ay_nodes(
 room text, name text, role text, session text, card jsonb, expires timestamptz,
 PRIMARY KEY(room,name));
CREATE TABLE IF NOT EXISTS ay_jobs(
 id text PRIMARY KEY, room text, plan text, step text, deps text[], data jsonb,
 status text DEFAULT 'queued', owner text, epoch int DEFAULT 0, expires timestamptz,
 updated timestamptz DEFAULT now(), UNIQUE(plan,step));
CREATE INDEX IF NOT EXISTS ay_queue ON ay_jobs(room,status,updated);
CREATE TABLE IF NOT EXISTS ay_calls(
 id text PRIMARY KEY, room text, job text, agent text, request jsonb, reply jsonb,
 status text DEFAULT 'queued', deadline timestamptz, created timestamptz DEFAULT now());
CREATE INDEX IF NOT EXISTS ay_inbox ON ay_calls(room,agent,status);
CREATE TABLE IF NOT EXISTS ay_scores(
 room text, run text, kind text, agent text, passed boolean, PRIMARY KEY(room,run));
CREATE TABLE IF NOT EXISTS ay_evals(
 room text, suite text, model text, kind text, started timestamptz DEFAULT now(),
 status text DEFAULT 'running', elapsed_ms int, tokens int, PRIMARY KEY(room,suite,model,kind));
CREATE TABLE IF NOT EXISTS ay_schedule(
 room text PRIMARY KEY, due timestamptz DEFAULT now(), interval_s int, enabled boolean DEFAULT true);
"""


class LostLease(RuntimeError):
    pass


def options():
    dsn = os.getenv("AYLLU_DATABASE_URL")
    kwargs = (
        {}
        if dsn
        else {
            "host": "127.0.0.1",
            "port": 15439,
            "dbname": "ayllu",
            "user": "postgres",
            "password": (STATE / "cluster.env").read_text().strip().split("=", 1)[1],
        }
    )
    return dsn or "", {**kwargs, "row_factory": dict_row, "connect_timeout": 5}


def connect():
    dsn, kwargs = options()
    return psycopg.connect(dsn, **kwargs)


@lru_cache(maxsize=1)
def pool():
    dsn, kwargs = options()
    return ConnectionPool(
        dsn,
        kwargs=kwargs,
        min_size=1,
        max_size=6,
        timeout=8,
        open=True,
        check=ConnectionPool.check_connection,
    )


def init():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(961754)")
        db.execute(DDL)


def valid(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", value)


def validate(steps, skills):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError("Expected 1 to 12 steps")
    seen = set()
    for step in steps:
        if (
            not isinstance(step, dict)
            or not valid(step.get("id"))
            or step["id"] in seen
        ):
            raise ValueError("Invalid or duplicate step ID")
        if not valid(step.get("kind")) or step["kind"] not in skills:
            raise ValueError("Unknown capability")
        if not all(
            isinstance(step.get(k), str) and 0 < len(step[k].strip()) <= 2000
            for k in ("goal", "acceptance")
        ):
            raise ValueError("Missing goal or acceptance check")
        if step.get("payload") is not None and not isinstance(step["payload"], dict):
            raise ValueError("Expected an object payload")
        deps = step.get("depends", [])
        if (
            not isinstance(deps, list)
            or not all(valid(d) and d in seen for d in deps)
            or len(set(deps)) != len(deps)
        ):
            raise ValueError("Dependencies must identify earlier steps exactly once")
        seen.add(step["id"])
    return steps


def rank_models(rows, models):
    evidence = {(r["kind"], r["model"]): r for r in rows}
    routes = {}
    for kind in ("order", "reverse", "patch"):
        options = []
        for model in models:
            row = evidence.get((kind, model), {})
            n, w = row.get("attempts", 0), row.get("wins", 0)
            options.append(
                {
                    "model": model,
                    "attempts": n,
                    "wins": w,
                    "score": (w + 1) / (n + 2),
                    "latency": row.get("latency"),
                }
            )
        routes[kind] = sorted(
            options,
            key=lambda r: (-r["score"], -r["attempts"], r["latency"] or float("inf")),
        )
    return routes


class Cluster:
    def __init__(self, room):
        self.room = room

    def query(self, sql, *params):
        with pool().connection() as db:
            cursor = db.execute(sql, (self.room, *params))
            return cursor.fetchall() if cursor.description else []

    def nodes(self):
        return self.query("""SELECT name,role,card,expires,expires>now() AS live FROM ay_nodes
            WHERE room=%s ORDER BY role,name""")

    def agents(self):
        return {
            r["name"]: r["card"]
            for r in self.nodes()
            if r["live"] and r["role"] == "agent"
        }

    def skills(self):
        return sorted({kind for a in self.agents().values() for kind in a["skills"]})

    def submit(self, steps, review=False):
        validate(steps, self.skills())
        plan = "plan-" + uuid.uuid4().hex
        ids = {}
        with pool().connection() as db:
            for step in steps:
                job = "job-" + uuid.uuid4().hex
                ids[step["id"]] = job
                task = {
                    k: step.get(k) for k in ("kind", "goal", "acceptance", "payload")
                }
                db.execute(
                    """INSERT INTO ay_jobs(room,id,plan,step,deps,data,status)
                  VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        self.room,
                        job,
                        plan,
                        step["id"],
                        [ids[d] for d in step.get("depends", [])],
                        Jsonb({"task": task, "effects": {}}),
                        "pending" if review else "queued",
                    ),
                )
        return {"plan": plan, "jobs": ids}

    def decide(self, plan, approve):
        return self.query(
            """WITH scope AS (SELECT %s::text r) UPDATE ay_jobs SET status=%s,updated=now(),
          data=data || jsonb_build_object('review',%s::text,'reviewed_at',now())
          FROM scope WHERE room=scope.r AND plan=%s AND status='pending' RETURNING id""",
            "queued" if approve else "declined",
            "approved" if approve else "declined",
            plan,
        )

    def memory(self, kind, search="", semantic=False):
        from ayllu_core.collaboration.memory import rank_verified

        if semantic and not 1 <= len(search.strip()) <= 1500:
            raise ValueError("Semantic search requires a query of 1–1500 characters")
        rows = self.query(
            """SELECT plan,step,updated,data->'task'->>'goal' goal,
          data->'result'->>'worker' worker,left(data->'result'->>'artifact',4000) artifact
          FROM ay_jobs WHERE room=%s AND status='accepted' AND data->'task'->>'kind'=%s
          AND strpos(lower(data->'task'->>'goal'),lower(%s))>0 ORDER BY updated DESC,id LIMIT %s""",
            kind,
            "" if semantic else search,
            50 if semantic else 10,
        )
        return rank_verified(rows, search.strip(), [self.room, kind]) if semantic else rows

    def routes(self):
        from ayllu_core.collaboration.council import LOCAL

        rows = self.query("""SELECT kind,model,count(*) attempts,count(*) FILTER(WHERE status='passed') wins,
             avg(elapsed_ms)::int latency FROM ay_evals WHERE room=%s AND started>now()-interval '30 days'
             AND status IN ('passed','rejected','timeout','error') GROUP BY kind,model""")
        return rank_models(rows, [model for _, model in LOCAL])

    def claim(self, name):
        with pool().connection() as db:
            db.execute(
                """UPDATE ay_jobs j SET status='blocked',updated=now()
             WHERE room=%s AND status='queued' AND EXISTS
             (SELECT FROM ay_jobs d WHERE d.id=ANY(j.deps) AND d.status IN ('failed','blocked','uncertain'))""",
                (self.room,),
            )
            return db.execute(
                """WITH pick AS (
              SELECT id FROM ay_jobs j WHERE room=%s AND
              (status='queued' OR (status='running' AND expires<=now()))
              AND NOT EXISTS (SELECT FROM ay_jobs d WHERE d.id=ANY(j.deps) AND d.status!='accepted')
              AND (epoch>0 OR EXISTS(SELECT FROM ay_nodes n WHERE n.room=j.room AND role='agent'
                 AND expires>now() AND n.card->'skills' ? (j.data->'task'->>'kind')))
              ORDER BY updated LIMIT 1 FOR UPDATE SKIP LOCKED)
              UPDATE ay_jobs j SET owner=%s,epoch=epoch+1,status='running',
               expires=now()+%s*interval '1 second',updated=now()
              FROM pick WHERE j.id=pick.id RETURNING j.*""",
                (self.room, name, TTL),
            ).fetchone()

    def touch(self, job, body=None, status="running"):
        rows = self.query(
            """WITH scope AS (SELECT %s::text r) UPDATE ay_jobs SET data=coalesce(%s,data),status=%s,
                expires=now()+%s*interval '1 second',updated=now()
                FROM scope WHERE room=scope.r AND id=%s AND epoch=%s AND status='running' AND expires>now() RETURNING id""",
            Jsonb(body) if body is not None else None,
            status,
            TTL,
            job["id"],
            job["epoch"],
        )
        if not rows:
            raise LostLease(job["id"])

    def results(self, plan):
        return self.query(
            """SELECT id,step,status,owner,epoch,data->'result' AS result,
            data->>'error' AS error FROM ay_jobs WHERE room=%s AND plan=%s ORDER BY step""",
            plan,
        )

    def snapshot(self):
        return {
            "nodes": self.nodes(),
            "routes": self.routes(),
            "pending": self.query("""SELECT plan, jsonb_object_agg(step,jsonb_build_object('task',data->'task','dependencies',deps,'id',id)) steps
                FROM ay_jobs WHERE room=%s AND status='pending' GROUP BY plan ORDER BY min(updated) LIMIT 20"""),
            "jobs": self.query("""SELECT id,plan,step,deps,owner,epoch,status,updated,
                data->'task'->>'goal' goal,data->'result'->>'worker' worker,data->>'error' error,data->'bids' bids,data->'requirements' requirements,data->>'review' review
                FROM ay_jobs WHERE room=%s ORDER BY updated DESC LIMIT 100"""),
            "evals": self.query("""SELECT suite,model,kind,status,elapsed_ms,tokens,started
                FROM ay_evals WHERE room=%s ORDER BY started DESC LIMIT 100"""),
            "schedule": self.query(
                "SELECT due,interval_s,enabled FROM ay_schedule WHERE room=%s"
            ),
        }


@contextmanager
def presence(cluster, name, role, card):
    if not valid(name):
        raise ValueError("Invalid node name")
    sid = uuid.uuid4().hex
    rows = cluster.query(
        """INSERT INTO ay_nodes VALUES(%s,%s,%s,%s,%s,now()+%s*interval '1 second')
        ON CONFLICT(room,name) DO UPDATE SET role=excluded.role,session=excluded.session,
        card=excluded.card,expires=excluded.expires WHERE ay_nodes.expires<=now() RETURNING name""",
        name,
        role,
        sid,
        Jsonb(card),
        TTL,
    )
    if not rows:
        raise ValueError("Active node name already registered")
    stop = threading.Event()

    def beat():
        while not stop.wait(TTL / 4):
            try:
                if not cluster.query(
                    """WITH scope AS (SELECT %s::text r) UPDATE ay_nodes
                SET expires=now()+%s*interval '1 second' FROM scope
                WHERE room=scope.r AND name=%s AND session=%s AND expires>now() RETURNING name""",
                    TTL,
                    name,
                    sid,
                ):
                    break
            except psycopg.Error:
                break
        stop.set()

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield stop
    finally:
        stop.set()
        cluster.query(
            "UPDATE ay_nodes SET expires=now() WHERE room=%s AND name=%s AND session=%s",
            name,
            sid,
        )
