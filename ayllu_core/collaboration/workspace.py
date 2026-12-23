"""Create separate checkouts from a common commit. No merge or deletion."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from ayllu_core.runtime.team import MEMBERS


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE, text=True
    ).stdout
    return result if "-z" in args else result.rstrip("\n")


def open_team(repo, task, agents):
    if not re.fullmatch("[a-z][a-z0-9-]{0,47}", task):
        raise ValueError("Invalid task slug")
    if not agents or not set(agents) <= set(MEMBERS) or len(agents) != len(set(agents)):
        raise ValueError("Use unique team members")
    repo = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
    base = git(repo, "rev-parse", "HEAD")
    root = repo.parent / (repo.name + "-ayllu") / task
    if root.parent.is_symlink() or root.is_symlink():
        raise ValueError("Refusing linked destination")
    branches = {a: f"ayllu/{task}/{a}" for a in agents}
    for a, branch in branches.items():
        if (
            (root / a).exists()
            or (root / a).is_symlink()
            or git(repo, "branch", "--list", branch)
        ):
            raise FileExistsError(branch)
    root.mkdir(parents=True, exist_ok=True)
    for a, branch in branches.items():
        git(repo, "worktree", "add", "--quiet", "-b", branch, str(root / a), base)
    return {
        "base": base,
        "paths": {a: str(root / a) for a in agents},
        "branches": branches,
    }


def changes(path, base):
    if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise ValueError("Expected a full commit ID")
    tracked = git(path, "diff", "--no-renames", "--name-only", "-z", base, "--")
    added = git(path, "ls-files", "--others", "--exclude-standard", "-z")
    return set(tracked.split("\0") + added.split("\0")) - {""}


def overlaps(paths, base):
    owners = {}
    for agent, path in paths.items():
        for name in changes(path, base):
            owners.setdefault(name, []).append(agent)
    return {k: sorted(v) for k, v in sorted(owners.items()) if len(v) > 1}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("task")
    p.add_argument("agents", nargs="+", choices=MEMBERS)
    p.add_argument("--repo", default=".")
    p.add_argument("--check", metavar="BASE_COMMIT")
    args = p.parse_args()
    if args.check:
        if not re.fullmatch("[a-z][a-z0-9-]{0,47}", args.task):
            p.error("Invalid task slug")
        repo = Path(git(args.repo, "rev-parse", "--show-toplevel")).resolve()
        root = repo.parent / (repo.name + "-ayllu") / args.task
        conflicts = overlaps({a: root / a for a in args.agents}, args.check)
        print(json.dumps(conflicts, indent=2))
        raise SystemExit(int(bool(conflicts)))
    print(json.dumps(open_team(args.repo, args.task, args.agents), indent=2))


if __name__ == "__main__":
    main()
