"""Watch one MCP thread, run locally defined checks and publish a shared roadmap."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ayllu_core.cli.qwen import tool
from ayllu_core.collaboration.listener import valid_thread
from ayllu_core.collaboration.memory import rank_verified
from ayllu_core.collaboration.workspace import git
from ayllu_core.runtime.process import run_group
from ayllu_core.runtime.team import ROOT, STATE


def fingerprint(repo):
    digest = hashlib.sha256(git(repo, "rev-parse", "HEAD").encode())
    # Include index and working tree edits. Never send source text to the broker.
    digest.update(
        subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD"],
            cwd=repo,
        )
    )
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=repo
    )
    for entry in untracked.split(b"\0"):
        if not entry:
            continue
        file = repo / os.fsdecode(entry)
        digest.update(entry + b"\0")
        if file.is_symlink():
            digest.update(os.fsencode(os.readlink(file)))
        elif file.is_file():
            with file.open("rb") as source:
                for block in iter(lambda: source.read(65536), b""):
                    digest.update(block)
    return digest.hexdigest()


def save(path, state):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False))
    temp.replace(path)
    board = path.with_name("ROADMAP.md")
    outline = [
        "# Engineering roadmap",
        "",
        "Last consumed cursor " + str(state["cursor"]),
        "",
        "```text",
        *(line.replace("`", "'") for line in roadmap(state["tasks"])),
        "```",
        "",
    ]
    draft = board.with_suffix(".tmp")
    draft.write_text("\n".join(outline))
    draft.replace(board)


def accept(state, row, thread):
    if row["cursor"] <= state["cursor"]:
        return
    state["cursor"] = row["cursor"]
    if row["thread"] != thread or row["kind"] != "message":
        return
    text = row["text"].strip()
    if text.startswith("[todo] ") and text[7:].strip():
        goal = " ".join(text[7:].split())[:300]
        key = "idea-" + hashlib.sha256(goal.casefold().encode()).hexdigest()[:12]
        if key not in state["tasks"]:
            state["publish"] = True
            state["tasks"][key] = {
                "goal": goal,
                "owner": row["target"],
                "status": "proposed",
            }
    elif text == "[roadmap]":
        state["publish"] = True


def check(repo, job, path, stop=None):
    try:
        with path.open("wb") as log:
            code = run_group(job["check"], repo, log, job.get("timeout", 180), stop)
        return "passed" if code == 0 else "failed"
    except (OSError, subprocess.TimeoutExpired):
        return "blocked"


def roadmap(tasks):
    return [
        f"{key} · {item['status']} · {item['owner']} · {item['goal']}"
        + (" · related: " + item["related"] if item.get("related") else "")
        for key, item in tasks.items()
    ]


async def receive(client, args, store, state):
    for _ in range(10):
        rows = (await tool(client, "inbox", after=state["cursor"]))["result"]
        if not rows:
            break
        for row in rows:
            accept(state, row, args.thread)
        save(store, state)


async def verifying(client, args, store, state, job, key):
    stop = threading.Event()
    work = asyncio.create_task(
        asyncio.to_thread(check, args.repo, job, store.parent / (key + ".log"), stop)
    )
    try:
        while not work.done():
            await asyncio.wait([work], timeout=args.interval)
            if not work.done():
                await receive(client, args, store, state)
    finally:
        # Only a cancelled or failed watcher gets here with a check still running.
        stop.set()
        await work
    return work.result()


async def cycle(client, args, store, state, jobs):
    await receive(client, args, store, state)
    revision = await asyncio.to_thread(fingerprint, args.repo)
    for key in set(state["tasks"]) - set(jobs):
        if not key.startswith("idea-"):
            del state["tasks"][key]
            state["publish"] = True
    for key, job in jobs.items():
        signature = hashlib.sha256(json.dumps(job, sort_keys=True).encode()).hexdigest()
        task = state["tasks"].get(key, {})
        if signature != task.get("signature") or task.get("revision") != revision:
            task = {}
        if task.get("revision") == revision and task.get("status") in (
            "passed",
            "failed",
        ):
            continue
        if task.get("retry", 0) > time.time():
            continue
        result = await verifying(client, args, store, state, job, key)
        if await asyncio.to_thread(fingerprint, args.repo) != revision:
            result = "stale"
        state["tasks"][key] = {
            "goal": job["goal"],
            "owner": job["owner"],
            "status": result,
            "revision": revision,
            "signature": signature,
            "retry": time.time() + 120 if result == "blocked" else 0,
        }
        state["publish"] = True
        save(store, state)
        if result == "stale":
            return
    evidence = [
        dict(task, key=k)
        for k, task in state["tasks"].items()
        if task.get("revision") == revision and task["status"] == "passed"
    ]
    cache_key = hashlib.sha256(
        json.dumps(
            [revision, os.getenv("AYLLU_EMBED", "bge-m3"), evidence], sort_keys=True
        ).encode()
    ).hexdigest()
    for item in state["tasks"].values():
        if item["status"] != "proposed" or item.get("searched") == cache_key:
            continue
        hits = await asyncio.to_thread(
            rank_verified, evidence[:50], item["goal"], [store.parent.name, revision]
        )
        if hits and hits[0]["score"] >= 0.75:
            item["related"] = hits[0]["key"]
        else:
            item.pop("related", None)
        item["searched"] = cache_key
        state["publish"] = True
        save(store, state)
    if state.get("publish"):
        lines = roadmap(state["tasks"])
        for index in range(0, len(lines), 3):
            await tool(
                client,
                "discuss",
                thread=args.thread,
                text=f"[roadmap {revision[:10]}] "
                + "\n".join(lines[index : index + 3]),
            )
        state["publish"] = False
    state["last_poll"] = time.time()
    save(store, state)


async def watch(args, store, jobs):
    state = (
        json.loads(store.read_text()) if store.exists() else {"cursor": 0, "tasks": {}}
    )
    params = StdioServerParameters(
        command=str(ROOT / "ayllu"),
        args=["mcp", "codex", "--broker", "kafka", "--room", args.room],
    )
    delay = 2
    while True:
        try:
            async with (
                stdio_client(params) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()
                while True:
                    await cycle(client, args, store, state, jobs)
                    print("Listening", args.thread, state["cursor"], flush=True)
                    delay = 2
                    if args.once:
                        return
                    await asyncio.sleep(args.interval)
        except Exception as exc:
            if args.once:
                raise
            print("Blocked", type(exc).__name__, "retry in", delay, flush=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 120)


async def supervised(args, store, jobs):
    """Stop a running check and close the MCP transport before exiting."""
    import signal

    task = asyncio.create_task(watch(args, store, jobs))
    loop = asyncio.get_running_loop()
    signals = [signal.SIGTERM]
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:  # Respect nohup.
        signals.append(signal.SIGHUP)
    for number in signals:
        loop.add_signal_handler(number, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        return
    finally:
        for number in signals:
            loop.remove_signal_handler(number)


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True, type=valid_thread)
    parser.add_argument("--room", default="kafka-demo", type=valid_thread)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--supervised", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.repo = Path(git(args.repo, "rev-parse", "--show-toplevel")).resolve()
    if args.plan.resolve().is_relative_to(args.repo) or args.interval < 5:
        parser.error(
            "Keep the trusted plan outside the target repo. Minimum interval is 5 seconds."
        )
    jobs = json.loads(args.plan.read_text())
    if not isinstance(jobs, dict) or not jobs:
        parser.error("Provide a nonempty task map")
    for key, job in jobs.items():
        if (
            not re.fullmatch("[a-z][a-z0-9-]{0,47}", key)
            or key.startswith("idea-")
            or not (
                isinstance(job["check"], list)
                and job["check"]
                and all(isinstance(s, str) for s in job["check"])
                and 0 < len(job["goal"]) <= 300
                and 0 < len(job["owner"]) <= 32
            )
        ):
            parser.error("Invalid task")
    key = hashlib.sha256(
        json.dumps(
            [str(args.repo), args.room, args.thread, os.getenv("KAFKA_BOOTSTRAP")]
        ).encode()
    ).hexdigest()[:20]
    folder = STATE / "loops" / key
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print("State", folder, flush=True)
        asyncio.run(supervised(args, folder / "state.json", jobs))


if __name__ == "__main__":
    main()
