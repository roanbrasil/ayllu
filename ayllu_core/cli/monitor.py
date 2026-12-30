"""Local-only mission map. Never return prompts, task bodies or credentials."""

import json
import subprocess
import sys
import time
from threading import Lock, Thread
from typing import Literal

from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from ayllu_core.cli.context import directory, profiles
from ayllu_core.cli.doctor import held
from ayllu_core.coordination.budget import status as budget_status
from ayllu_core.coordination.goals import REVIEWERS, view
from ayllu_core.coordination.next_steps import next_steps
from ayllu_core.coordination.providers import recovery_block
from ayllu_core.coordination.pulse import TTL, ingest
from ayllu_core.coordination.token_dashboard import report as token_report
from ayllu_core.runtime.team import ROOT


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "reconnect"]
    agent: Literal["codex", "gemini", "claude"] | None = None


def explain(text):
    parts = text.split()
    tag = parts[0] if parts else ""
    if tag == "[heartbeat]":
        mode = parts[1] if len(parts) > 1 else ""
        peer = parts[2] if len(parts) > 2 else ""
        target = ", ".join(a.capitalize() for a in peer.split(",") if a in REVIEWERS)
        if mode == "working":
            eta = next(
                (
                    s[4:-1]
                    for s in parts
                    if s.startswith("eta=")
                    and s.endswith("m")
                    and s[4:-1].isdigit()
                    and len(s) < 10
                ),
                None,
            )
            return (
                "Working. Estimated time remaining at check-in: " + eta + " min."
                if eta
                else "Work is in progress. No estimate reported."
            )
        if mode in ("waiting", "blocked"):
            return (
                ("Waiting for " if mode == "waiting" else "Blocked. Needs input from ")
                + target
                + "."
                if target
                else "Waiting for help. No peer named."
            )
        return (
            "Available for work."
            if mode == "idle"
            else "Reported presence to the coordinator."
        )
    if tag == "[intervention]":
        if "heartbeat expired" in text:
            return "An agent missed its check-in. A fresh signal is needed."
        if "Candidate checkout" in text:
            return "The release copy changed or is unavailable. Verify the commit before approval."
        if "differs from proposed" in text:
            return "Agents are reviewing different commits. Agree on one version."
        if "Circular wait" in text:
            return (
                "Reviewers are waiting on each other. Share available evidence first."
            )
    if tag.startswith("[reply="):
        return "Responded to an earlier question."
    return {
        "[session]": "MCP responded. Presence renewed. The task ETA is unchanged.",
        "[request]": "Asked for a reply. Each recipient answers separately.",
        "[chat]": "Shared a short update with the selected peers.",
        "[reconnect]": "Requested a new signal. Delivery alone does not confirm recovery.",
        "[presence]": "The last check-in expired. A new one was requested."
        if "expired" in text
        else "Asked for a check-in before the current one expires.",
        "[operations]": "Reported automated checks for independent review.",
        "[coordination]": "Requested a progress update or a handoff.",
        "[intervention]": "The coordinator flagged a problem that needs attention.",
        "[recovery]": "A recovery session reported back. Check the next heartbeat for availability.",
    }.get(tag, "Shared an update. Open Activity to read the message.")


def events(rows, thread):
    roles = (*REVIEWERS, "chair", "local")
    kinds = {
        "[recovery]": "MCP connection check",
        "[chat]": "Conversation",
        "[request]": "Question",
        "[session]": "Session renewal",
        "[heartbeat]": "Heartbeat",
        "[coordination]": "Assignment",
        "[presence]": "Presence check",
        "[operations]": "Check results",
        "[intervention]": "Intervention",
        "[reconnect]": "Reconnect request",
    }
    result = []
    for r in rows:
        if (
            r.get("thread") != thread
            or r.get("kind") != "message"
            or r.get("agent") not in roles
        ):
            continue
        text = str(r.get("text", ""))
        if text.startswith("[roadmap "):
            continue
        target = r.get("target", "all")
        if target not in (*roles, "all"):
            continue
        label = kinds.get(text.partition(" ")[0], "Message")
        if text.startswith("[reply="):
            label = "Answer"
        result.append(
            {
                "cursor": r["cursor"],
                "at": r["timestamp"],
                "sender": r["agent"],
                "target": target,
                "action": label,
                "description": explain(text),
            }
        )
    return result[-40:]


