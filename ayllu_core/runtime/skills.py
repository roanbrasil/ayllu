"""Discover bundled instructions. Loading a skill never executes it."""

import argparse
import json
import re

from ayllu_core.runtime.harness import SKILLS


def entries():
    for directory in sorted(SKILLS.glob("ayllu-*")):
        if directory.is_symlink() or not re.fullmatch(
            r"ayllu-[a-z0-9-]+", directory.name
        ):
            continue
        path = directory / "SKILL.md"
        if path.is_symlink() or not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if (
            len(lines) < 5
            or lines[0] != "---"
            or lines[1] != "name: " + directory.name
            or not lines[2].startswith("description: ")
            or lines[3] != "---"
        ):
            raise ValueError("Invalid bundled skill metadata")
        yield directory.name, lines[2][13:], "\n".join(lines[4:]).strip()


def search(query=""):
    terms = query.casefold().replace("-", " ").split()
    rows = []
    for name, description, body in entries():
        title = (name.replace("-", " ") + " " + description).casefold()
        if all(term in title or term in body.casefold() for term in terms):
            rows.append((sum(term in title for term in terms), name, description))
    return [
        {"name": name, "description": description}
        for _, name, description in sorted(rows, key=lambda x: (-x[0], x[1]))
    ]


def read(name):
    for key, _, body in entries():
        if name in (key, key.removeprefix("ayllu-")):
            return body
    raise ValueError("Unknown bundled skill")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--search", default="")
    actions.add_argument("--show")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.show:
        try:
            value = read(args.show)
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps(value) if args.json else value)
    else:
        rows = search(args.search)
        print(
            json.dumps(rows)
            if args.json
            else "\n".join(f"{r['name']:<27} {r['description']}" for r in rows)
        )


if __name__ == "__main__":
    main()
