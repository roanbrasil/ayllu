"""Run isolated Guardian drills or replay a prior simulation."""

import argparse
import json
import subprocess
from html import escape
from pathlib import Path

from .runner import MAX_RUNS, SCENARIOS, replay, run


def dashboard(data):
    rows = data["body"]["results"]
    ready = sum(r["decision"] == "ready" for r in rows)
    cards = []
    for row in rows:
        events = []
        for event in row["events"]:
            extra = " · ".join(
                f"{k} {v}"
                for k, v in event.items()
                if k not in ("actor", "step", "action")
            )
            events.append(
                f"<li><b>{escape(event['actor'])}</b> {escape(event['action'])} <small>{escape(extra)}</small></li>"
            )
        state = row["decision"]
        cards.append(f"""<details><summary><span class="{state}">{state.upper()}</span>
        <strong>{escape(row["scenario"].capitalize())}</strong> · Seed {row["seed"]} · {row["votes"]}/3 votes</summary>
        <p>Final jury · {escape(" / ".join(row["jury"]))}</p><ol>{"".join(events)}</ol></details>""")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Ayllu · Mission simulator</title>
<style>
:root{{color-scheme:light dark;--ink:#172a43;--bg:#f1f5fa;--card:white;--pass:#00654d;--hold:#985000}}
@media(prefers-color-scheme:dark){{:root{{--ink:#e5eefb;--bg:#0c1422;--card:#17243a;--pass:#63e4bd;--hold:#ffd08b}}}}
body{{margin:5vh auto;padding:0 5vw;max-width:54rem;background:var(--bg);color:var(--ink);font:1rem/1.65 system-ui}}
header{{font-weight:bold;letter-spacing:.12em}}h1{{line-height:1.15;font-size:clamp(1.8rem,5vw,3rem)}}
summary{{cursor:pointer}}details{{margin:.65rem 0;padding:1rem;background:var(--card);border-radius:.7rem}}
span{{font-weight:750;display:inline-block;min-width:4rem}}.ready{{color:var(--pass)}}.hold{{color:var(--hold)}}
li{{padding:.2rem}}small{{opacity:.85}}footer{{overflow-wrap:anywhere;padding:1rem 0}}
</style><header>AYLLU / OFFLINE SIMULATION</header><h1>{len(rows)} scenarios matched expectations</h1>
<p><span class="ready">{ready} ready</span> · <span class="hold">{len(rows) - ready} held</span></p>
<p>These are synthetic missions. A hold is expected when evidence or authority is missing.
Expand a row to inspect the sequence of events. No live release was approved.</p>
<main>{"".join(cards)}</main><footer>Replay digest · {escape(data["digest"])}</footer></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["all", *SCENARIOS])
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--runs", type=int, help=f"Number of consecutive seeds, up to {MAX_RUNS}"
    )
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--json", type=Path, help="Create a new replay file")
    parser.add_argument(
        "--html", type=Path, help="Create a standalone timeline dashboard"
    )
    args = parser.parse_args(argv)
    try:
        if args.replay:
            if any(x is not None for x in (args.scenario, args.seed, args.runs)):
                parser.error("Replay uses settings from the report")
            data = replay(args.replay)
        else:
            data = run(
                args.scenario or "all",
                args.seed or 0,
                args.runs if args.runs is not None else 1,
            )
        for path, content in (
            (args.json, json.dumps(data, indent=2)),
            (args.html, dashboard(data)),
        ):
            if path:
                with path.open("x", encoding="utf-8") as stream:
                    stream.write(content + "\n")
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError) as exc:
        parser.error(str(exc))
    print("SIMULATION ONLY · No release approval")
    for row in data["body"]["results"]:
        print(
            f"{row['seed']:>5}  {row['scenario']:<12} {row['decision']:<6} {row['votes']}/3 votes"
        )
    print(f"{len(data['body']['results'])} outcomes verified · {data['digest']}")


if __name__ == "__main__":
    main()
