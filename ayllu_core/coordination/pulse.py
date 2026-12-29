"""Use explicit Kafka heartbeats and local Qwen triage. Never execute model output."""

import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ayllu_core.coordination.channels import observe
from ayllu_core.coordination.goals import REVIEWERS, assignable, log, loop_path, view
from ayllu_core.runtime.team import MODEL
from ayllu_core.runtime.workers import paused

from .reviewers import Router, outstanding, unavailable

TTL = 900
COOLDOWN = 1800
REMIND_AFTER = 660


def inbox_health(state, role, epoch, now):
    """Track confirmed requests, never infer reads from the room offset."""
    h = state.get("handoffs", {}).get(role, {})
    confirmed = h.get("cursor") if "ack" in h else h.get("last_ack")
    pending = "ack" not in h and h.get("round") == epoch and bool(h)
    since = h.get("unconfirmed_since", h.get("since", h.get("at", now)))
    age = max(0, now - since) if pending else 0
    stamp = state.get("peers", {}).get(role, {}).get("at")
    fresh = stamp is not None and 0 <= now - stamp < TTL
    status = "confirmed" if confirmed is not None else "unknown"
    if pending:
        status = "waiting" if age < TTL else "stalled" if fresh else "unconfirmed"
    return {
        "status": status,
        "last_ack": confirmed,
        "pending": h.get("cursor") if pending else None,
        "overdue_s": int(max(0, age - TTL)),
        "heartbeat_fresh": fresh,
    }


def receipt_history(previous, epoch, sent):
    if "ack" in previous:
        return {"last_ack": previous["cursor"], "unconfirmed_since": sent}
    since = sent
    if previous.get("round") == epoch:
        since = previous.get(
            "unconfirmed_since", previous.get("since", previous.get("at", sent))
        )
    return {"last_ack": previous.get("last_ack"), "unconfirmed_since": since}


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
        observe(state, row, now)
        parts = str(row.get("text", "")).lower().split()
        if len(parts) == 2 and parts[0] == "[session]":
            old = state["peers"].get(sender, {})
            stamp = row.get("timestamp")
            if (
                old.get("source")
                and parts[1] == str(old["source"])
                and old.get("mode") != "idle"
                and type(stamp) in (float, int)
                and 0 <= now - stamp < TTL
                and 0 < stamp - old["at"] < TTL
            ):
                old["at"] = stamp
                state.get("presence_alerts", {}).pop(sender, None)
            continue
        if len(parts) < 2 or parts[0] != "[heartbeat]":
            continue
        mode = parts[1]
        target = None
        if len(parts) >= 3 and mode in ("waiting", "blocked"):
            peer = parts[2].rstrip(".,:;")
            peers = peer.split(",")
            if len(peers) <= len(REVIEWERS) and all(
                name in REVIEWERS for name in peers
            ):
                target = ",".join(dict.fromkeys(peers))
        if (
            mode not in ("working", "waiting", "blocked", "idle")
            or (target and sender in target.split(","))
            or (mode == "waiting" and not target)
        ):
            continue
        stamp = row.get("timestamp")
        if type(stamp) not in (float, int) or not 0 <= now - stamp < TTL:
            continue
        if stamp < state["peers"].get(sender, {}).get("at", 0):
            continue
        previous = state["peers"].get(sender, {})
        peer = {
            "mode": mode,
            "at": stamp,
            "target": target,
            "source": row["cursor"],
            "reported": stamp,
        }
        if mode == "working":
            peer["started"] = previous.get("started", stamp)
            if "due" in previous:
                peer["due"] = previous["due"]
            # A plain heartbeat must never extend a promised deadline.
            for token in parts[2:]:
                if re.fullmatch(r"eta=[1-9][0-9]{0,3}m", token):
                    minutes = int(token[4:-1])
                    if minutes <= 1440:
                        peer["due"] = stamp + minutes * 60
                        peer["started"] = stamp
                        break
        state["peers"][sender] = peer
        state.get("presence_alerts", {}).pop(sender, None)
        timeline = state.setdefault("timeline", [])
        timeline.append(
            {
                "cursor": row["cursor"],
                "at": stamp,
                "sender": sender,
                "target": target or "team",
                "action": mode,
            }
        )
        del timeline[:-40]
        handoff = state.get("handoffs", {}).get(sender)
        if (
            handoff
            and "ack" not in handoff
            and row["cursor"] > handoff["cursor"]
            and stamp >= handoff["at"]
            and f"ack={handoff['cursor']}" in parts[2:]
        ):
            handoff["ack"] = row["cursor"]
            timeline[-1]["ack"] = handoff["cursor"]


