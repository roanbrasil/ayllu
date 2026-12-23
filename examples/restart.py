"""Stop a real coordinator after delivery, then resume on both live brokers."""

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ayllu_core.runtime.team import Team


def check(backend):
    room = "restart-" + uuid.uuid4().hex[:10]
    team = Team(backend, room, "langchain")
    with tempfile.TemporaryDirectory() as path:
        folder = Path(path)
        marker = folder / "verifying"
        attempts = folder / "executions"
        config = json.loads(Path("examples/team.json").read_text())
        for agent in config["agents"].values():
            agent["command"] = [
                sys.executable,
                "-c",
                """
import sys,os,json
req=json.load(sys.stdin)
if req["stage"]=="execute":
    with open(sys.argv[1],"a") as f:
        f.write("run\\n")
import subprocess
subprocess.run(sys.argv[2:],input=json.dumps(req).encode(),check=True)
""",
                str(attempts),
                *agent["command"],
            ]
        config["verifier"] = [
            sys.executable,
            "-c",
            """
import sys,os,time,pathlib
flag=pathlib.Path(sys.argv[1])
if not flag.exists():
    flag.touch()
    time.sleep(2)
    sys.exit(1)
os.execvp("ruby",["ruby","examples/verify.rb"])
""",
            str(marker),
        ]
        target = folder / "config.json"
        target.write_text(json.dumps(config))
        cmd = [
            sys.executable,
            "-m",
            "ayllu_core",
            "market",
            str(target),
            "--broker",
            backend,
            "--room",
            room,
        ]
        proc = subprocess.Popen(
            [*cmd, "examples/job.json"], env={**os.environ, "AYLLU_EMBED": "off"}
        )
        try:
            deadline = time.monotonic() + 35
            while not marker.exists():
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Verifier never started")
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        pending = json.loads(subprocess.check_output([*cmd, "--pending"]))
        assert len(pending) == 1
        resume = [*cmd, "--resume", pending[0]["id"]]
        result = json.loads(subprocess.check_output(resume))
        assert result["status"] == "accepted"
        assert result == json.loads(subprocess.check_output(resume))
        assert attempts.read_text() == "run\n"
        assert json.loads(subprocess.check_output([*cmd, "--pending"])) == []
        events = [r["kind"] for r in team.history()]
        for kind in ("award", "artifact", "review", "resumed", "verdict", "closed"):
            assert events.count(kind) == 1, (kind, events)
        print(backend, room, events, flush=True)


if __name__ == "__main__":
    for broker in ("chaski", "kafka"):
        check(broker)
