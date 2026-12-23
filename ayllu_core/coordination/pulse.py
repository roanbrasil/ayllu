"""Use explicit Kafka heartbeats and local Qwen triage. Never execute model output."""

import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ayllu_core.coordination.goals import REVIEWERS, loop_path, view
from ayllu_core.runtime.team import MODEL

TTL = 900
COOLDOWN = 1800


def ingest(state, rows, thread, now):
    for row in rows:
        if row["cursor"] <= state["cursor"]:
            continue
        state["cursor"] = row["cursor"]
        sender = row.get("agent")
        if (
            sender not in REVIEWERS
            or row.get("thread") != thread
            or row.get("kind") != "message"
        ):
            continue
        parts = str(row.get("text", "")).lower().split()
        if len(parts) not in (2, 3) or parts[0] != "[heartbeat]":
            continue
        mode = parts[1]
        target = parts[2] if len(parts) == 3 else None
        if (
            mode not in ("working", "waiting", "blocked", "idle")
            or (target and (target not in REVIEWERS or target == sender))
            or (mode == "waiting" and not target)
        ):
            continue
        stamp = row.get("timestamp")
        if type(stamp) not in (float, int) or not 0 <= now - stamp < TTL:
            continue
        if stamp < state["peers"].get(sender, {}).get("at", 0):
            continue
        state["peers"][sender] = {"mode": mode, "at": stamp, "target": target}


def requests(g, state, now):
    if view(g)["status"] == "production_ready":
        return {}
    pending = {}
    for key, i in g["items"].items():
        if not key.startswith("idea-") or i.get("resolution"):
            continue
        work = i.get("work", {})
        owner = work.get("agent", i["owner"])
        if work.get("status") in ("submitted", "draft"):
            reviewer = work.get("validator") or next(
                (a for a in REVIEWERS if a != owner), None
            )
            if reviewer in REVIEWERS:
                pending[reviewer] = ("review", key)
        elif (
            owner in REVIEWERS
            and work.get("status") != "reviewed"
            and work.get("expires", 0) <= now
        ):
            h = state["peers"].get(owner)
            if not h or now - h["at"] >= TTL or h["mode"] == "idle":
                pending.setdefault(owner, ("progress", key))
            elif h["mode"] == "blocked" and not h["target"]:
                pending.setdefault(owner, ("clarify", key))
    for role, h in state["peers"].items():
        if now - h["at"] < TTL and h["mode"] in ("waiting", "blocked") and h["target"]:
            pending[h["target"]] = ("answer", role)
    return {
        a: v
        for a, v in pending.items()
        if now - state["sent"].get(a, -COOLDOWN) >= COOLDOWN
        or (v[0] == "answer" and now - state.get("answers", {}).get(a, -TTL) >= TTL)
    }


def prioritize(g, pending):
    host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    url = urlsplit(host)
    if (
        url.scheme != "http"
        or url.hostname not in ("127.0.0.1", "localhost", "::1")
        or not MODEL.startswith("qwen")
    ):
        raise ValueError("Local Qwen required")
    choices = list(pending)
    schema = {
        "type": "object",
        "properties": {
            "first": {"type": "string", "enum": choices},
            "focus": {"type": "string", "enum": ["handoff", "evidence", "candidate"]},
        },
        "required": ["first", "focus"],
    }
    context = {
        "clean": g["clean"],
        "live": g["live"],
        "checks": list(g["checks"].values()),
        "waiting": pending,
    }
    prompt = (
        "Coordinate the mission. Pick the first recipient. Prioritize unanswered requests, then peer reviews. Choose handoff for dependencies, candidate for dirty checkouts, evidence for missing tests. JSON only. "
        + json.dumps(context)
    )
    r = (
        httpx.post(
            host.rstrip("/") + "/api/generate",
            json={
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "format": schema,
                "think": False,
                "options": {"temperature": 0, "num_predict": 90},
            },
            timeout=120,
            trust_env=False,
        )
        .raise_for_status()
        .json()
    )
    decision = json.loads(r["response"])
    if decision["first"] not in pending or decision["focus"] not in (
        "handoff",
        "evidence",
        "candidate",
    ):
        raise ValueError("Invalid routing decision")
    return decision, r["prompt_eval_count"], r["eval_count"]


def coordinate(store, team, choose=prioritize):
    try:
        coordinate_once(store, team, choose)
    finally:
        path = store.path.with_suffix(".pulse")
        if path.exists():
            state = json.loads(path.read_text())
            with store.transaction() as current:
                current["coordination"] = {**state, "checked": time.time(), "ttl": TTL}


def coordinate_once(store, team, choose):
    path = store.path.with_suffix(".pulse")
    with store.transaction() as g:
        src = loop_path(Path(g["project"]), store.room, store.thread)
        cursor = json.loads(src.read_text()).get("cursor", 0) if src.exists() else 0
    state = (
        json.loads(path.read_text())
        if path.exists()
        else {"cursor": max(0, cursor - 100), "peers": {}, "sent": {}}
    )

    def save():
        tmp = path.with_suffix(".pulse.tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(path)

    for _ in range(5):
        rows = team.bus.read(state["cursor"])
        ingest(state, rows, store.thread, time.time())
        save()
        if len(rows) < 100:
            break
    pending = requests(g, state, time.time())
    if not pending:
        return
    try:
        decision, inputs, outputs = choose(g, pending)
    except (ValueError, KeyError, TypeError, httpx.HTTPError):
        decision = {"first": next(iter(pending)), "focus": "handoff"}
        sender = "chair"
    else:
        sender = "local"
        team.record("local", MODEL, inputs, outputs, store.thread, "triage")
    state["decision"] = {**decision, "sender": sender, "at": time.time()}
    save()
    with store.transaction() as fresh:
        if fresh["signature"] != g["signature"] or fresh["round"] != g["round"]:
            return
        pending = requests(fresh, state, time.time())
    for agent in sorted(pending, key=lambda a: a != decision["first"]):
        action, item = pending[agent]
        task = {
            "answer": "Reply to the waiting peer",
            "review": "Independently inspect the draft",
            "progress": "Read the assignment and report progress or blockers",
            "clarify": "Name the dependency and the peer who can help",
        }[action]
        focus = {
            "candidate": "Confirm the candidate SHA. Preserve local edits and use a separate worktree.",
            "handoff": "Coordinate dependencies before editing.",
            "evidence": "Report the test and result for this snapshot.",
        }[decision["focus"]]
        msg = f"[coordination] {task} ({item}). HEAD {g['commit'][:12]}. {focus} Reply via discuss every 10 min while active: [heartbeat] working, [heartbeat] waiting <peer>, [heartbeat] blocked or [heartbeat] idle. Keep sensitive details private."
        event = team.bus.send(sender, msg, "message", store.thread, agent)
        state["sent"][agent] = time.time()
        if action == "answer":
            state.setdefault("answers", {})[agent] = time.time()
        save()
        print("Coordination", sender, agent, action, event["cursor"], flush=True)