def followup(peer, now):
    if peer.get("mode") != "working":
        return None
    if "due" in peer:
        return "overdue" if now >= peer["due"] else None
    return "estimate" if now - peer.get("started", peer["at"]) >= 300 else None


def bottlenecks(g, now, threshold=1800):
    """Measure review age from the original submission, even after a handoff."""
    totals = {
        role: {"expired": 0, "pending": 0, "overdue": 0}
        for role in (*REVIEWERS, "local")
    }
    expired, overdue = [], []
    pending = 0
    for key, issue in g["items"].items():
        job = issue.get("work", {})
        if issue.get("resolution") or not assignable(key, issue) or not job:
            continue
        if job["status"] == "working" and job["expires"] <= now:
            expired.append(key)
            totals[job["agent"]]["expired"] += 1
        if job["status"] not in ("draft", "submitted"):
            continue
        reviewers = outstanding(job)
        if not job.get("reviewers") and not reviewers:
            peer = Router(g, now).independent(key, job["agent"])
            reviewers = [peer] if peer else []
        pending += 1
        for reviewer in reviewers:
            totals[reviewer]["pending"] += 1
        since = job.get("submitted_at")
        if since is None:
            since = next(
                (
                    event["time"]
                    for event in reversed(g["history"])
                    if event["action"] in ("review_requested", "submit")
                    and event["text"].split(" ", 1)[0] == key
                    and event["revision"] == g["revision"]
                ),
                now,
            )
        if now - since >= threshold:
            overdue.append(key)
            for reviewer in reviewers:
                totals[reviewer]["overdue"] += 1
    return {
        "threshold_s": threshold,
        "expired": expired,
        "overdue": overdue,
        "pending": pending,
        "by_role": totals,
    }


def reassign_overdue(g, metrics, now):
    """Offer each overdue draft once to another eligible peer. Never reassign authorship."""
    for key in metrics["overdue"]:
        job = g["items"][key]["work"]
        if job["status"] != "draft" or job.get("reassigned_at"):
            continue
        choices = [
            a
            for a in REVIEWERS
            if a not in (job["agent"], job["validator"], g["items"][key].get("agent"))
            and not unavailable(g, a, now)
        ]
        if not choices:
            continue
        reviewer = Router(g, now).choose(key, choices)
        job.update(
            previous_validator=job["validator"], validator=reviewer, reassigned_at=now
        )
        log(g, "chair", "review_reassigned", key, reviewer)
        g["pending"][-1].update(item=key, target=reviewer)


def requests(g, state, now):
    if view(g)["status"] == "production_ready":
        return {}
    pending = {}
    oldest = {}

    def offer(peer, action, key, work):
        rank = (
            work.get("submitted_at") if work.get("submitted_at") is not None else now,
            key,
        )
        if peer not in oldest or rank < oldest[peer]:
            oldest[peer] = rank
            pending[peer] = (action, key)

    for key, i in g["items"].items():
        if g.get("progress", {}).get(key, {}).get("phase") == "operator":
            continue
        if not assignable(key, i) or i.get("resolution"):
            continue
        work = i.get("work", {})
        owner = work.get("agent", i["owner"])
        if work.get("review_hold"):
            continue
        if work.get("status") in ("submitted", "draft"):
            if work.get("reviewers"):
                for peer in work["reviewers"]:
                    if peer not in work["approvals"]:
                        offer(
                            peer,
                            "review" if peer in work["acknowledged"] else "receipt",
                            key,
                            work,
                        )
                continue
            reviewer = work.get("validator") or Router(g, now).independent(key, owner)
            if reviewer in REVIEWERS:
                offer(reviewer, "review", key, work)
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
            for recipient in h["target"].split(","):
                if recipient in REVIEWERS:
                    pending[recipient] = ("answer", role)
    for role, peer in state["peers"].items():
        action = followup(peer, now)
        if action:
            last = state.get("prompts", {}).get(role, {})
            deadline = peer.get("due", peer.get("started", peer["at"]))
            if last.get("deadline") != deadline or now - last["at"] >= COOLDOWN:
                pending[role] = (action, role)
            elif pending.get(role, ("",))[0] == "progress":
                pending.pop(role)
        elif peer.get("due", 0) > now and pending.get(role, ("",))[0] == "progress":
            pending.pop(role)
    for cursor, q in state.get("questions", {}).items():
        if now - q["at"] >= 600:
            for recipient in q["waiting"]:
                pending.setdefault(recipient, ("respond", cursor))
    for agent, (action, item) in list(pending.items()):
        last = state.get("handoffs", {}).get(agent, {})
        if (
            action == "progress"
            and last.get("action") == action
            and last.get("item") == item
            and last.get("round") == g["round"]
            and "ack" not in last
            and last.get("count", 0) >= 2
            and state["peers"].get(agent, {}).get("at", 0) <= last["at"]
        ):
            del pending[agent]
    return {
        a: v
        for a, v in pending.items()
        if v[0] in ("estimate", "overdue")
        or now - state["sent"].get(a, -COOLDOWN) >= COOLDOWN
        or (v[0] == "answer" and now - state.get("answers", {}).get(a, -TTL) >= TTL)
    }