def install_monitor(app, store, team, port, reconnect_clients=()):
    lock = Lock()
    controls = Lock()
    recent = {}
    cache = {}

    @app.get("/monitor")
    def page():
        return FileResponse(ROOT / "web/monitor.html")

    @app.get("/monitor/jury-lab")
    def jury_lab():
        from ayllu_core.evaluation.jury_quality import run

        try:
            result = run(ROOT / "examples/lab/grid-113")
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise HTTPException(503, "Archived jury unavailable") from exc
        result["shadow"].pop("decisions")
        return result

    def mission():
        if not store.path.exists():
            raise HTTPException(409, "Create a mission in Goals first.")
        return json.loads(store.path.read_text())

    @app.get("/monitor/state")
    def state():
        with lock:
            g = mission()
            c = g.get("coordination") or {"cursor": 0, "peers": {}, "sent": {}}
            now = time.time()
            if now - cache.get("read", 0) >= 4:
                try:
                    cursor = max(cache.get("cursor", 0), c["cursor"])
                    rows = team.bus.read(max(0, cursor - 65))
                    cache.update(
                        rows=rows,
                        online=True,
                        cursor=rows[-1]["cursor"] if rows else cursor,
                    )
                except Exception:  # noqa: BLE001 - keep last known events, never expose provider errors
                    cache["online"] = False
                cache["read"] = now
            rows = cache.get("rows", [])
            if rows:
                ingest(c, rows, store.thread, now)
            services = {
                name: held(store.path.with_suffix("." + name))
                for name in ("guardian", "watch", "monitor")
            }
            from ayllu_core.coordination.supervisor import snapshot as supervision

            if held(store.path.with_suffix(".recovery")):
                services.update(guardian=True, watch=True)
            agents = {}
            from ayllu_core.coordination import shared_probe
            from ayllu_core.coordination.assignments import responsibilities
            from ayllu_core.coordination.providers import COOLDOWNS, local_lock
            from ayllu_core.coordination.reconnect_scope import access

            for role in REVIEWERS:
                peer = c.get("peers", {}).get(role, {})
                h = c.get("handoffs", {}).get(role, {})
                age = now - peer.get("at", 0)
                mode = (
                    peer.get("mode")
                    if 0 <= age < TTL
                    else "expired"
                    if peer
                    else "unknown"
                )
                provider = g.get("client_access", {}).get(role, {})
                shared_error, shared_until = shared_probe.exchange(
                    shared_probe.account(g, role), now
                )
                issue = (
                    local_lock(provider, now) or shared_error or g["errors"].get(role)
                )
                capability = access(g, role)
                recovery = g.get("reconnect", {}).get(role, {}).get("status")
                if capability == "stale" or recovery in (
                    "signal_received",
                    "review_received",
                    "scoped_confirmed",
                ):
                    recovery = capability
                agents[role] = {
                    "can_reconnect": role in reconnect_clients
                    and store.room == "kafka-demo",
                    "recovery": recovery,
                    "work_access": capability,
                    "required_scope": g.get("reconnect", {})
                    .get(role, {})
                    .get("required"),
                    "responsibilities": responsibilities(g, role),
                    "mode": mode,
                    "at": peer.get("at"),
                    "reported": peer.get("reported"),
                    "due": peer.get("due"),
                    "target": peer.get("target"),
                    "pending": None if "ack" in h else h.get("cursor"),
                    "error": bool(issue),
                    "review_error": issue if issue in COOLDOWNS else None,
                    "shared_cooldown": bool(shared_error),
                    "reset_at": provider.get("reset_at"),
                    "retry_after_s": max(
                        0,
                        int(
                            max(
                                provider.get("until", 0),
                                provider.get("probe_until", 0),
                                shared_until,
                            )
                            - now
                        ),
                    ),
                }
            from ayllu_core.coordination.provenance import independent

            snapshot = view(g)
            roles = snapshot["reviewers"]
            valid = independent(g)
            return {
                "quality": {
                    "checks": len(g["checks"]),
                    "passed": sum(x == "passed" for x in g["checks"].values()),
                    "reviews": sum(
                        r in g["recommendations"]
                        and not g["recommendations"][r].get("generated")
                        for r in roles
                    ),
                    "identity_conflict": not valid,
                    "seats": roles,
                },
                "plan": next_steps(g),
                "context": profiles(directory(store.room, "kafka")).get(
                    store.thread, {}
                ),
                "thread": store.thread,
                "room": store.room,
                "assistance": list(g.get("assistance", {}).values()),
                "budget": budget_status(g),
                "token_report": token_report(g),
                "candidate_issue": snapshot["candidate_issue"],
                "development_commit": g.get("development_commit"),
                "commit": g.get("commit", ""),
                "checked": c.get("checked"),
                "triage": {
                    key: c.get("decision", {}).get(key)
                    for key in ("first", "focus", "at", "sender")
                },
                "online": cache["online"],
                "services": services,
                "supervisor": supervision(store.path, now, g),
                "error": bool(g.get("coordination_error")),
                "agents": agents,
                "channels": c.get("channels", {}),
                "questions": c.get("questions", {}),
                "events": events(rows, store.thread),
                "ttl": TTL,
                "approvals": sum(r in g["votes"] for r in roles) if valid else 0,
                "blockers": len(snapshot["blockers"]),
                "status": snapshot["status"],
            }

    @app.post("/monitor/control")
    def control(
        payload: Control,
        origin: str = Header(default=""),
        x_ayllu: str = Header(default=""),
    ):
        if (
            origin
            not in {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")}
            or x_ayllu != "monitor"
        ):
            raise HTTPException(403, "Local Mission Control only")
        with controls:
            g = mission()
            if view(g)["status"] == "production_ready":
                raise HTTPException(409, "Mission complete.")
            key = payload.agent or "watch"
            if time.monotonic() - recent.get(key, -60) < 60:
                raise HTTPException(
                    429, "Wait one minute before repeating this request."
                )
            if payload.action == "start":
                if (
                    payload.agent
                    or held(store.path.with_suffix(".watch"))
                    or held(store.path.with_suffix(".recovery"))
                ):
                    raise HTTPException(
                        409, "Monitor already running or invalid target."
                    )
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "ayllu_core",
                        "watch-mission",
                        "--room",
                        store.room,
                        "--thread",
                        store.thread,
                        "--qwen",
                    ],
                    cwd=ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                Thread(target=process.wait, daemon=True).start()
                recent[key] = time.monotonic()
                return {
                    "message": "Monitor start requested. Waiting for the worker lock."
                }
            if not payload.agent:
                raise HTTPException(422, "Choose a reviewer.")
            try:
                event = team.bus.send(
                    "chair",
                    "[reconnect] Please resume this mission, read inbox and goal_status, and send your actual status using mission_heartbeat. Keep outstanding work and approvals unchanged.",
                    "message",
                    store.thread,
                    payload.agent,
                )
            except Exception as exc:
                raise HTTPException(
                    503, "Delivery unconfirmed. Check Kafka before retrying."
                ) from exc
            recent[key] = time.monotonic()
            if payload.agent in reconnect_clients and store.room == "kafka-demo":
                from ayllu_core.cli.reconnect import finish, reserve

                now = time.time()
                with store.transaction() as current:
                    state = current.get("coordination", {})
                    launch = reserve(current, payload.agent, now, manual=True)
                    cursor = state.get("cursor", 0)
                    error = recovery_block(current, payload.agent, now)
                    expired = (
                        now - state.get("peers", {}).get(payload.agent, {}).get("at", 0)
                        >= TTL
                    )
                if launch:
                    Thread(
                        target=finish,
                        args=(store, payload.agent, now, cursor),
                        daemon=True,
                    ).start()
                    msg = "Checking MCP. Resume the worker separately to restore its heartbeat."
                elif error:
                    msg = {
                        "paused": "Client paused by operator.",
                        "QuotaExhausted": "Provider quota exhausted. Wait for the cooldown.",
                        "RateLimited": "Rate limited. Wait for the cooldown.",
                        "ReconnectTimeout": "Client timed out. Wait for the cooldown.",
                        "ProviderUnavailable": "Provider or model unavailable. Wait for the cooldown.",
                        "FileNotFoundError": "Client missing. Check the Guardian PATH.",
                    }.get(error, "Client blocked. Check login and tool permissions.")
                elif expired:
                    msg = "No new client launched. Check watcher freshness and the last recovery attempt."
                else:
                    msg = "Recent signal on record. Requested an update without starting a second client."
                return {"message": msg, "at": event["timestamp"]}
            return {
                "message": f"Request #{event['cursor']} sent. Waiting for a fresh heartbeat.",
                "at": event["timestamp"],
            }
