"""Kill the elected owner while a remote adapter is working. Requires both example agents."""

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ayllu_core.coordination.cluster import Cluster, init


def wait(check, seconds=65):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.2)
    raise TimeoutError("Cluster condition not met")


def test(backend, root):
    room = "test-" + uuid.uuid4().hex[:9]
    c = Cluster(backend + "-ayllu-" + room)
    config = json.loads(Path("examples/team.json").read_text())
    config["timeout"] = 30
    marker = root / room
    for spec in config["agents"].values():
        spec["command"] = [
            sys.executable,
            "-c",
            """
import json,sys,time,subprocess
req=json.load(sys.stdin)
if req['stage']=='execute':
    with open(sys.argv[1],'a') as handle:
        handle.write(req['contract']+'\\n')
    time.sleep(2)
subprocess.run(sys.argv[2:],input=json.dumps(req).encode(),check=True)
""",
            str(marker),
            *spec["command"],
        ]
    path = root / (room + ".json")
    path.write_text(json.dumps(config))
    processes = {}
    try:
        for name in ["node", "go", "alpha", "beta"]:
            role = "agent" if name in config["agents"] else "coordinator"
            processes[name] = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "ayllu_core",
                    "fleet",
                    role,
                    name,
                    "--broker",
                    backend,
                    "--room",
                    room,
                    "--config",
                    str(path),
                ],
                env={**os.environ, "AYLLU_EMBED": "off"},
            )
        wait(lambda: len([n for n in c.nodes() if n["live"]]) == 4)
        task = json.loads(Path("examples/job.json").read_text())
        plan = c.submit([dict(task, id="one"), dict(task, id="two", depends=["one"])])
        wait(marker.exists)
        row = next(j for j in c.snapshot()["jobs"] if j["step"] == "one")
        processes[row["owner"]].kill()
        processes[row["owner"]].wait()
        print(backend, room, "killed", row["owner"], flush=True)
        wait(lambda: all(j["status"] == "accepted" for j in c.snapshot()["jobs"]))
        after = next(j for j in c.snapshot()["jobs"] if j["step"] == "one")
        assert after["epoch"] == 2 and after["owner"] != row["owner"]
        assert marker.read_text().splitlines() == list(plan["jobs"].values())
        assert len(c.query("select run from ay_scores where room=%s")) == 2
        print(backend, room, "passed", after["owner"], flush=True)
    finally:
        print(
            [(j["step"], j["status"], j["error"]) for j in c.snapshot()["jobs"]],
            flush=True,
        )
        for proc in processes.values():
            if proc.poll() is None:
                proc.terminate()
            proc.wait()


if __name__ == "__main__":
    init()
    with tempfile.TemporaryDirectory() as folder:
        for backend in ("chaski", "kafka"):
            test(backend, Path(folder))