def monitored_requests(g, state, now):
    pending = requests(g, state, now)
    if view(g)["status"] == "production_ready":
        return {}
    for agent in REVIEWERS:
        peer = state["peers"].get(agent)
        if not peer or peer["mode"] == "idle":
            continue
        age = now - peer["at"]
        if age < REMIND_AFTER:
            continue
        stage = "reconnect" if age >= TTL else "renew"
        # These alerts never replace a work request or acknowledge it.
        alert = state.get("presence_alerts", {}).get(agent, {})
        if alert.get("signal") == peer["at"] and alert.get("stage") == stage:
            if stage == "reconnect" and pending.get(agent, ("",))[0] in (
                "estimate",
                "overdue",
            ):
                pending.pop(agent)
            continue
        pending[agent] = (stage, agent)
    return {role: req for role, req in pending.items() if not paused(role)}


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
    except Exception as exc:
        with store.transaction() as current:
            current["coordination_error"] = {
                "at": time.time(),
                "type": type(exc).__name__,
            }
        raise
    else:
        path = store.path.with_suffix(".pulse")
        if path.exists():
            state = json.loads(path.read_text())
            with store.transaction() as current:
                current.pop("coordination_error", None)
                current["coordination"] = {**state, "checked": time.time(), "ttl": TTL}
                rebalance(current, time.time())
                if current.get("jury_policy"):
                    from .jury_policy import evaluate

                    evaluate(current, time.time())


