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

from ayllu_core.cli.doctor import held
from ayllu_core.coordination.goals import REVIEWERS, view
from ayllu_core.coordination.next_steps import next_steps
from ayllu_core.coordination.pulse import TTL, ingest
from ayllu_core.runtime.team import ROOT


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "reconnect"]
    agent: Literal["codex", "gemini", "claude"] | None = None


def events(rows, thread):
    roles = (*REVIEWERS, "chair", "local")
    kinds = {
        "[chat]": "Conversation",
        "[request]": "Question",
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
            }
        )
    return result[-40:]


def install_monitor(app, store, team, port):
    lock = Lock()
    controls = Lock()
    recent = {}
    cache = {}

    @app.get("/monitor")
    def page():
        return FileResponse(ROOT / "web/monitor.html")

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
            agents = {}
            from ayllu_core.coordination.assignments import responsibilities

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
                agents[role] = {
                    "recovery": g.get("reconnect", {}).get(role, {}).get("status"),
                    "responsibilities": responsibilities(g, role),
                    "mode": mode,
                    "at": peer.get("at"),
                    "due": peer.get("due"),
                    "target": peer.get("target"),
                    "pending": None if "ack" in h else h.get("cursor"),
                    "error": bool(g["errors"].get(role)),
                }
            return {
                "plan": next_steps(g),
                "thread": store.thread,
                "room": store.room,
                "commit": g.get("commit", ""),
                "checked": c.get("checked"),
                "online": cache["online"],
                "services": services,
                "error": bool(g.get("coordination_error")),
                "agents": agents,
                "channels": c.get("channels", {}),
                "questions": c.get("questions", {}),
                "events": events(rows, store.thread),
                "ttl": TTL,
                "approvals": len(g["votes"]),
                "blockers": len(view(g)["blockers"]),
                "status": view(g)["status"],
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
                if payload.agent or held(store.path.with_suffix(".watch")):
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
            return {
                "message": f"Request #{event['cursor']} sent. Waiting for a fresh heartbeat.",
                "at": event["timestamp"],
            }
