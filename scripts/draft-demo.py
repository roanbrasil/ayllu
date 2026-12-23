"""Exercise the draft lifecycle in a temporary Git repository without a broker."""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from ayllu_core.cli.execute import generate, run_job, validate
from ayllu_core.cli.loop import fingerprint
from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goal_worker import capacity
from ayllu_core.coordination.goals import Goals, create, loop_path


def fixture(route, prompt):
    return json.dumps({"old": "1", "new": "2"}), route["model"], []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qwen", action="store_true")
    args = parser.parse_args()
    if args.qwen and not capacity():
        parser.error("Start Ollama with the configured Qwen model available")
    with tempfile.TemporaryDirectory(prefix="ayllu-demo-") as d:
        root = Path(d)
        repo = root / "sample"
        repo.mkdir()
        git(repo, "init", "-q")
        file = repo / "sample.py"
        file.write_text("count = 1\n")
        git(repo, "add", "sample.py")
        git(
            repo,
            "-c",
            "user.name=Ayllu Example",
            "-c",
            "user.email=example@example.org",
            "commit",
            "-qm",
            "Example",
        )
        base = git(repo, "rev-parse", "HEAD")
        store = Goals("demo", "draft", root)
        path = loop_path(repo, "demo", "draft")
        path.parent.mkdir(parents=True, exist_ok=False)
        job = {
            "owner": "codex",
            "goal": "Update documentation example. Replace the character 1 with 2. Return a raw JSON object only.",
            "file": "sample.py",
            "timeout": 10,
            "check": [
                sys.executable,
                "-I",
                "-c",
                "from pathlib import Path; assert Path('sample.py').read_text() == 'count = 2\\n'",
            ],
        }
        try:
            path.write_text(
                json.dumps(
                    {
                        "last_poll": time.time(),
                        "tasks": {
                            "baseline": {
                                "revision": fingerprint(repo),
                                "status": "passed",
                            },
                            "idea-example": {
                                "owner": "codex",
                                "goal": "Update example",
                            },
                        },
                    }
                )
            )
            with store.transaction(
                create(repo, "draft", "Test a proposal", ["Check the example"])
            ):
                pass
            validate({"base": base, "jobs": {"idea-example": job}})
            status = run_job(
                store,
                repo,
                base,
                "idea-example",
                job,
                local=True,
                provider=generate if args.qwen else fixture,
            )
            with store.transaction() as g:
                result = next(iter(g["executions"].values()))
                print(
                    json.dumps(
                        {
                            "provider": "qwen" if args.qwen else "fixture",
                            "status": status,
                            "check": result.get("check"),
                            "usage": result.get("usage"),
                            "review_requested": any(
                                e["action"] == "review_requested" for e in g["pending"]
                            ),
                            "original_unchanged": file.read_text() == "count = 1\n",
                        },
                        indent=2,
                    )
                )
                if (
                    status != "draft"
                    or file.read_text() != "count = 1\n"
                    or not any(e["action"] == "review_requested" for e in g["pending"])
                ):
                    raise SystemExit(1)
        finally:
            path.unlink(missing_ok=True)
            path.parent.rmdir()


if __name__ == "__main__":
    main()
