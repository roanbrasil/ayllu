"""Ayllu cluster CLI. One worker role per process."""

import argparse
import json
import logging
import re
import time
import uuid
from pathlib import Path

from ayllu_core.collaboration.council import LOCAL, ask
from ayllu_core.coordination.cluster import Cluster, connect, init, validate
from ayllu_core.coordination.distributed import serve_agent, serve_coordinator
from ayllu_core.evaluation.trial import trial
from ayllu_core.runtime.team import MODEL, Team


def batch_plan(cluster, kind, goal, acceptance, items, final=None):
    """Fan out the inputs and, optionally, run one dependent integration step."""
    if not isinstance(items, list) or not items:
        raise ValueError("Expected one or more object inputs")
    steps = [
        {
            "id": f"part-{i + 1}",
            "kind": kind,
            "goal": goal,
            "acceptance": acceptance,
            "payload": item,
            "depends": [],
        }
        for i, item in enumerate(items)
    ]
    if final is not None:
        steps.append(
            {**final, "id": "integration", "depends": [s["id"] for s in steps]}
        )
    return validate(steps, cluster.skills())


def stages(goal, skills):
    """Compile explicit sequential and parallel instructions without waiting for a model."""
    groups = re.split(r"\s*(?:->|→|\bthen\b|\bdepois\b)\s*", goal, flags=re.IGNORECASE)
    if len(groups) == 1 and "||" not in goal:
        return None
    steps = []
    prior = []
    for group in groups:
        current = []
        for part in group.split("||"):
            part = part.strip(" ,;.\n")
            matches = [
                skill
                for skill in skills
                if re.search(
                    r"(?<![\w.-])" + re.escape(skill) + r"(?![\w-])",
                    part,
                    re.IGNORECASE,
                )
            ]
            if len(matches) != 1:
                return None
            label = "step-" + str(len(steps) + 1)
            steps.append(
                {
                    "id": label,
                    "kind": matches[0],
                    "goal": part,
                    "acceptance": f"Pass the registered {matches[0]} verifier for {part}",
                    "depends": prior,
                }
            )
            current.append(label)
        prior = current
    return validate(steps, skills)


def plan(team, goal):
    skills = Cluster(team.key).skills()
    if not skills or not goal.strip() or len(goal) > 2000:
        raise ValueError("Need active skills and a goal of 1–2000 characters")
    compiled = stages(goal, skills)
    if compiled:
        return compiled
    prompt = (
        """Break the goal into a small ordered list of concrete tasks. Reply with only a JSON array.
Each element must have id (lowercase slug), kind (one available skill), goal (string),
acceptance (specific test as a string), depends (array of earlier ids, empty if independent).
Use each task once. Do not invent capabilities. Return [] if impossible.
Available skills: """
        + json.dumps(skills)
        + "\nGoal: "
        + goal
    )
    thread = "planning-" + uuid.uuid4().hex[:12]
    text, _ = ask(team, thread, MODEL, prompt, "proposal")
    steps = json.loads(text[text.index("[") : text.rindex("]") + 1])
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        raise ValueError("Expected a list of task objects")
    safe = [
        {k: s.get(k, []) for k in ("id", "kind", "goal", "acceptance", "depends")}
        for s in steps
    ]
    return validate(safe, skills)


def evaluate(team, models=LOCAL, kinds=("order", "reverse", "patch")):
    c = Cluster(team.key)
    suite = "eval-" + uuid.uuid4().hex[:12]
    for _, model in models:
        for kind in kinds:
            run = suite + "-" + uuid.uuid4().hex[:8]
            c.query(
                "INSERT INTO ay_evals(room,suite,model,kind) VALUES(%s,%s,%s,%s)",
                suite,
                model,
                kind,
            )
            start = time.monotonic()
            tokens = None
            try:
                measured = {}
                passed = trial(team, "local", run, model, kind, measured)
                status = "passed" if passed else "rejected"
                tokens = measured.get("tokens")
            except Exception as exc:
                status = (
                    "timeout" if "timeout" in type(exc).__name__.lower() else "error"
                )
                logging.getLogger(__name__).exception(
                    "Evaluation failed for %s on %s", model, kind
                )
            c.query(
                """WITH scope AS (SELECT %s::text r) UPDATE ay_evals
             SET status=%s,elapsed_ms=%s,tokens=%s FROM scope WHERE room=scope.r AND suite=%s AND model=%s AND kind=%s""",
                status,
                round((time.monotonic() - start) * 1000),
                tokens,
                suite,
                model,
                kind,
            )
    return suite


