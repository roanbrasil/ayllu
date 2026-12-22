"""Language-neutral contract rounds. Only the local operator configures executables."""

import argparse
import concurrent.futures
import json
import math
import os
import re
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import httpx

from evidence import Evidence
from team import Team


def recall(team, query, limit=3):
    notes = [e for e in team.history() if e["kind"] == "memory"][-50:]
    if not notes:
        return []
    texts = [query[:1500]] + [e["text"][:1500] for e in notes]
    try:
        if os.getenv("AYLLU_EMBED") == "off":
            raise ValueError("Keyword mode")
        with httpx.Client(trust_env=False, timeout=10) as client:
            vectors = (
                client.post(
                    "http://127.0.0.1:11434/api/embed",
                    json={"model": os.getenv("AYLLU_EMBED", "bge-m3"), "input": texts},
                )
                .raise_for_status()
                .json()["embeddings"]
            )

        if len(vectors) != len(texts) or not vectors[0]:
            raise ValueError("Incomplete embeddings")

        def norm(v):
            return math.sqrt(sum(x * x for x in v)) or 1

        q = vectors[0]
        scores = [
            sum(a * b for a, b in zip(q, v)) / (norm(q) * norm(v)) for v in vectors[1:]
        ]
        method = "embedding"
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        terms = [set(re.findall(r"\w+", s.casefold())) for s in texts]
        scores = [len(t & terms[0]) / max(1, len(t | terms[0])) for t in terms[1:]]
        method = "keywords"
    ranked = sorted(zip(scores, notes), key=lambda p: p[0], reverse=True)
    return [
        {
            "text": e["text"][:1500],
            "thread": e["thread"],
            "score": round(s, 4),
            "method": method,
        }
        for s, e in ranked
        if s > 0
    ][:limit]


def exchange(command, request, timeout):
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(a, str) for a in command)
    ):
        raise ValueError("Expected a command argument array")
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        stdout, _ = proc.communicate(json.dumps(request).encode(), timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise TimeoutError("Adapter deadline exceeded") from None
    if proc.returncode or len(stdout) > 64000:
        raise ValueError("Adapter failed or response too large")
    reply = json.loads(stdout)
    if not isinstance(reply, dict) or reply.get("id") != request["id"]:
        raise ValueError("Uncorrelated reply")
    return reply


def run(team, config, task, invoke=exchange, store=None):
    kind = task["kind"]
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", kind):
        raise ValueError("Invalid task type")
    description = task["goal"]
    acceptance = task["acceptance"]
    if not all(
        isinstance(x, str) and 0 < len(x) <= 2000 for x in [description, acceptance]
    ):
        raise ValueError("Invalid announcement")
    contract = "job-" + uuid.uuid4().hex
    agents = config["agents"]
    verifier = config["verifier"]
    timeout = config.get("timeout", 30)
    store = store or Evidence(team.key + ":market")
    records = {r["agent"]: r for r in store.scores(kind)}

    def emit(stage, text, agent="manager"):
        team.bus.send(agent, text, stage, contract)

    def request(command, stage, actor, **data):
        reply = invoke(
            command,
            dict(
                version=1, id=uuid.uuid4().hex, contract=contract, stage=stage, **data
            ),
            timeout,
        )
        usage = reply.get("usage")
        if usage is not None:
            if not isinstance(usage, dict) or not isinstance(usage.get("model"), str):
                raise ValueError("Invalid usage")
            team.record(
                actor,
                usage["model"],
                usage.get("inputs"),
                usage.get("outputs"),
                contract,
                "adapter",
            )
        return reply

    def finish(status, worker=None, artifact=None):
        emit("closed", status)
        return {
            "contract": contract,
            "status": status,
            "worker": worker,
            "artifact": artifact,
        }

    abstract = {"kind": kind, "goal": description, "acceptance": acceptance}
    emit("announcement", description)
    candidates = {a: v for a, v in agents.items() if kind in v["skills"]}
    if not candidates:
        return finish("ineligible")
    memory = recall(team, description)
    if memory:
        emit("recall", f"Retrieved {len(memory)} notes via {memory[0]['method']}")
    bids = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {
            pool.submit(request, v["command"], "bid", a, **abstract): a
            for a, v in candidates.items()
        }
        for job in concurrent.futures.as_completed(jobs):
            agent = jobs[job]
            try:
                result = job.result()
                if result.get("decision") in ("busy", "ineligible", "low_ranking"):
                    emit("refusal", result["decision"], agent)
                    continue
                p = result.get("confidence")
                if (
                    result.get("decision") != "bid"
                    or type(p) not in (float, int)
                    or not 0 <= p <= 1
                ):
                    raise ValueError("Invalid proposal")
            except (ValueError, OSError):
                emit("refusal", "Invalid or late response", agent)
                continue
            h = records.get(agent, {})
            score = (2 * p + h.get("passed", 0)) / (2 + h.get("attempts", 0))
            bids.append((-score, agent))
            emit("bid", f"Confidence {p:.2f} · score {score:.3f}", agent)
    if not bids:
        return finish("no_bids")
    for index, (_, agent) in enumerate(sorted(bids)[:2]):
        emit("reaward" if index else "award", agent)
        try:
            answer = request(
                candidates[agent]["command"],
                "execute",
                agent,
                **abstract,
                payload=task.get("payload"),
                memory=memory,
            )
            artifact = answer["artifact"]
            if (
                not isinstance(artifact, str)
                or not artifact.strip()
                or len(artifact) > 12000
            ):
                raise ValueError("Invalid artifact")
        except (ValueError, KeyError, OSError) as err:
            emit("worker_failed", type(err).__name__, agent)
            store.save(contract + ":" + agent, kind, agent, "adapter", False, None)
            continue
        emit("artifact", artifact, agent)
        for reviewer, spec in agents.items():
            if reviewer == agent or kind not in spec.get("reviews", []):
                continue
            try:
                review = request(
                    spec["command"], "review", reviewer, **abstract, artifact=artifact
                )
                comment = review["comment"]
                if not isinstance(comment, str) or not comment.strip():
                    raise ValueError("Empty review")
                emit("review", comment[:2000], reviewer)
            except (KeyError, OSError, ValueError):
                emit("review_unavailable", "No valid review", reviewer)
        try:
            check = request(
                verifier,
                "verify",
                "verifier",
                **abstract,
                payload=task.get("payload"),
                artifact=artifact,
            )
            passed = check["passed"]
            if type(passed) is not bool:
                raise ValueError("Expected boolean verdict")
        except (KeyError, ValueError, OSError):
            return finish("verification_unavailable", agent)
        store.save(contract + ":" + agent, kind, agent, "adapter", passed, None)
        emit("verdict", "Passed" if passed else "Rejected", "verifier")
        if passed:
            emit(
                "memory",
                f"{kind}: {description} | Accepted by {acceptance}. Worker: {agent}.",
            )
            return finish("accepted", agent, artifact)
    return finish("exhausted")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("config", type=Path)
    p.add_argument("task", type=Path)
    p.add_argument("--broker", choices=["chaski", "kafka"], default="chaski")
    p.add_argument("--room", default="studio")
    args = p.parse_args()
    result = run(
        Team(args.broker, args.room, "langchain"),
        json.loads(args.config.read_text()),
        json.load(sys.stdin)
        if str(args.task) == "-"
        else json.loads(args.task.read_text()),
    )
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "accepted")


if __name__ == "__main__":
    raise SystemExit(main())
