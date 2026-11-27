"""System commands: info, version, system {df, prune, info, events}."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from .. import __version__
from ..backend import ChrootDistroBackend
from ..state import StateStore
from .inspect import handle_events
from .network import handle_network
from .volume import handle_volume


def handle_version(args: Sequence[str], backend: ChrootDistroBackend) -> int:
    print(f"cdocker version {__version__}")
    res = backend.run(["-V"], capture=True)
    if res.stdout.strip():
        print(f"Backend: {res.stdout.strip()}")
    return 0


def handle_info(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    print(f"Client: cdocker {__version__}")
    print(f"Containers: {len(state.list_containers())}")
    print(f"Images: {len(state.get_images())}")
    print(f"Volumes: {len(state.list_volumes())}")
    print(f"Networks: {len(state.list_networks())}")
    return backend.run(["info"]).returncode


def handle_system(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("Usage: cdocker system COMMAND\n\nCommands:\n  df      Show disk usage\n  events  Get real time events\n  info    Display system-wide information\n  prune   Remove unused data")
        return 0
    subcmd = args[0]
    rest = args[1:]
    if subcmd == "info":
        return handle_info(rest, state, backend)
    if subcmd == "events":
        return handle_events(rest, state)
    if subcmd == "df":
        print(f"{'TYPE':<14} {'TOTAL':<10}")
        print(f"{'Images':<14} {len(state.get_images()):<10}")
        print(f"{'Containers':<14} {len(state.list_containers()):<10}")
        print(f"{'Local Volumes':<14} {len(state.list_volumes()):<10}")
        return 0
    if subcmd == "prune":
        parser = argparse.ArgumentParser(prog="cdocker system prune")
        parser.add_argument("-a", "--all", action="store_true")
        parser.add_argument("-f", "--force", action="store_true")
        parser.add_argument("--volumes", action="store_true")
        ns = parser.parse_args(list(rest))
        for c in state.list_containers():
            if not c.get("State", {}).get("Running"):
                backend.run(["remove", c["Name"]])
                state.delete_container(c["Name"])
        handle_network(["prune", "-f"], state)
        if ns.volumes:
            handle_volume(["prune", "-f"], state)
        if ns.all:
            used_imgs = {c.get("Image") for c in state.list_containers()}
            for ref in list(state.get_images().keys()):
                if ref not in used_imgs:
                    state.remove_image_tag(ref)
            backend.run(["clear-cache", "--build-cache"])
        return 0
    print(f"cdocker system: unknown subcommand '{subcmd}'", file=sys.stderr)
    return 1
