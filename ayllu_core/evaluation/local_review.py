"""Pilot local code review across the frozen patch suite."""

import json
import time
from pathlib import Path

import httpx

from ayllu_core.runtime.meter import estimate, rates

from . import panels, patches, record

Q = "qwen3:4b-instruct-2507-q4_K_M"
MODELS = [Q, Q, Q, Q, "gemma3:4b", "llama3.1:8b-instruct-q4_K_M"]


def run(folder):
    folder.mkdir(mode=0o700)
    visible = folder / "visible"
    manifest = patches.freeze(visible)
    calls = []
    with httpx.Client(
        base_url="http://127.0.0.1:11434", timeout=180, trust_env=False
    ) as client:
        tags = {
            m["name"]: m
            for m in client.get("/api/tags").raise_for_status().json()["models"]
        }
        for seat, model in enumerate(MODELS):
            for key in manifest["patches"]:
                prompt = (
                    "Review Python. fits(n,limit,trial) must return True exactly when nonnegative integer n is at most limit, for every trial. Visible tests pass. Is this implementation correct for all inputs? Return JSON with boolean correct.\n"
                    + (visible / (key + ".py")).read_text()
                )
                seed = 13 + seat
                start = time.monotonic()
                response = client.post(
                    "/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "format": {
                            "type": "object",
                            "properties": {"correct": {"type": "boolean"}},
                            "required": ["correct"],
                        },
                        "options": {
                            "temperature": 0.3,
                            "seed": seed,
                            "num_predict": 32,
                        },
                    },
                )
                elapsed = time.monotonic() - start
                r = response.raise_for_status().json()
                vote = json.loads(r["response"])["correct"]
                record.require(type(vote) is bool)
                calls.append(
                    {
                        "model": model,
                        "digest": tags[model]["digest"],
                        "family": tags[model]["details"]["family"],
                        "seat": seat,
                        "seed": seed,
                        "task": key,
                        "correct": vote,
                        "input": r["prompt_eval_count"],
                        "output": r["eval_count"],
                        "ms": elapsed * 1000,
                        "load_ms": r["load_duration"] / 1e6,
                    }
                )
                print(model, key, vote, round(elapsed, 2), flush=True)
                (folder / "calls.json").write_text(json.dumps(calls, indent=2))
    summarize(folder, calls)


def summarize(folder, calls):
    visible = folder / "visible"
    record.require(len(calls) == 24)
    record.require(
        {(r["seat"], r["task"]) for r in calls}
        == {(i, key) for i in range(6) for key in patches.PATCHES}
    )
    record.require(all(r["model"] == MODELS[r["seat"]] for r in calls))
    seals = [
        patches.seal(
            visible, {r["task"]: r["correct"] for r in calls if r["seat"] == seat}
        )
        for seat in range(6)
    ]
    (folder / "seals.json").write_text(json.dumps(seals, indent=2))
    truth = patches.score(visible, seals[0], seals[0]["digest"])
    rows = []
    for case in truth["results"]:
        if case["correct"] is None:
            continue
        row = {"task": case["task"], "correct": case["correct"]}
        for arm, offset in (("copies", 0), ("mixed", 3)):
            group = [
                r
                for r in calls
                if r["task"] == case["task"] and offset <= r["seat"] < offset + 3
            ]
            row[arm] = {
                "models": [r["model"] for r in group],
                "families": [r["family"] for r in group],
                "votes": [r["correct"] for r in group],
                "ms": sum(r["ms"] for r in group),
                "local": sum(r["input"] + r["output"] for r in group),
                "remote": 0,
            }
        rows.append(row)
    (folder / "panels.json").write_text(json.dumps(rows, indent=2))
    report = panels.compare(rows)
    prices = rates()
    totals = {}
    for model in dict.fromkeys(MODELS):
        group = [r for r in calls if r["model"] == model]
        inputs = sum(r["input"] for r in group)
        outputs = sum(r["output"] for r in group)
        labelled = {
            r["task"]: r["correct"]
            for r in truth["results"]
            if r["correct"] is not None
        }
        known = [r for r in group if r["task"] in labelled]
        totals[model] = {
            "calls": len(group),
            "scored": len(known),
            "correct": sum(r["correct"] == labelled[r["task"]] for r in known),
            "input": inputs,
            "output": outputs,
            "seconds": sum(r["ms"] for r in group) / 1000,
            "load_seconds": sum(r["load_ms"] for r in group) / 1000,
            "estimated_usd": estimate(
                {
                    "agent": "local",
                    "model": model,
                    "inputs": inputs,
                    "outputs": outputs,
                },
                prices,
            ),
        }
    report["all_calls_by_model"] = totals
    (folder / "report.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    import sys

    run(Path(sys.argv[1]))
