"""Compare a single provider response with an independent ordering oracle."""
import argparse
import json
import uuid

from team import Team, MODEL, POLICY, infer
from workers import run

EVENTS = [(4,"C"),(1,"A"),(3,"A"),(2,"B"),(5,"D")]
PROMPT = ("Do not use tools. Sort these pairs by sequence number ascending. Keep the first "
          "occurrence of each letter. Return only a JSON array of the letters, in order. "
          + json.dumps(EVENTS))


def verify(answer):
    try:
        return json.loads(answer) == list(dict.fromkeys(v for _,v in sorted(EVENTS)))
    except (ValueError,TypeError):
        return False


def trial(team, agent, thread):
    team.bus.send("trial",PROMPT,"test_case",thread)
    if agent == "local":
        result = infer(team.engine, team.key+":"+thread, PROMPT)
        answer = result["text"]
        usage = result["usage"]
        team.record(agent,MODEL,usage.get("input_tokens"),usage.get("output_tokens"),thread,team.engine)
        team.bus.send(agent,answer,"message",thread)
    else:
        answer = run(team, agent, POLICY[agent]["routine"], PROMPT, thread)
    passed = verify(answer)
    team.bus.send("verifier", "Passed" if passed else "Rejected", "verdict", thread,agent)
    return passed


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--broker",choices=["chaski","kafka"],default="chaski")
    p.add_argument("--engine",choices=["langchain","sinew"],default="langchain")
    p.add_argument("--remote", choices=list(POLICY))
    args = p.parse_args()
    team = Team(args.broker,"studio",args.engine)
    thread = "trial-"+uuid.uuid4().hex[:10]
    passed = trial(team,args.remote or "local",thread)
    print(thread, "passed" if passed else "rejected")
    raise SystemExit(0 if passed else 1)
