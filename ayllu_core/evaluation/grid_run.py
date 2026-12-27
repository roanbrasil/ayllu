"""Run the bounded local comparison. No model-supplied code is executed."""

import json
import time
from random import Random

import httpx

from .grid import cases
from .local_review import MODELS
from .record import digest, require


def schedule(tasks):
    for seat, model in enumerate(MODELS):
        order = sorted(tasks)
        Random(41 + seat).shuffle(order)
        for task in order:
            yield seat, model, task


def seal(folder, manifest):
    with (folder / "calls.jsonl").open() as stream:
        manifest["observations"] = digest([json.loads(line) for line in stream])
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def run(folder):
    tasks = cases()
    folder.mkdir(mode=0o700)
    with httpx.Client(
        base_url="http://127.0.0.1:11434", trust_env=False, timeout=180
    ) as client:
        tags = {
            m["name"]: m
            for m in client.get("/api/tags").raise_for_status().json()["models"]
        }
        require(set(MODELS) <= tags.keys())
        manifest = {
            "cases": digest(tasks),
            "models": [tags[m]["digest"] for m in MODELS],
        }
        (folder / "manifest.json").write_text(json.dumps(manifest))
        with (folder / "calls.jsonl").open("x") as out:
            for seat, model, key in schedule(tasks):
                start = time.monotonic()
                result = (
                    client.post(
                        "/api/generate",
                        json={
                            "model": model,
                            "prompt": tasks[key]["prompt"],
                            "stream": False,
                            "keep_alive": "10m",
                            "format": {
                                "type": "object",
                                "properties": {"correct": {"type": "boolean"}},
                                "required": ["correct"],
                            },
                            "options": {
                                "seed": 41 + seat,
                                "temperature": 0.3,
                                "num_predict": 32,
                            },
                        },
                    )
                    .raise_for_status()
                    .json()
                )
                elapsed = (time.monotonic() - start) * 1000
                require(result["done"] and result["model"] == model)
                try:
                    vote = json.loads(result["response"])["correct"]
                    if type(vote) is not bool:
                        vote = None
                except (ValueError, TypeError, KeyError):
                    vote = None
                row = {
                    "task": key,
                    "seat": seat,
                    "model": model,
                    "vote": vote,
                    "input": result["prompt_eval_count"],
                    "output": result["eval_count"],
                    "ms": round(elapsed, 3),
                    "load_ms": result.get("load_duration", 0) / 1e6,
                }
                print(json.dumps(row), file=out, flush=True)
        seal(folder, manifest)


def load(folder, tasks):
    manifest = json.loads((folder / "manifest.json").read_text())
    require(manifest["cases"] == digest(tasks))
    models = manifest["models"]
    require(
        len(models) == 6 and all(isinstance(m, str) and len(m) == 64 for m in models)
    )
    require(len(set(models[:4])) == 1 and len(set(models[3:])) == 3)
    calls = {}
    with (folder / "calls.jsonl").open() as stream:
        for line, (seat, model, key) in zip(stream, schedule(tasks), strict=True):
            r = json.loads(line)
            require(
                type(r["seat"]) is int
                and (r["seat"], r["model"], r["task"]) == (seat, model, key)
            )
            require(r["vote"] is None or type(r["vote"]) is bool)
            require(all(type(r[k]) is int and r[k] >= 0 for k in ("input", "output")))
            require(
                all(
                    type(r[k]) in (int, float) and 0 <= r[k] < float("inf")
                    for k in ("ms", "load_ms")
                )
            )
            calls[seat, key] = r
    require(manifest["observations"] == digest(list(calls.values())))
    return calls


def tokens(rows):
    return sum(r["input"] + r["output"] for r in rows)


def policy(tasks, groups, threshold):
    from .panels import ratio

    accepted = fp = fn = incomplete = avoided = 0
    for key, group in groups.items():
        votes = [r["vote"] for r in group]
        if None in votes:
            incomplete += 1
            continue
        verdict = sum(votes) >= threshold
        correct = tasks[key]["correct"]
        accepted += verdict and correct
        fp += verdict and not correct
        fn += not verdict and correct
        for i in range(1, 3):
            yes = sum(votes[:i])
            if yes >= threshold or yes + 3 - i < threshold:
                avoided += tokens(group[i:])
                break
    total = tokens(r for group in groups.values() for r in group)
    return {
        "true_accepts": accepted,
        "false_accepts": fp,
        "false_rejects": fn,
        "incomplete": incomplete,
        "correct": len(tasks) - fp - fn - incomplete,
        "tokens_per_correct_acceptance": ratio(total, accepted),
        "projected_early_stop_savings": avoided,
    }


def compare(folder):
    from ayllu_core.runtime.meter import estimate, rates

    from .panels import compare as paired
    from .panels import ratio

    tasks = cases()
    calls = load(folder, tasks)
    prices = rates()
    rows = {k: {"task": k, "correct": t["correct"]} for k, t in tasks.items()}
    result = {
        "evaluation_only": True,
        "tasks": len(rows),
        "calls": len(calls),
        "observations": digest(list(calls.values())),
    }
    result["seats"] = []
    for seat, model in enumerate(MODELS):
        group = [calls[seat, k] for k in tasks]
        labelled = [r for r in group if r["vote"] is not None]
        result["seats"].append(
            {
                "seat": seat,
                "model": model,
                "seed": 41 + seat,
                "observed": len(labelled),
                "tokens": tokens(group),
                "correct": sum(
                    r["vote"] == tasks[r["task"]]["correct"] for r in labelled
                ),
                "false_accepts": sum(
                    r["vote"] and not tasks[r["task"]]["correct"] for r in labelled
                ),
            }
        )
    for arm, start in (("copies", 0), ("mixed", 3)):
        groups = {k: [calls[i, k] for i in range(start, start + 3)] for k in tasks}
        for key, group in groups.items():
            rows[key][arm] = {
                "votes": [r["vote"] for r in group],
                "models": [r["model"] for r in group],
                "families": [r["model"].split(":")[0] for r in group],
                "ms": sum(r["ms"] for r in group),
                "local": tokens(group),
                "remote": 0,
            }
        records = [r for group in groups.values() for r in group]
        costs = [
            estimate(
                {
                    "agent": "local",
                    "model": r["model"],
                    "inputs": r["input"],
                    "outputs": r["output"],
                },
                prices,
            )
            for r in records
        ]
        usd = None if None in costs else sum(costs)
        result[arm] = {
            "tokens": tokens(records),
            "input": sum(r["input"] for r in records),
            "output": sum(r["output"] for r in records),
            "load_ms": sum(r["load_ms"] for r in records),
            "elapsed_ms": sum(r["ms"] for r in records),
            "estimated_usd": usd,
        }
        for name, threshold in (("unanimity", 3), ("majority", 2)):
            metrics = policy(tasks, groups, threshold)
            metrics["usd_per_correct_acceptance"] = (
                None if usd is None else ratio(usd, metrics["true_accepts"])
            )
            result[arm][name] = metrics
    result["mixed_tokens_saved_vs_copies"] = (
        result["copies"]["tokens"] - result["mixed"]["tokens"]
    )
    result["paired"] = paired(list(rows.values()))
    return result