def tick(team):
    with connect() as db:
        if not db.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s)) AS ok", ("eval:" + team.key,)
        ).fetchone()["ok"]:
            return
        db.execute(
            "UPDATE ay_evals SET status='interrupted' WHERE room=%s AND status='running'",
            (team.key,),
        )
        due = db.execute(
            """UPDATE ay_schedule SET due=now()+interval_s*interval '1 second'
            WHERE room=%s AND enabled AND due<=now() RETURNING room""",
            (team.key,),
        ).fetchone()
        db.commit()
        if due:
            return evaluate(team)


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "role",
        choices=[
            "init",
            "agent",
            "coordinator",
            "status",
            "submit",
            "batch",
            "results",
            "plan",
            "schedule",
            "monitor",
            "eval",
            "review",
            "route",
            "run-best",
            "retry",
        ],
    )
    p.add_argument("value", nargs="?")
    p.add_argument("--config", type=Path, default=Path("examples/team.json"))
    p.add_argument("--broker", choices=["chaski", "kafka"], default="chaski")
    p.add_argument("--room", default="studio")
    p.add_argument("--engine", choices=["langchain", "sinew"], default="langchain")
    args = p.parse_args()
    role, value = args.role, args.value
    if role == "init":
        init()
        return
    if not value and role in (
        "agent",
        "coordinator",
        "submit",
        "batch",
        "results",
        "plan",
        "schedule",
        "retry",
    ):
        p.error("Supply a name, plan file, goal, schedule interval or paused job ID")
    c = Cluster(args.broker + "-ayllu-" + args.room)
    if role in ("review", "route", "run-best") and not value:
        p.error("Supply a plan file or evaluation kind")
    if role == "agent":
        return serve_agent(
            c, value, json.loads(args.config.read_text())["agents"][value]
        )
    if role == "status":
        result = c.snapshot()
    elif role == "review":
        result = c.submit(json.loads(Path(value).read_text()), review=True)
    elif role in ("route", "run-best"):
        options = c.routes().get(value)
        if not options:
            p.error("Choose order, reverse or patch")
        result = {"ranking": options}
        if role == "run-best":
            team = Team(args.broker, args.room, args.engine)
            with connect() as db:
                if not db.execute(
                    "SELECT pg_try_advisory_lock(hashtext(%s)) AS ok",
                    ("eval:" + team.key,),
                ).fetchone()["ok"]:
                    raise RuntimeError("Evaluation already running")
                result["suite"] = evaluate(
                    team, [("local", options[0]["model"])], [value]
                )
    elif role == "results":
        result = c.results(value)
    elif role == "batch":
        result = batch_plan(c, **json.loads(Path(value).read_text()))
    elif role == "submit":
        result = c.submit(json.loads(Path(value).read_text()))
    elif role == "schedule":
        seconds = int(value)
        if seconds and seconds < 300:
            p.error("Choose at least 300 seconds or 0 to disable")
        result = c.query(
            """INSERT INTO ay_schedule(room,interval_s,enabled,due) VALUES(%s,%s,%s,now()+%s*interval '1 second')
           ON CONFLICT(room) DO UPDATE SET interval_s=excluded.interval_s,enabled=excluded.enabled,due=excluded.due
           RETURNING *""",
            seconds,
            bool(seconds),
            seconds,
        )
    elif role == "retry":
        result = c.query(
            """UPDATE ay_jobs SET status='queued', data=data-'error'
            WHERE room=%s AND id=%s AND status='paused' RETURNING id""",
            value,
        )
    else:
        team = Team(args.broker, args.room, args.engine)
        if role == "coordinator":
            return serve_coordinator(team, value, json.loads(args.config.read_text()))
        if role == "monitor":
            while True:
                tick(team)
                time.sleep(15)
        if role == "eval":
            with connect() as db:
                if not db.execute(
                    "SELECT pg_try_advisory_lock(hashtext(%s)) AS ok",
                    ("eval:" + team.key,),
                ).fetchone()["ok"]:
                    raise RuntimeError("Evaluation already running")
                result = evaluate(team)
        if role == "plan":
            result = plan(team, value)
    print(json.dumps(result, default=str, indent=2))


if __name__ == "__main__":
    main()
