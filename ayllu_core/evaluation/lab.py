"""Offline experiments by default. Explicit live commands contact brokers or models."""

import argparse
import json
from pathlib import Path

from . import messages, panels, patches, policies, record


def load(path):
    def unique(items):
        obj = dict(items)
        record.require(len(items) == len(obj))
        return obj

    return json.loads(path.read_text(), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(prog="ayllu lab", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("export")
    p.add_argument("--room", default="kafka-demo")
    p.add_argument("--thread", required=True)
    for cmd in ("verify", "panels"):
        sub.add_parser(cmd).add_argument("file", type=Path)
    p = sub.add_parser("compare", help="Simulate software review rules offline")
    p.add_argument("file", type=Path)
    p.add_argument("--judge", choices=record.ROLES, required=True)
    p.add_argument("--supplement", type=Path)
    p = sub.add_parser("live-panel", help="Run a subscription and Ollama review pilot")
    p.add_argument("directory", type=Path)
    p.add_argument("--live", action="store_true", required=True)
    p.add_argument(
        "--local-standby",
        action="store_true",
        help="Also evaluate a separate Llama panel if Codex is unavailable",
    )
    sub.add_parser("panel-replay").add_argument("directory", type=Path)
    p = sub.add_parser(
        "grid", help="Replay 100 review cases or run 600 local evaluations"
    )
    p.add_argument("directory", type=Path)
    p.add_argument(
        "--live", action="store_true", help="Create a fresh local Ollama run"
    )
    p = sub.add_parser("risk", help="Replay risk-based decisions on a local grid run")
    p.add_argument("directory", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--plan", type=Path)
    mode.add_argument(
        "--critical-percent", type=int, choices=range(0, 101, 10), default=50
    )
    p.add_argument("--probes", type=int, choices=range(1, 17), default=4)
    p.add_argument(
        "--appeal-probes",
        type=int,
        metavar="1..128",
        help="Simulate rejection review (128 covers the full grid domain)",
    )
    p = sub.add_parser(
        "verification", help="Compare finite-grid verification strategies offline"
    )
    p.add_argument("directory", type=Path)
    p.add_argument("--plan", type=Path)
    p.add_argument(
        "--budget",
        action="append",
        type=int,
        help="Comparison cap per trial, repeat up to 12 times",
    )
    p = sub.add_parser("verification-replay", help="Recompute a verification report")
    p.add_argument("directory", type=Path)
    p.add_argument("report", type=Path)
    p = sub.add_parser(
        "patch-capture",
        help="Execute pinned historical Python checks in temporary directories",
    )
    p.add_argument("--ayllu", type=Path, required=True)
    p.add_argument("--chaski", type=Path, required=True)
    p = sub.add_parser("patch-trials", help="Compare historical test orders offline")
    p.add_argument("file", type=Path)
    p.add_argument("--budget", type=int, choices=range(1, 7), default=6)
    p = sub.add_parser(
        "impact", help="Rank the pinned Python patch checks before opening evidence"
    )
    p.add_argument("project", choices=("ayllu", "chaski"))
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument(
        "--execute",
        action="store_true",
        help="Run selected pinned Python tests in temporary directories",
    )
    p.add_argument(
        "--cache-dir", type=Path, help="Reuse exact historical batches for one hour"
    )
    p.add_argument("--refresh", action="store_true", help="Recompute cached evidence")
    p.add_argument("--history", type=Path)
    p.add_argument("--evidence", type=Path)
    p.add_argument("--budget", type=int, choices=range(1, 7), default=6)
    sub.add_parser(
        "jury-quality", help="Measure shared errors and replay reviewer choices"
    ).add_argument("directory", type=Path)
    sub.add_parser("demo")
    for cmd in ("freeze", "seal", "score"):
        p = sub.add_parser(cmd)
        p.add_argument("directory", type=Path)
        if cmd != "freeze":
            p.add_argument("file", type=Path)
        if cmd == "score":
            p.add_argument("--digest", required=True)
    p = sub.add_parser("messages")
    p.add_argument("--live", action="store_true")
    p.add_argument("--budget", type=int, default=16384)
    p = sub.add_parser("deliberation")
    p.add_argument("folder", type=Path)
    p.add_argument("--seal")
    p.add_argument("--after", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "deliberation":
            from .deliberation import compare, freeze

            if args.after and not args.seal:
                parser.error("--after requires --seal")
            if not args.seal:
                result = {"seal": freeze(args.folder)[0]}
            else:
                result = compare(
                    args.folder, args.seal, load(args.after) if args.after else None
                )
        elif args.action == "export":
            from ayllu_core.coordination.goals import Goals

            store = Goals(args.room, args.thread)
            # Atomically replaced snapshot. Never refresh or mutate a live mission.
            result = record.export(load(store.path))
        elif args.action == "compare":
            result = policies.compare(
                load(args.file),
                args.judge,
                load(args.supplement) if args.supplement else None,
            )
        elif args.action == "verify":
            result = record.verify(load(args.file))
        elif args.action == "panels":
            result = panels.compare(load(args.file))
        elif args.action == "freeze":
            result = patches.freeze(args.directory)
        elif args.action == "seal":
            result = patches.seal(args.directory, load(args.file))
        elif args.action == "score":
            result = patches.score(args.directory, load(args.file), args.digest)
        elif args.action == "panel-replay":
            from .live_panel import replay

            result = replay(args.directory)
        elif args.action == "live-panel":
            from .live_panel import run

            result = run(args.directory, args.local_standby)
        elif args.action in ("verification", "verification-replay"):
            from . import verification

            if args.action == "verification-replay":
                result = verification.replay(args.directory, load(args.report))
            else:
                plan = load(args.plan) if args.plan else None
                if args.plan and not isinstance(plan, dict):
                    parser.error("Expected a complete risk plan object")
                result = verification.run(args.directory, plan, args.budget)
        elif args.action == "jury-quality":
            from .jury_quality import run

            result = run(args.directory)
        elif args.action == "impact":
            from . import impact

            plan = impact.plan(
                args.repo, args.project, load(args.history) if args.history else {}
            )
            result = {
                "simulation_only": True,
                "plan": plan,
                "plan_digest": record.digest(plan),
                "selected": plan["order"][: args.budget],
            }
            if args.refresh and not args.cache_dir:
                parser.error("--refresh needs --cache-dir")
            if args.cache_dir and not args.execute:
                parser.error("--cache-dir needs --execute")
            expected = None
            if args.evidence:
                evidence = load(args.evidence)
                result["comparison"] = impact.evaluate(plan, evidence, args.budget)
                expected = evidence[args.project]
            if args.execute:
                from .impact_cache import EvidenceCache

                cache = (
                    EvidenceCache(args.cache_dir, args.refresh)
                    if args.cache_dir
                    else None
                )
                result["runs"] = impact.execute(
                    args.repo, plan, args.budget, cache, expected
                )
        elif args.action in ("patch-capture", "patch-trials"):
            from . import patch_trials

            if args.action == "patch-capture":
                result = patch_trials.capture(args.ayllu, args.chaski)
            else:
                result = patch_trials.compare(load(args.file), args.budget)
        elif args.action == "risk":
            from . import risk

            plan = load(args.plan) if args.plan else None
            if args.plan and not isinstance(plan, dict):
                parser.error("Expected a complete risk plan object")
            result = risk.run(
                args.directory,
                plan,
                args.critical_percent,
                args.probes,
                args.appeal_probes,
            )
        elif args.action == "grid":
            from . import grid_run

            if args.live:
                grid_run.run(args.directory)
            result = grid_run.compare(args.directory)
        elif args.action == "demo":
            result = patches.demo()
        else:
            result = [
                messages.replay(b, m, args.budget, args.live)
                for b in ("kafka", "chaski")
                for m in ("compact", "relaxed", "reference")
            ]
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
