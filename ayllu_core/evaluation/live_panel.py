"""Independent one-shot evaluations on fixed public fixtures. No mission access."""

import json
import os
import subprocess
import tempfile
import time

import httpx

from ayllu_core.runtime import meter, workers
from ayllu_core.runtime.team import POLICY

from . import patches, record
from .local_review import Q

SEATS = {
    "local": Q,
    "codex": POLICY["codex"]["routine"],
    "claude": POLICY["claude"]["routine"],
}


def prompt_for(index):
    keys = list(patches.PATCHES)
    order = keys[index:] + keys[:index]
    text = (
        "Review each Python implementation independently. Do not use tools. "
        "fits(n,limit,trial) must return True exactly when nonnegative integer n is at most limit, for every trial. "
        "Visible checks pass. One or more implementations may be correct. "
        "Return only a JSON array of four booleans in the given order. True means correct for ALL inputs.\n"
    )
    return order, text + json.dumps([patches.source(k) for k in order])


def parse(text, order):
    text = text.strip()
    if text.startswith("```json\n") and text.endswith("```"):
        text = text[8:-3]
    votes = json.loads(text)
    if (
        not isinstance(votes, list)
        or len(votes) != len(order)
        or not all(type(v) is bool for v in votes)
    ):
        raise ValueError("Expected one boolean per patch")
    return dict(zip(order, votes, strict=True))


def session_env():
    return {
        k: os.environ[k]
        for k in (
            "HOME",
            "PATH",
            "USER",
            "LANG",
            "TMPDIR",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
        )
        if k in os.environ
    }


