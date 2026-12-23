"""Local display metadata and operator-approved validation plans."""

import json
import os
import tempfile
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.operations import load_plan
from ayllu_core.runtime.team import STATE


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    thread: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    title: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=220)
    roles: dict[Literal["local", "codex", "gemini", "claude"], str] = Field(
        default_factory=dict
    )


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    catalog: str
    checks: list[str] = Field(min_length=1, max_length=12)


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, path)


def directory(room, backend, root=STATE):
    return (
        Path(root)
        / "contexts"
        / (digest([backend, room, os.getenv("KAFKA_BOOTSTRAP")]) + ".json")
    )


def profiles(path):
    return json.loads(path.read_text()) if path.exists() else {}


def install_context(app, args, project=None, root=STATE):
    path = directory(args.room, args.broker, root)
    lock = Lock()

    def authorize(origin, header):
        if header != "context" or origin not in {
            f"http://{host}:{args.port}" for host in ("localhost", "127.0.0.1")
        }:
            raise HTTPException(403, "Local Mission Control only")

    @app.post("/context")
    def update(
        data: Context,
        origin: str = Header(default=""),
        x_ayllu: str = Header(default=""),
    ):
        authorize(origin, x_ayllu)
        if any(not role or len(role) > 40 for role in data.roles.values()):
            raise HTTPException(422, "Use a short role title")
        with lock:
            current = profiles(path)
            current[data.thread] = data.model_dump(exclude={"thread"})
            save(path, current)
        return {"saved": True}

    def catalog():
        if not project or not args.operations_plan or not args.candidate_repo:
            return None
        return load_plan(args.operations_plan, args.candidate_repo, project)

    def destination(plan):
        return (
            Path(root)
            / "plans"
            / (digest([args.room, args.thread, str(project), plan]) + ".json")
        )

    @app.get("/goal/catalog")
    def details():
        plan = catalog()
        if not plan:
            return {"jobs": {}}
        return {
            "catalog": digest(plan),
            "base": plan["base"],
            "jobs": {name: j["reviewer"] for name, j in plan["jobs"].items()},
        }

    @app.post("/goal/catalog")
    def register(
        data: Selection,
        origin: str = Header(default=""),
        x_ayllu: str = Header(default=""),
    ):
        authorize(origin, x_ayllu)
        plan = catalog()
        if not plan or digest(plan) != data.catalog:
            raise HTTPException(409, "Check catalog changed. Reload the page.")
        if (
            len(set(data.checks)) != len(data.checks)
            or not set(data.checks) <= plan["jobs"].keys()
        ):
            raise HTTPException(422, "Select available checks only")
        selected = {
            "base": plan["base"],
            "jobs": {key: plan["jobs"][key] for key in data.checks},
        }
        target = destination(selected)
        save(target, selected)
        return {
            "path": str(target),
            "candidate": str(Path(args.candidate_repo).resolve()),
            "count": len(data.checks),
        }