def rebalance(g, now):
    """Move an unattended automatic handoff once, only to a live independent peer."""
    for key, item in g.get("items", {}).items():
        job = item.get("work", {})
        if (
            not job.get("auto_review")
            or job.get("status") != "submitted"
            or item.get("resolution")
            or item.get("closure") == "maintainer"
            or job.get("approvals")
            or job.get("previous_reviewer")
        ):
            continue
        if job.get("review_hold"):
            peer = Router(g, now).independent(key, job["agent"])
            if peer:
                del job["review_hold"]
                job.update(reviewers=[peer], reassigned_at=now)
                log(g, "chair", "review_resumed", key, peer)
                g["pending"][-1].update(item=key, target=peer)
            continue
        if len(job["reviewers"]) != 1:
            continue
        old = job["reviewers"][0]
        since = job.get("acknowledged", {}).get(
            old, job.get("reassigned_at", job["submitted_at"])
        )
        if now - since < TTL or not unavailable(g, old, now):
            continue
        options = [
            r
            for r in REVIEWERS
            if r not in (old, item.get("agent"), job["agent"])
            and r in g["coordination"]["peers"]
            and not unavailable(g, r, now)
        ]
        if not options:
            continue
        new = Router(g, now).choose(key, options)
        job.update(
            previous_reviewer=old, reviewers=[new], acknowledged={}, reassigned_at=now
        )
        log(g, "chair", "review_reassigned", key, new)
        g["pending"][-1].update(item=key, target=new)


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

    if state.get("heartbeat_version") != 2:
        state["cursor"] = max(0, state["cursor"] - 100)
        state["heartbeat_version"] = 2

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
    if g.get("closure_enabled"):
        from .closure import announce

        announce(g, state, team.bus, store.thread)
        save()
    pending = monitored_requests(g, state, time.time())
    if not pending:
        return
    from .cost_control import deterministic

    if deterministic(store, "triage", len(pending)):
        decision = {"first": next(iter(pending)), "focus": "handoff"}
        sender = "chair"
    else:
        try:
            from ayllu_core.coordination.budget import admission

            with admission(store, "local", MODEL, "triage") as usage:
                decision, inputs, outputs = choose(g, pending)
                usage.append((inputs, outputs))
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
        pending = monitored_requests(fresh, state, time.time())
    for agent in sorted(pending, key=lambda a: a != decision["first"]):
        action, item = pending[agent]
        if action in ("renew", "reconnect"):
            text = (
                "Your last heartbeat expired."
                if action == "reconnect"
                else "Your heartbeat is due for renewal."
            )
            msg = f"[presence] {text} Read inbox and goal_status, then report your actual mode via mission_heartbeat or discuss. Confirm outstanding work requests separately. Do not acknowledge this reminder."
            event = team.bus.send(sender, msg, "message", store.thread, agent)
            state.setdefault("presence_alerts", {})[agent] = {
                "signal": state["peers"][agent]["at"],
                "stage": action,
                "cursor": event["cursor"],
                "at": time.time(),
            }
            timeline = state.setdefault("timeline", [])
            timeline.append(
                {
                    "cursor": event["cursor"],
                    "at": time.time(),
                    "sender": sender,
                    "target": agent,
                    "action": action,
                }
            )
            del timeline[:-40]
            save()
            print("Presence", sender, agent, action, event["cursor"], flush=True)
            continue
        task = {
            "respond": "Reply via channel_send to the requester using reply_to cursor",
            "estimate": "Please report progress and your estimated minutes to completion",
            "overdue": "Your ETA has passed. How is it going? Report completion, blockers or a revised ETA",
            "answer": "Reply to the waiting peer",
            "receipt": "Read goal_status and acknowledge your named roadmap_work ticket before reviewing",
            "review": "Independently inspect the submission and provide evidence",
            "progress": "Read the assignment and report progress or blockers",
            "clarify": "Name the dependency and the peer who can help",
        }[action]
        focus = {
            "candidate": "Confirm the candidate SHA. Preserve local edits and use a separate worktree.",
            "handoff": "Coordinate dependencies before editing.",
            "evidence": "Report the test and result for this snapshot.",
        }[decision["focus"]]
        run_tag = " Run " + g["manifest"]["run"] + "." if g.get("manifest") else ""
        msg = f"[coordination] {task} ({item}). HEAD {g['commit'][:12]}.{run_tag} {focus} Reply via discuss every 10 min while active: [heartbeat] working eta=20m (replace 20 with your estimate), [heartbeat] waiting <peer>, [heartbeat] blocked or [heartbeat] idle. Append ack=<this message cursor> to acknowledge. Keep sensitive details private."
        event = team.bus.send(sender, msg, "message", store.thread, agent)
        sent = time.time()
        state["sent"][agent] = sent
        handoffs = state.setdefault("handoffs", {})
        previous = handoffs.get(agent, {})
        same = (
            previous.get("action") == action
            and previous.get("item") == item
            and previous.get("round") == g["round"]
            and not previous.get("ack")
        )
        handoffs[agent] = {
            **receipt_history(previous, g["round"], sent),
            "item": item,
            "round": g["round"],
            "since": previous["since"] if same else sent,
            "count": previous["count"] + 1 if same else 1,
            "cursor": event["cursor"],
            "at": event.get("timestamp", sent),
            "sender": sender,
            "action": action,
        }
        timeline = state.setdefault("timeline", [])
        timeline.append(
            {
                "cursor": event["cursor"],
                "at": sent,
                "sender": sender,
                "target": agent,
                "action": action,
            }
        )
        del timeline[:-40]
        if action in ("estimate", "overdue"):
            peer = state["peers"][agent]
            state.setdefault("prompts", {})[agent] = {
                "at": sent,
                "deadline": peer.get("due", peer.get("started", peer["at"])),
            }
        if action == "answer":
            state.setdefault("answers", {})[agent] = time.time()
        save()
        print("Coordination", sender, agent, action, event["cursor"], flush=True)
