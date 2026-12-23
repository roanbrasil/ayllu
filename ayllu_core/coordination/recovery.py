"""Local single-host recovery journal. Broker messages are never recovery inputs."""

import fcntl
import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from threading import RLock

from ayllu_core.runtime.team import STATE


class RecoveryRequired(RuntimeError):
    pass


class Journal:
    def __init__(self, scope, root=STATE):
        self.scope = scope
        self.root = root
        self.path = root / "contracts.db"
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS contracts(
                id TEXT PRIMARY KEY, scope TEXT, policy TEXT, status TEXT,
                data TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def pending(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT id, status, updated FROM contracts
                WHERE scope=? AND status!='closed' ORDER BY updated DESC,id""",
                (self.scope,),
            )
            return [dict(row) for row in rows]

    @contextmanager
    def open(self, job, config, task=None):
        if not re.fullmatch("job-[a-f0-9]{32}", job):
            raise ValueError("Invalid contract ID")
        policy = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        # Keep the same lock inode for all processes, even after a restart.
        with (self.root / (job + ".lock")).open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RecoveryRequired("Contract already running") from None
            with closing(sqlite3.connect(self.path)) as db:
                if task is not None:
                    data = {"task": task, "effects": {}}
                    db.execute(
                        "INSERT INTO contracts(id,scope,policy,status,data) VALUES(?,?,?,?,?)",
                        (job, self.scope, policy, "started", json.dumps(data)),
                    )
                    db.commit()
                else:
                    row = db.execute(
                        "SELECT data FROM contracts WHERE id=? AND scope=? AND policy=?",
                        (job, self.scope, policy),
                    ).fetchone()
                    if not row:
                        raise ValueError(
                            "Unknown contract or changed room or configuration"
                        )
                    data = json.loads(row[0])
            yield Checkpoint(self.path, job, data)


class Checkpoint:
    def __init__(self, path, job, data):
        self.path, self.job, self.data = path, job, data
        self.mutex = RLock()

    def save(self, status, **changes):
        with self.mutex:
            self.data.update(changes)
            with closing(sqlite3.connect(self.path)) as db:
                db.execute(
                    "UPDATE contracts SET status=?,data=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                    (status, json.dumps(self.data), self.job),
                )
                db.commit()

    def once(self, key, callback):
        with self.mutex:
            if key in self.data["effects"]:
                return self.data["effects"][key]
            value = callback()
            self.data["effects"][key] = value
            self.save("running")
            return value

    def execute(self, agent, callback):
        data = self.data
        if data.get("inflight"):
            raise RecoveryRequired(
                "Execution outcome unknown. Reconcile before resuming."
            )
        if agent not in data.get("executions", {}):
            self.save("executing", inflight=agent)
            try:
                result = {"reply": callback()}
            except (ValueError, KeyError, OSError) as error:
                result = {"failed": type(error).__name__}
            self.settle(agent, result)
        result = data["executions"][agent]
        if "failed" in result:
            raise ValueError(result["failed"])
        return result["reply"]

    def settle(self, agent, result):
        if self.data.get("inflight") != agent:
            raise ValueError("No unresolved execution for that agent")
        self.data.setdefault("executions", {})[agent] = result
        self.save("delivered", inflight=None)
