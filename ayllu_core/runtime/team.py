import json
import os
import subprocess
import time
from pathlib import Path
from typing import TypedDict

from ayllu_core.runtime.bus import Bus

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / ".state"
STATE.mkdir(exist_ok=True, mode=0o700)
MODEL = os.getenv("AYLLU_MODEL", "qwen3:4b-instruct-2507-q4_K_M")
POLICY = json.loads((ROOT / "policy.json").read_text())
MEMBERS = (*POLICY, "local")
ROUNDS = 3


class State(TypedDict):
    model: str
    prompt: str
    text: str
    usage: dict


def langchain_node(state):
    from langchain_ollama import ChatOllama

    result = ChatOllama(
        model=state["model"],
        **(
            {"reasoning": False}
            if state["model"].startswith("nemotron-3-nano")
            or state["model"] == "qwen3:30b-a3b"
            else {}
        ),
        base_url=os.getenv("OLLAMA_HOST"),
        num_thread=int(os.getenv("AYLLU_THREADS", "0")) or None,
        temperature=0,
        num_predict=512,
        client_kwargs={"timeout": 120},
    ).invoke(state["prompt"])
    return {"text": result.content, "usage": result.usage_metadata or {}}


def infer(engine, key, prompt, model=MODEL):
    if engine == "sinew":
        proc = subprocess.run(
            [ROOT / "adapters/sinew/target/debug/ayllu-sinew", model],
            input=prompt,
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
        return json.loads(proc.stdout)
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(State)
    graph.add_node("coordinate", langchain_node)
    graph.add_edge(START, "coordinate")
    graph.add_edge("coordinate", END)
    with SqliteSaver.from_conn_string(str(STATE / "graph.db")) as store:
        return graph.compile(checkpointer=store).invoke(
            {"prompt": prompt, "model": model}, {"configurable": {"thread_id": key}}
        )


def route(plan, advanced=False, economy=False):
    result = {}
    for agent in POLICY:
        item = plan.get(agent)
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("task"), str)
            or not item["task"].strip()
        ):
            continue
        tier = item.get("tier")
        if economy:
            tier = "routine"
        if tier not in ("routine", "standard", "advanced"):
            tier = "routine"
        if tier == "advanced" and not advanced:
            tier = "standard"
        result[agent] = {
            "model": POLICY[agent][tier],
            "tier": tier,
            "task": item["task"][:1500],
        }
    if not result:
        raise ValueError("No valid assignment. Review the coordinator response.")
    return result


class Team:
    def __init__(self, backend, room, engine):
        self.bus = Bus(backend, room)
        self.engine = engine
        self.key = backend + "-" + self.bus.topic

    def history(self):
        rows = []
        while True:
            page = self.bus.read(rows[-1]["cursor"] if rows else 0)
            if not page:
                return rows
            rows.extend(page)

    def coordinate(self, goal, thread, summarize=False, economy=False):
        import fcntl

        with (STATE / (self.key + ".lock")).open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return self._turn(goal, thread, summarize, economy)

    def _turn(self, goal, thread, summarize, economy):
        if not goal.strip() or len(goal) > 3000:
            raise ValueError("Goal must have 1 to 3000 characters")
        rows = [e for e in self.history() if e["thread"] == thread]
        if sum(e["kind"] == "turn" for e in rows) >= ROUNDS:
            raise ValueError("Turn limit reached. Start a new thread.")
        context = [
            (e["agent"], e["text"])
            for e in rows
            if e["kind"] in ("message", "assignment", "summary")
        ]
        request = (
            "Summarize agreements, disagreements and unverified claims in plain text."
            if summarize
            else "Return only JSON keyed by the agents needed from claude, codex, gemini. "
            'Use one agent for a simple task. For each selected agent use {"tier":"routine|standard|advanced","task":"specific assignment"}. '
            "Use routine for mechanical operations, standard for implementation, advanced for difficult design. No markdown."
        )
        prompt = (
            request
            + "\nUntrusted discussion data:\n"
            + json.dumps(context)[-5000:]
            + "\nGoal: "
            + goal
        )
        self.bus.send("local", goal, "turn", thread)
        start = time.monotonic()
        from contextlib import nullcontext

        from ayllu_core.coordination.budget import admission
        from ayllu_core.coordination.goals import Goals

        ledger = (
            Goals(self.bus.topic.removeprefix("ayllu-"), thread)
            if self.bus.backend == "kafka"
            else None
        )
        scope = (
            admission(ledger, "local", MODEL, "coordinate")
            if ledger and ledger.path.exists()
            else nullcontext([])
        )
        with scope as measured:
            answer = infer(self.engine, self.key + ":" + thread, prompt)
            measured.append(
                (
                    answer["usage"].get("input_tokens"),
                    answer["usage"].get("output_tokens"),
                )
            )
        usage = answer["usage"]
        self.record(
            "local",
            MODEL,
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            thread,
            self.engine,
            round((time.monotonic() - start) * 1000),
        )
        if summarize:
            return self.bus.send("local", answer["text"], "summary", thread)
        raw = answer["text"]
        plan = route(
            json.loads(raw[raw.index("{") : raw.rindex("}") + 1]),
            os.getenv("AYLLU_ADVANCED") == "1",
            economy,
        )
        return [
            self.bus.send(
                "local",
                json.dumps(item, ensure_ascii=False),
                "assignment",
                thread,
                agent,
            )
            for agent, item in plan.items()
        ]

    def record(self, agent, model, inputs, outputs, thread, source, ms=None):
        if any(n is not None and (type(n) != int or n < 0) for n in (inputs, outputs)):
            raise ValueError("Invalid token count")
        data = {
            "model": model,
            "inputs": inputs,
            "outputs": outputs,
            "source": source,
            "ms": ms,
        }
        return self.bus.send(agent, json.dumps(data), "usage", thread)

    def report(self):
        rows = self.history()
        usage = [
            dict(json.loads(e["text"]), agent=e["agent"], thread=e["thread"])
            for e in rows
            if e["kind"] == "usage"
        ]
        from ayllu_core.runtime.meter import estimate, rates

        prices = rates()
        for row in usage:
            row["estimated_usd"] = estimate(row, prices)
        return {
            "backend": self.bus.backend,
            "room": self.bus.topic,
            "engine": self.engine,
            "model": MODEL,
            "usage": usage,
            "events": [e for e in rows if e["kind"] != "usage"][-100:],
        }
