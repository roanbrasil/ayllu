"""Import untrusted issue titles and export only structured release evidence."""

import json
import re
import subprocess

from ayllu_core.coordination.goals import add_feature, digest, view

from .release import gates


def fetch_issues(project, label):
    cmd = [
        "gh",
        "issue",
        "list",
        "--state",
        "open",
        "--limit",
        "1000",
        "--json",
        "number,title",
    ]
    if label:
        cmd.extend(["--label", label])
    p = subprocess.run(
        cmd, cwd=project, capture_output=True, text=True, timeout=45, check=False
    )
    if p.returncode:
        raise ValueError(
            "GitHub issue lookup failed. Check the project remote and gh auth status."
        )
    rows = json.loads(p.stdout)
    if not isinstance(rows, list):
        raise ValueError("Unexpected issue response")  # noqa: TRY004 - invalid JSON payload
    if len(rows) >= 1000:
        raise ValueError("Narrow the import with --label to avoid a partial list")
    return rows


def import_issues(g, rows):
    added = []
    for row in rows:
        if (
            not isinstance(row, dict)
            or type(row.get("number")) is not int
            or row["number"] <= 0
            or not isinstance(row.get("title"), str)
        ):
            raise ValueError("Invalid issue metadata")
        number = row["number"]
        key = f"idea-gh-{number}"
        ref = f"#{number}"
        if key in g["items"] or any(
            i.get("issue") == ref or i.get("issue", "").endswith(f"/issues/{number}")
            for i in g["items"].values()
        ):
            continue
        title = " ".join(row["title"].split())[:400]
        if not title:
            raise ValueError("Missing issue title")
        add_feature(
            g, "chair", title, key=key, issue=ref, reason="Imported GitHub issue"
        )
        g["items"][key]["source"] = "github"
        added.append(key)
    return added


def accepted_summary(g):
    return [
        f"{i['issue']} accepted on {g['commit']}."
        for _, i in sorted(g["items"].items())
        if i.get("resolution") and re.fullmatch(r"#[1-9][0-9]*", i.get("issue", ""))
    ]


def report(g):
    from .provenance import independent

    snapshot = view(g)
    items = g["items"]
    features = [v for k, v in items.items() if k.startswith("idea-")]
    data = {
        "commit": g["commit"],
        "revision": g["revision"],
        "status": snapshot["status"],
        "reviewers": snapshot["reviewers"],
        "juror_model": g.get("juror_model"),
        "clean": g["clean"],
        "live": g["live"],
        "checks": dict(sorted(g["checks"].items())),
        "criteria": {
            key: "resolved" if item.get("resolution") else "open"
            for key, item in sorted(items.items())
            if re.fullmatch(r"C[1-9][0-9]*", key)
        },
        "accepted_features": sum(bool(v.get("resolution")) for v in features),
        "pending_features": sum(not v.get("resolution") for v in features),
        "blocker_count": len(snapshot["blockers"]),
        "independent_reviews": [
            a
            for a in snapshot["reviewers"]
            if a in g["recommendations"]
            and not g["recommendations"][a].get("generated")
        ],
        "approvals": [a for a in snapshot["reviewers"] if a in g["votes"]],
        "unanimous": independent(g)
        and all(a in g["votes"] for a in snapshot["reviewers"]),
    }
    manifest = g.get("manifest") or {}
    data.update(
        round=g["round"],
        mission=g["id"],
        goal_digest=digest(g["prompt"]),
        operations_checks=dict(
            sorted((g.get("operations") or {}).get("checks", {}).items())
        ),
        dissent_digests={
            k: digest([i.get("agent"), i.get("text"), i.get("reason")])
            for k, i in sorted(items.items())
            if i.get("kind") == "reject"
        },
        run=manifest.get("run"),
        plan=manifest.get("plan"),
        quality_gates=gates(g),
        experience_stats=g.get("experience_stats", {}),
        planner_context=g.get("planner_context", {}),
        gate_checks=g.get("quality_policy", {}).get("checks", {}),
        pending_items=sorted(k for k, v in items.items() if not v.get("resolution")),
        resolution_digests={
            k: digest(i["resolution"])
            for k, i in sorted(items.items())
            if i.get("resolution")
        },
        dissent={
            k: i.get("owner", "team")
            for k, i in sorted(items.items())
            if i.get("kind") == "reject" and not i.get("resolution")
        },
        vote_digests={r: digest(g["votes"][r]) for r in data["approvals"]},
        recommendation_digests={
            r: digest(g["recommendations"][r]) for r in data["independent_reviews"]
        },
        decision="ready" if snapshot["status"] == "production_ready" else "hold",
    )
    data["snapshot_digest"] = digest(data)
    return data


def markdown(data):
    lines = ["# Mission readiness", "", f"**{data['status']}**", ""]
    for key, value in data.items():
        if key == "status":
            continue
        if isinstance(value, dict):
            value = ", ".join(f"{k} ({v})" for k, v in value.items())
        if isinstance(value, list):
            value = ", ".join(value)
        lines.append(
            f"- **{key.replace('_', ' ').capitalize()}** — {value if value != '' else 'None'}"
        )
    return "\n".join(lines)
