"""Preview one assignment, then explicitly approve the exact prompt and model."""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing

from ayllu_core.runtime.team import POLICY, STATE, Team
from ayllu_core.runtime.workers import run


def prepare(event):
    if event["kind"] != "assignment" or event["agent"] != "local":
        raise ValueError("Expected a coordinator assignment")
    agent = event["target"]
    item = json.loads(event["text"])
    if agent not in POLICY or not isinstance(item.get("task"),str) or not item["task"].strip():
        raise ValueError("Invalid assignment")
    tier = item["tier"]
    if tier=="advanced" and os.getenv("AYLLU_ADVANCED")!="1":
        raise ValueError("Advanced tier disabled")
    if tier not in POLICY[agent] or item["model"] != POLICY[agent][tier]:
        raise ValueError("Model does not match local policy")
    return {"id": event["id"], "agent": agent, "model": item["model"], "thread": event["thread"],
                "prompt": "Give a text proposal only. Do not use tools or modify files. Task: "+item["task"]}


def approve(team, job, confirmation, database, execute=run):
    payload = json.dumps(job,sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if not confirmation:
        print(payload)
        print("To send this request once, append --approve",digest)
        return
    if confirmation != digest:
        raise ValueError("Preview mismatch")
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        try:
            db.execute("INSERT INTO sent VALUES (?,?)",(job["id"],digest))
            db.commit()
        except sqlite3.IntegrityError:
            raise ValueError("Already attempted. Review the thread before creating another assignment.") from None
    return execute(team,job["agent"],job["model"],job["prompt"],job["thread"])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("id",nargs="?")
    parser.add_argument("--broker",choices=["chaski","kafka"],default="chaski")
    parser.add_argument("--room",default="studio")
    parser.add_argument("--approve")
    args=parser.parse_args()
    team=Team(args.broker,args.room,"langchain")
    events=[e for e in team.history() if e["kind"]=="assignment"]
    if not args.id:
        for e in events:
            print(json.dumps([e["id"],e["target"],e["thread"]]))
    else:
        matches=[e for e in events if e["id"]==args.id]
        if len(matches)!=1:
            parser.error("Expected one assignment ID")
        approve(team,prepare(matches[0]),args.approve,STATE/"dispatch.db")


if __name__ == "__main__":
    main()
