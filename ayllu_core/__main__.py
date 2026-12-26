"""Dispatch only known subcommands. Keep provider imports lazy."""

import argparse
import runpy
import sys

from ayllu_core import __version__

COMMANDS = {
    "skills": "runtime.skills",
    "check": "cli.check",
    "listen": "cli.listen",
    "loop": "cli.loop",
    "qwen": "cli.qwen",
    "local-juror": "cli.local_juror",
    "local": "cli.qwen",
    "sample": "cli.sample",
    "connect": "cli.connect",
    "mcp": "cli.server",
    "web": "cli.server",
    "configure": "cli.local_config",
    "debate": "cli.debate",
    "dispatch": "runtime.dispatch",
    "engineering": "collaboration.engineering",
    "execute": "cli.execute",
    "workspace": "collaboration.workspace",
    "fleet": "coordination.fleet",
    "market": "coordination.market",
    "trial": "evaluation.trial",
    "simulate": "evaluation.simulation.cli",
    "lab": "evaluation.lab",
    "smoke": "cli.smoke",
    "guardian": "cli.guardian",
    "recover": "cli.recover",
    "reconnect": "cli.reconnect",
    "watch-mission": "cli.watch_mission",
    "doctor": "cli.doctor",
    "supervise": "cli.supervise",
    "goal": "cli.goal",
}


def main():
    parser = argparse.ArgumentParser(
        prog="ayllu", description="Coordinate agents, run a debate or inspect a team."
    )
    parser.add_argument("--version", action="version", version=f"Ayllu {__version__}")
    parser.add_argument("command", choices=COMMANDS)
    command = parser.parse_args(sys.argv[1:2]).command
    if command != "web":
        del sys.argv[1]
    sys.argv[0] = "ayllu " + command
    runpy.run_module("ayllu_core." + COMMANDS[command], run_name="__main__")


if __name__ == "__main__":
    main()