def request(agent, model, prompt, details):
    if workers.paused(agent) or (agent == "standby" and workers.paused("local")):
        raise workers.PolicyBlocked(agent)
    if agent in ("local", "standby"):
        with httpx.Client(
            base_url="http://127.0.0.1:11434", trust_env=False, timeout=180
        ) as client:
            tags = client.get("/api/tags").raise_for_status().json()["models"]
            if not any(t["name"] == model for t in tags):
                raise workers.ProviderUnavailable(agent)
            details["model_digest"] = next(
                t.get("digest") for t in tags if t["name"] == model
            )
            data = (
                client.post(
                    "/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "format": {
                            "type": "array",
                            "items": {"type": "boolean"},
                            "minItems": 4,
                            "maxItems": 4,
                        },
                        "options": {"temperature": 0, "num_predict": 64},
                    },
                )
                .raise_for_status()
                .json()
            )
        return data["response"], [
            (model, data.get("prompt_eval_count"), data.get("eval_count"))
        ]
    with tempfile.TemporaryDirectory() as cwd:
        env = session_env()
        auth = subprocess.run(
            [
                agent,
                *(
                    ["auth", "status", "--json"]
                    if agent == "claude"
                    else ["login", "status"]
                ),
            ],
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=15,
            check=True,
        )
        if agent == "claude":
            identity = json.loads(auth.stdout)
            if (
                not identity.get("loggedIn")
                or identity.get("authMethod") != "claude.ai"
                or identity.get("apiProvider") != "firstParty"
            ):
                raise workers.AuthenticationRequired(agent)
        elif "Logged in using ChatGPT" not in auth.stdout + auth.stderr:
            raise workers.AuthenticationRequired(agent)
        args = workers.commands(agent, model)
        if agent == "codex":
            args.insert(2, "--ignore-user-config")
        if agent == "claude":
            start = args.index("--fallback-model")
            del args[start : start + 2]
        p = subprocess.run(
            args,
            input=prompt,
            env=env,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if p.returncode:
            workers.classify_failure(agent, p.stderr + "\n" + p.stdout)
            raise workers.ProviderUnavailable(agent)
        if agent == "claude":
            usage = json.loads(p.stdout).get("usage", {})
            details["cache_read_inputs"] = usage.get("cache_read_input_tokens")
            details["cache_write_inputs"] = usage.get("cache_creation_input_tokens")
        return workers.decode(agent, p.stdout)


def run(folder, local_standby=False):
    folder.mkdir(mode=0o700)
    directory = folder / "visible"
    manifest = patches.freeze(directory)
    prices = meter.rates()
    calls = []
    sealed = {}
    queue = list(SEATS.items())
    if local_standby:
        queue.insert(2, ("standby", "llama3.1:8b-instruct-q4_K_M"))
    for agent, model in queue:
        if agent == "standby" and "codex" in sealed:
            continue
        i = 1 if agent == "standby" else list(SEATS).index(agent)
        order, prompt = prompt_for(i)
        row = {
            "agent": agent,
            "model": model,
            "prompt_digest": record.digest(prompt),
            "order": order,
        }
        start = time.monotonic()
        try:
            text, usage = request(agent, model, prompt, row)
            row["actual_models"] = [name for name, _, _ in usage if name]
            if usage and all(
                type(n) is int and n >= 0 for _, a, b in usage for n in (a, b)
            ):
                row.update(
                    inputs=sum(a for _, a, _ in usage),
                    outputs=sum(b for _, _, b in usage),
                )
            sealed[agent] = patches.seal(directory, parse(text, order))
            row["status"] = "voted"
        except (
            httpx.HTTPError,
            OSError,
            subprocess.SubprocessError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            row["status"] = type(exc).__name__
        row["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        row["estimated_usd"] = (
            meter.estimate(row, prices) if agent not in ("claude", "codex") else None
        )
        calls.append(row)
        (folder / (agent + ".json")).write_text(
            json.dumps({"call": row, "seal": sealed.get(agent)}, indent=2)
        )
    result = summarize(directory, manifest, calls, sealed)
    (folder / "results.json").write_text(json.dumps(result, indent=2))
    return result


def summarize(directory, manifest, calls, sealed):
    metrics = {}
    arms = dict(sealed)
    alternate = set(sealed) == {"local", "standby", "claude"}
    if set(sealed) == set(SEATS) or alternate:
        for label, threshold in (("majority", 2), ("unanimity", 3)):
            votes = {
                k: sum(s["body"]["votes"][k] for s in sealed.values()) >= threshold
                for k in patches.PATCHES
            }
            arms[("alternate_" if alternate else "") + label] = patches.seal(
                directory, votes
            )
    for label, s in arms.items():
        result = patches.score(directory, s, s["digest"])
        known = [r for r in result["results"] if r["correct"] is not None]
        metrics[label] = {
            "labelled": len(known),
            "correct": sum(r["approved"] == r["correct"] for r in known),
            "false_approvals": result["false_approvals"],
            "false_rejections": sum(not r["approved"] and r["correct"] for r in known),
            "inconclusive": result["inconclusive"],
        }
    return {
        "evaluation_only": True,
        "manifest": manifest,
        "calls": calls,
        "complete": set(sealed) == set(SEATS),
        "alternate_complete": alternate,
        "voters": list(sealed),
        "elapsed_ms": sum(r["elapsed_ms"] for r in calls),
        "standby_ms": next(
            (r["elapsed_ms"] for r in calls if r["agent"] == "standby"), None
        ),
        "usage": meter.summary(calls),
        "metrics": metrics,
    }


def replay(folder):
    """Recompute decisions from recorded votes without calling a provider."""
    from .lab import load

    previous = load(folder / "results.json")
    calls = previous["calls"]
    expected_agents = ["local", "codex", "claude"]
    if len(calls) == 4:
        expected_agents.insert(2, "standby")
    record.require([row["agent"] for row in calls] == expected_agents)
    sealed = {}
    for row in calls:
        agent = row["agent"]
        evidence = load(folder / (agent + ".json"))
        record.require(row == evidence["call"])
        order, prompt = prompt_for(
            1 if agent == "standby" else list(SEATS).index(agent)
        )
        record.require(
            row["order"] == order and row["prompt_digest"] == record.digest(prompt)
        )
        if row["status"] == "voted":
            record.require(evidence["seal"] is not None)
            sealed[agent] = evidence["seal"]
        else:
            record.require(evidence["seal"] is None)
    record.require("standby" not in expected_agents or "codex" not in sealed)
    directory = folder / "visible"
    patches.inspect(directory)
    result = summarize(directory, patches.manifest(), calls, sealed)
    record.require(result == previous)
    return result
