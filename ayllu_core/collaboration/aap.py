"""AAP 0.1 serialization. The chair reports votes without granting execution rights."""


def decision(report):
    participants = report["participants"]
    ballots = []
    for label, (agent, model) in participants.items():
        vote = report.get("vote", {}).get(label)
        ballots.append(
            {
                "label": label,
                "agent": agent,
                "model": model,
                "vote": vote if vote in participants or vote == "ABSTAIN" else None,
            }
        )
    return {
        "protocol": "AAP",
        "version": "0.1",
        "kind": "debate.decision",
        "thread": report["thread"],
        "ballots": ballots,
        "status": report["status"],
        "winner": report["winner"],
        "verified": False,
    }
