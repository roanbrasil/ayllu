"""Manage local mission goals and roadmap features from the CLI."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from ayllu_core.cli.execute import validate
from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import (
    REVIEWERS,
    Goals,
    add_feature,
    create,
    list_goals,
    view,
)
from ayllu_core.coordination.readiness import (
    accepted_summary,
    fetch_issues,
    import_issues,
    markdown,
    report,
)
from ayllu_core.runtime.team import STATE


def build_plan(goal, *, default_file="README.md", default_check=None, timeout=120):
    """Build an `ayllu execute` plan template from open `idea-*` roadmap items."""
    check_cmd = default_check or [
        ".venv/bin/python",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
    ]
    jobs = {}
    for key, item in goal.get("items", {}).items():
        if (
            not key.startswith("idea-")
            or item.get("resolution")
            or item.get("source") == "github"
        ):
            continue
        owner = item.get("owner")
        if owner not in REVIEWERS:
            owner = REVIEWERS[0]
        jobs[key] = {
            "owner": owner,
            "goal": item["text"],
            "file": default_file,
            "check": list(check_cmd),
            "timeout": timeout,
        }
    return {"base": goal["commit"], "jobs": jobs}


def format_status(goal):
    lines = [
        f"Mission: {goal['thread']} ({goal['status']})",
        f"Project: {goal['project']}",
        f"Commit:  {goal.get('commit', '')[:12]}  clean={goal['clean']}  live={goal['live']}",
        f"Round:   {goal['round']}",
        f"Jury:    {', '.join(goal.get('reviewers', REVIEWERS))} {goal.get('juror_model') or ''}",
        f"Prompt:  {goal['prompt']}",
    ]
    checks = goal.get("checks", {})
    if checks:
        summary = ", ".join(f"{k}={v}" for k, v in sorted(checks.items()))
        lines.append(f"Checks:  {summary}")
    else:
        lines.append("Checks:  (none)")
    recs = sorted(
        a for a, r in goal.get("recommendations", {}).items() if not r.get("generated")
    )
    votes = sorted(goal.get("votes", {}).keys())
    lines.append(
        f"Reviews: {', '.join(recs) or '(none)'} | Votes: {', '.join(votes) or '(none)'}"
    )
    blockers = goal.get("blockers", [])
    if blockers:
        lines.append(f"Blockers ({len(blockers)}): {', '.join(blockers)}")
    lines.append("Items:")
    for key, item in goal.get("items", {}).items():
        state = (
            "resolved"
            if item.get("resolution")
            else item.get("work", {}).get("status", "open")
        )
        issue = f" [{item['issue']}]" if item.get("issue") else ""
        lines.append(
            f"  - {key} ({item.get('kind', 'item')}, owner={item.get('owner', 'team')}, {state}){issue}: {item['text']}"
        )
    return "\n".join(lines)


def format_list(rows):
    if not rows:
        return "No local missions registered."
    lines = []
    for row in rows:
        lines.append(
            f"{row['thread']}  status={row['status']}  open={row['open']}/{row['total_items']}  "
            f"votes={row['approvals']}/3  clean={row['clean']}  live={row['live']}  "
            f"commit={row['commit']}  project={row['project']}"
        )
    return "\n".join(lines)


def main(argv=None, *, root=STATE):
    parser = argparse.ArgumentParser(
        prog="ayllu goal",
        description="Register missions, add roadmap features, inspect status and export execute plans.",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_create = sub.add_parser(
        "create", help="Register a new local mission for a repository"
    )
    p_create.add_argument(
        "--repo", type=Path, required=True, help="Path to the target Git checkout"
    )
    p_create.add_argument("--thread", required=True, help="Lowercase thread identifier")
    p_create.add_argument(
        "--room", default="kafka-demo", help="Kafka room name (default: kafka-demo)"
    )
    p_create.add_argument("--prompt", required=True, help="Mission objective statement")
    p_create.add_argument(
        "--criterion",
        action="append",
        required=True,
        dest="criteria",
        help="Acceptance criterion (repeat for multiple criteria)",
    )
    p_create.add_argument("--json", action="store_true", help="Output JSON")

    p_add = sub.add_parser(
        "add-feature", help="Register a roadmap feature (idea-*) in a mission"
    )
    p_add.add_argument("--thread", required=True, help="Mission thread identifier")
    p_add.add_argument(
        "--room", default="kafka-demo", help="Kafka room name (default: kafka-demo)"
    )
    p_add.add_argument(
        "--text", required=True, help="Feature description (1–400 chars)"
    )
    p_add.add_argument(
        "--owner",
        default="team",
        choices=(*REVIEWERS, "team", "all"),
        help="Initial owner role (default: team)",
    )
    p_add.add_argument(
        "--id", default="", dest="key", help="Optional slug (prefixed with idea-)"
    )
    p_add.add_argument(
        "--issue", default="", help="Optional issue reference (e.g. #12 or URL)"
    )
    p_add.add_argument(
        "--reason", default="Feature registered via CLI", help="Audit reason"
    )
    p_add.add_argument("--json", action="store_true", help="Output JSON")

    p_status = sub.add_parser(
        "status", help="Show mission status, blockers and roadmap items"
    )
    p_status.add_argument("--thread", required=True, help="Mission thread identifier")
    p_status.add_argument(
        "--room", default="kafka-demo", help="Kafka room name (default: kafka-demo)"
    )
    p_status.add_argument("--json", action="store_true", help="Output JSON")

    p_list = sub.add_parser("list", help="List all locally registered missions")
    p_list.add_argument("--json", action="store_true", help="Output JSON")

    p_plan = sub.add_parser(
        "export-plan",
        help="Generate an `ayllu execute` JSON plan template from open roadmap features",
    )
    p_plan.add_argument("--thread", required=True, help="Mission thread identifier")
    p_plan.add_argument(
        "--room", default="kafka-demo", help="Kafka room name (default: kafka-demo)"
    )
    p_plan.add_argument(
        "--file",
        default="README.md",
        dest="default_file",
        help="Default relative target file",
    )
    p_plan.add_argument(
        "--timeout", type=int, default=120, help="Per-job timeout in seconds (1–600)"
    )
    p_plan.add_argument(
        "--out", type=Path, help="Write plan JSON to this path instead of stdout"
    )

    budget = sub.add_parser(
        "budget", help="Inspect, cap or reconcile managed mission tokens"
    )
    budget.add_argument("--thread", required=True)
    budget.add_argument("--room", default="kafka-demo")
    budget.add_argument("--limit", type=int)
    budget.add_argument("--reserve", type=int)
    budget.add_argument(
        "--review-percent",
        type=int,
        help="Protect up to 0–100 percent of the limit from optional calls (0 disables)",
    )
    budget.add_argument("--settle", metavar="TICKET")
    budget.add_argument("--tokens", type=int)
    isolated = sub.add_parser("isolate", help="Select a detached validation checkout")
    isolated.add_argument("--thread", required=True)
    isolated.add_argument("--room", default="kafka-demo")
    isolated.add_argument("--commit", required=True)
    pin = sub.add_parser(
        "pin", help="Start a new candidate run and invalidate approvals"
    )
    for name in ("thread", "commit", "candidate-repo", "operations-plan"):
        pin.add_argument("--" + name, required=True)
    pin.add_argument("--room", default="kafka-demo")
    from ayllu_core.coordination.release import CATEGORIES
    from ayllu_core.coordination.release import configure as set_gates

    gates = sub.add_parser(
        "gates", help="Pin four required operations checks and reset jury approvals"
    )
    gates.add_argument("--thread", required=True)
    gates.add_argument("--room", default="kafka-demo")
    for category in sorted(CATEGORIES):
        gates.add_argument("--" + category, required=True)
    for action in ("report", "next", "sync-issues"):
        p = sub.add_parser(action)
        p.add_argument("--thread", required=True)
        p.add_argument("--room", default="kafka-demo")
        if action in ("report", "next"):
            p.add_argument("--format", choices=["md", "json"], default="md")
        else:
            p.add_argument("--label")
            p.add_argument(
                "--summary",
                action="store_true",
                help="Print accepted references without posting",
            )
    closure = sub.add_parser(
        "closure", help="Enable independent review for criteria and findings"
    )
    closure.add_argument("--thread", required=True)
    closure.add_argument("--room", default="kafka-demo")
    closure.add_argument("--maintainer", action="append", default=[])
    sign = sub.add_parser(
        "signoff", help="Record a maintainer sign-off reference locally"
    )
    sign.add_argument("--room", default="kafka-demo")
    for name in ("thread", "item", "commit", "round", "reference"):
        sign.add_argument("--" + name, required=True)
    panel = sub.add_parser(
        "jury", help="Inspect the jury or replace one unavailable member"
    )
    panel.add_argument("--thread", required=True)
    panel.add_argument("--room", default="kafka-demo")
    panel.add_argument("--preview", action="store_true")
    panel.add_argument("--replace", choices=(*REVIEWERS, "local"))
    panel.add_argument("--with", dest="incoming", choices=(*REVIEWERS, "local"))
    for field in ("round", "reason", "model"):
        panel.add_argument("--" + field)
    policy = sub.add_parser(
        "jury-policy", help="Authorize one automatic rotation or disable it"
    )
    policy.add_argument("--thread", required=True)
    policy.add_argument("--room", default="kafka-demo")
    policy.add_argument("--round", required=True)
    policy.add_argument("--reason", required=True)
    mode = policy.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replace", choices=REVIEWERS)
    mode.add_argument("--disable", action="store_true")
    policy.add_argument("--model")
    policy.add_argument("--after-minutes", type=int, default=60)
    args = parser.parse_args(argv)

    try:
        if args.action == "list":
            rows = list_goals(root=root)
            print(json.dumps(rows, indent=2) if args.json else format_list(rows))
            return 0

        store = Goals(args.room, args.thread, root=root)
        if args.action == "gates":
            with store.transaction() as g:
                set_gates(
                    g, {category: getattr(args, category) for category in CATEGORIES}
                )
                print(json.dumps(g["quality_policy"], sort_keys=True))
            return 0
        if args.action == "jury-policy":
            from ayllu_core.coordination.jury_policy import (
                configure as configure_policy,
            )

            if args.disable and args.model:
                parser.error("Remove --model when disabling rotation")
            with store.transaction() as g:
                configure_policy(
                    g,
                    args.round,
                    args.replace,
                    args.model,
                    args.after_minutes,
                    args.reason,
                )
                policy_state = g.get("jury_policy", {"state": "disabled"})
            print(json.dumps(policy_state, indent=2))
            return 0
        if args.action == "jury":
            from ayllu_core.coordination.goals import jury, rotate

            if args.preview and not args.replace:
                parser.error("--preview requires a replacement")
            with store.transaction(preview=args.preview) as g:
                if any(
                    x is not None
                    for x in (
                        args.replace,
                        args.incoming,
                        args.reason,
                        args.round,
                        args.model,
                    )
                ):
                    if not all((args.replace, args.incoming, args.reason, args.round)):
                        parser.error(
                            "Supply --replace, --with, --reason and --round together"
                        )
                    rotate(
                        g,
                        args.round,
                        args.replace,
                        args.incoming,
                        args.reason,
                        args.model,
                    )
                if args.preview:
                    from ayllu_core.coordination.goals import blockers

                    change = g["jury_changes"][-1]
                    print(
                        json.dumps(
                            {
                                "preview": True,
                                "before": change["before"],
                                "after": change["after"],
                                "old_round": change["old_round"],
                                "new_round": g["round"],
                                "invalidated_votes": sorted(change["votes"]),
                                "invalidated_reviews": sorted(
                                    change["recommendations"]
                                ),
                                "remaining_checks": blockers(g),
                                "reviews_due": jury(g),
                                "votes_due": jury(g),
                            },
                            indent=2,
                        )
                    )
                    return 0
                data = {
                    "round": g["round"],
                    "reviewers": jury(g),
                    "policy": g.get("jury_policy"),
                    "last_local_turn": {
                        k: v
                        for k, v in g.get("local_juror", {}).items()
                        if k != "ticket"
                    },
                    "model": g.get("juror_model"),
                    "changes": [
                        {
                            k: v
                            for k, v in e.items()
                            if k not in ("votes", "recommendations")
                        }
                        for e in g.get("jury_changes", [])
                    ],
                }
            print(json.dumps(data, indent=2))
            return 0
        if args.action in ("closure", "signoff"):
            from ayllu_core.coordination.closure import configure as enable
            from ayllu_core.coordination.closure import signoff
            from ayllu_core.coordination.next_steps import display, next_steps

            with store.transaction() as g:
                if args.action == "closure":
                    enable(g, args.maintainer)
                else:
                    signoff(g, args.item, args.commit, args.round, args.reference)
                print(display(next_steps(g)))
            return 0
        if args.action == "budget":
            from ayllu_core.coordination.budget import configure, settle, status

            if (args.settle is None) != (args.tokens is None) or (
                (args.reserve is not None or args.review_percent is not None)
                and args.limit is None
            ):
                parser.error(
                    "Pair --settle with --tokens and --reserve/--review-percent with --limit"
                )
            with store.transaction() as g:
                if args.limit is not None:
                    configure(g, args.limit, args.reserve, args.review_percent)
                if args.settle is not None:
                    settle(g, args.settle, [(args.tokens, 0)])
                data = status(g)
                data["reservations"] = g.get("token_budget", {}).get("pending", {})
            print(json.dumps(data, indent=2))
            return 0
        if args.action == "isolate":
            from ayllu_core.coordination.candidate import isolate

            with store.transaction() as g:
                checkout = isolate(store, g, args.commit)
            print(checkout)
            return 0
        if args.action == "pin":
            from ayllu_core.coordination.candidate import pin as start_run
            from ayllu_core.coordination.operations import load_plan

            with store.transaction() as g:
                plan = load_plan(
                    args.operations_plan, args.candidate_repo, g["project"]
                )
                manifest = start_run(g, args.commit, args.candidate_repo, plan)
                manifest["plan_path"] = str(Path(args.operations_plan).resolve())
            print(json.dumps(manifest, indent=2))
            return 0
        if args.action == "next":
            from ayllu_core.coordination.next_steps import display, next_steps

            with store.transaction() as g:
                plan = next_steps(g)
            print(display(plan) if args.format == "md" else json.dumps(plan))
            return 0
        if args.action == "report":
            with store.transaction() as g:
                data = report(g)
            print(
                markdown(data)
                if args.format == "md"
                else json.dumps(data, sort_keys=True, indent=2)
            )
            return 0
        if args.action == "sync-issues":
            with store.transaction() as g:
                project = g["project"]
                goal_id = g["id"]
            rows = fetch_issues(g.get("development_project", project), args.label)
            with store.transaction() as g:
                if goal_id != g["id"] or project != g["project"]:
                    raise ValueError("Mission changed during import")
                result = {"added": import_issues(g, rows)}
                if args.summary:
                    result["summary"] = accepted_summary(g)
            print(json.dumps(result))
            return 0
        if args.action == "create":
            repo = Path(git(args.repo, "rev-parse", "--show-toplevel")).resolve()
            initial = create(repo, args.thread, args.prompt, args.criteria)
            with store.transaction(initial) as g:
                snapshot = view(g)
            print(
                json.dumps(snapshot, indent=2) if args.json else format_status(snapshot)
            )
            return 0

        if args.action == "add-feature":
            with store.transaction() as g:
                item = add_feature(
                    g,
                    "chair",
                    args.text,
                    owner=args.owner,
                    key=args.key,
                    reason=args.reason,
                    issue=args.issue,
                )
                snapshot = view(g)
            if args.json:
                print(json.dumps({"item": item, "goal": snapshot}, indent=2))
            else:
                print(f"Registered {item} in {args.thread} (owner={args.owner})")
            return 0

        if args.action == "status":
            with store.transaction() as g:
                snapshot = view(g)
            print(
                json.dumps(snapshot, indent=2) if args.json else format_status(snapshot)
            )
            return 0

        if args.action == "export-plan":
            with store.transaction() as g:
                snapshot = view(g)
            plan = build_plan(
                snapshot, default_file=args.default_file, timeout=args.timeout
            )
            validate(plan)
            text = json.dumps(plan, indent=2)
            if args.out:
                args.out.write_text(text + "\n")
                print(f"Wrote {len(plan['jobs'])} job(s) to {args.out}")
            else:
                print(text)
            return 0
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
